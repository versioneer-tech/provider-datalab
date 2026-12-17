# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check release identity, scan failures, and supported-release selection."""

import io
import json
import runpy
import subprocess
import tarfile
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SECURITY = runpy.run_path(str(ROOT / "scripts/security.py"))
RELEASE = runpy.run_path(str(ROOT / "scripts/release.py"))
INSTALLER = runpy.run_path(str(ROOT / "scripts/install-tools.py"))
UPDATES = runpy.run_path(str(ROOT / "scripts/check-image-updates.py"))
DIGEST = "sha256:" + "a" * 64
TEST_IMAGE = "example.com/test/image@" + DIGEST


def release(tag, **values):
    return {"tag_name": tag, "draft": False, "prerelease": "-" in tag, **values}


def report(*findings, os_info=None):
    return {"Metadata": {"OS": os_info} if os_info is not None else {},
            "Results": [{"Type": "gobinary", "Packages": [{"Name": "stdlib", "Version": "v1.27.1"}],
                         "Vulnerabilities": list(findings)}]}


class ReleaseSelectionTests(unittest.TestCase):
    def selected(self, tags, manual=""):
        return [item["tag"] for item in SECURITY["select_releases"]([release(tag) for tag in tags], manual)["include"]]

    def test_versions_supersede_older_rcs_and_exclude_older_lines(self):
        tags = ["0.12.4", "0.12.5", "1.9.0", "1.10.0", "1.10.0-rc.9", "1.11.0-rc.2", "1.11.0-rc.10"]
        self.assertEqual(self.selected(tags), ["1.10.0", "1.11.0-rc.10"])

    def test_without_stable_only_newest_rc_is_selected(self):
        self.assertEqual(self.selected(["0.11.0", "0.12.5", "1.0.0-rc.1", "1.0.0-rc.2", "1.0.0-alpha.3"]), ["1.0.0-rc.2"])

    def test_manual_selection_rejects_unknown_and_draft_tags(self):
        self.assertEqual(self.selected(["1.0.0", "1.1.0"], "1.0.0,1.0.0"), ["1.0.0"])
        with self.assertRaises(ValueError):
            self.selected(["1.0.0"], "2.0.0")
        with self.assertRaises(ValueError):
            SECURITY["select_releases"]([release("1.0.0", draft=True)], "1.0.0")

    def test_empty_release_evidence_fails(self):
        with self.assertRaises(ValueError):
            SECURITY["select_releases"]([])
        with self.assertRaises(ValueError):
            self.selected(["0.12.5", "0.12.6-rc.1"])

    def test_registry_only_tag_is_reported_without_displacing_a_published_release(self):
        releases = [release("1.0.0-rc.1"), release("1.0.0-rc.2", draft=True)]
        registry = ["0.12.5", "1.0.0-rc.1", "1.0.0-rc.2", "1.0.0-rc.3", "latest"]
        self.assertEqual(SECURITY["registry_only_tags"](releases, registry), ["1.0.0-rc.3"])
        self.assertEqual(SECURITY["select_releases"](releases)["include"], [{"tag": "1.0.0-rc.1"}])
        with self.assertRaisesRegex(ValueError, "Unknown or unpublished"):
            SECURITY["select_releases"](releases, "1.0.0-rc.3")


class ScanPolicyTests(unittest.TestCase):
    def test_critical_and_high_block(self):
        findings = [{"VulnerabilityID": "test-critical", "Severity": "CRITICAL"},
                    {"VulnerabilityID": "test-high", "Severity": "HIGH", "FixedVersion": "2.0"},
                    {"VulnerabilityID": "test-unfixed", "Severity": "HIGH"},
                    {"VulnerabilityID": "test-medium", "Severity": "MEDIUM"}]
        result = SECURITY["assess"](report(*findings))
        self.assertEqual([item["VulnerabilityID"] for item in result["blocking"]], ["test-critical", "test-high", "test-unfixed"])
        self.assertEqual([item["VulnerabilityID"] for item in result["unfixed_high"]], ["test-unfixed"])

    def test_image_inventory_includes_bare_names_without_host_ports(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for directory in ("composition", "dependencies", "templates", "tests/integration/manifests"):
                (root / directory).mkdir(parents=True)
            (root / "composition/defaults.py").write_text('image = "registry:3.1.2"\nhost = "0.0.0.0:5000"\n')
            (root / "templates/auth.yaml").write_text("image: httpd:2.4.71-alpine\n")
            for name in ("functions.yaml", "02-providers.yaml"):
                (root / "dependencies" / name).write_text("---\n")
            (root / "tests/integration/manifests/kind.yaml").write_text("nodes: []\n")
            self.assertEqual(SECURITY["external_images"](root), ["httpd:2.4.71-alpine", "registry:3.1.2"])

    def test_missing_inventory_fails(self):
        with self.assertRaisesRegex(ValueError, "Missing dependency inventory"):
            SECURITY["assess"]({"Results": []}, scope=TEST_IMAGE)

    def test_active_structured_template_images_are_production_inputs(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "templates").mkdir()
            (root / "tests/integration/manifests").mkdir(parents=True)
            (root / "tests/integration/manifests/kind.yaml").write_text("nodes: []\n")
            (root / "templates/configuration.yaml").write_text(
                "sync:\n  enabled: true\n  helpers:\n"
                "    - image:\n        registry: mirror.gcr.io\n"
                "        repository: library/alpine\n        tag: '3.24.4'\n"
                "    - image:\n        repository: alpine\n        tag: '3.24.4'\n"
                "disabled:\n  enabled: false\n  child:\n    enabled: true\n"
                "    image:\n      repository: unused\n      tag: '1.0'\n")
            self.assertEqual(SECURITY["external_images"](root, "production"),
                             ["alpine:3.24.4", "mirror.gcr.io/library/alpine:3.24.4"])
            self.assertEqual(SECURITY["external_images"](root, "test"), [])

    def test_image_inventory_discovers_nested_yaml_suffixes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for directory in ('composition', 'dependencies/nested', 'templates/nested',
                              'examples/nested', 'tests/integration/manifests'):
                (root / directory).mkdir(parents=True)
            (root / 'tests/integration/manifests/kind.yaml').write_text('nodes: []\n')
            runtime, fixtures = set(), set()
            for suffix in ('yml', 'yaml'):
                package = f'xpkg.crossplane.io/test/function-{suffix}:v1.0.0'
                image = f'example.com/test/template-{suffix}:1.0'
                fixture = f'example.com/test/fixture-{suffix}:1.0'
                (root / f'dependencies/nested/function.{suffix}').write_text(f'spec:\n  package: {package}\n')
                (root / f'templates/nested/pod.{suffix}').write_text(f'image: {image}\n')
                (root / f'examples/nested/pod.{suffix}').write_text(f'image: {fixture}\n')
                runtime.update((package, image))
                fixtures.add(fixture)
            self.assertEqual(set(SECURITY['external_images'](root, 'production')), runtime)
            self.assertEqual(set(SECURITY['external_images'](root, 'test')), fixtures)

    def test_scratch_go_images_have_no_os_inventory(self):
        self.assertEqual(SECURITY["assess"](report(), scope=TEST_IMAGE)["packages"], 1)

    def test_image_inventory_requires_os_packages_and_go_standard_library(self):
        with self.assertRaises(ValueError):
            SECURITY["assess"](report(os_info={"Family": "debian", "Name": "13"}), scope=TEST_IMAGE)
        data = report()
        data["Results"][0]["Packages"] = [{"Name": "example.com/module", "Version": "v1.0.0"}]
        with self.assertRaises(ValueError):
            SECURITY["assess"](data, scope=TEST_IMAGE)

    def test_inventory_mismatch_blocks_scan_and_lists_affected_images(self):
        runtime = "example.test/runtime:1.0@" + DIGEST
        other = "example.test/other:1.0@" + DIGEST
        cases = (([], "missing: " + runtime),
                 ([{"declared": runtime, "usage": "runtime"},
                   {"declared": other, "usage": "test"}], "unexpected: " + other),
                 ([{"declared": runtime, "usage": "test"}], "wrong usage: " + runtime))
        for images, error in cases:
            with self.subTest(error=error), tempfile.TemporaryDirectory() as temporary:
                candidate = Path(temporary) / "candidate"
                candidate.mkdir()
                (candidate / "security-manifest.json").write_text("{}")
                (candidate / "external-components.json").write_text(json.dumps(images))
                reports = Path(temporary) / "reports"
                manifest = {"scope": "production", "version": "1.0.0", "commit": "a" * 40, "image_digest": DIGEST}
                scanner = unittest.mock.Mock()
                with patch.dict(SECURITY["scan"].__globals__, {
                    "verify": lambda *a, **k: manifest,
                    "unpack_source": lambda *a: None,
                    "check_package": lambda *a: None,
                    "external_images": lambda *a: [runtime],
                    "scan_command": scanner,
                }), redirect_stdout(io.StringIO()):
                    self.assertEqual(SECURITY["scan"](candidate, reports), 1)
                summary = json.loads((reports / "scan-summary.json").read_text())
                self.assertFalse(summary["passed"])
                self.assertIn(error, summary["errors"][0])
                scanner.assert_not_called()

    def test_scanner_failure_retains_failed_summary(self):
        with tempfile.TemporaryDirectory() as temporary:
            candidate = Path(temporary) / "candidate"
            candidate.mkdir()
            (candidate / "security-manifest.json").write_text("{}")
            image = {"declared": "example.test/runtime:1.0@" + DIGEST,
                     "immutable": "example.test/runtime@" + DIGEST, "usage": "runtime"}
            (candidate / "external-components.json").write_text(json.dumps([image]))
            reports = Path(temporary) / "reports"
            manifest = {"scope": "production", "version": "1.0.0", "commit": "a" * 40, "image_digest": DIGEST}
            scanner = unittest.mock.Mock(side_effect=subprocess.CalledProcessError(1, "test-scanner"))
            with patch.dict(SECURITY["scan"].__globals__, {
                "verify": lambda *a, **k: manifest,
                "unpack_source": lambda *a: None,
                "check_package": lambda *a: None,
                "external_images": lambda *a: [image["declared"]],
                "scan_command": scanner,
                "check_secrets": lambda *a: 0,
                "LOCKFILES": (),
                "run": lambda *a, **k: subprocess.CompletedProcess([], 0, "{}"),
            }), redirect_stdout(io.StringIO()):
                self.assertEqual(SECURITY["scan"](candidate, reports), 1)
            summary = json.loads((reports / "scan-summary.json").read_text())
            self.assertFalse(summary["passed"])
            self.assertEqual(scanner.call_count, 2)
            self.assertEqual(len(summary["errors"]), 2)
            self.assertTrue(all("test-scanner" in error for error in summary["errors"]))
            self.assertIn("database updated: `Unavailable`", (reports / "summary.md").read_text())

    def test_summary_exposes_blockers_for_triage(self):
        fixed = {"VulnerabilityID": "CVE-2026-1000", "Severity": "HIGH",
                 "PkgName": "test-db", "InstalledVersion": "1.0", "FixedVersion": "1.1"}
        unfixed = {"VulnerabilityID": "CVE-2026-1001", "Severity": "HIGH",
                   "PkgName": "test-kerberos", "InstalledVersion": "2.0"}
        accepted = {**unfixed, "VulnerabilityID": "CVE-2026-1002"}
        summary = {
            "passed": False,
            "errors": [],
            "scanner": {"VulnerabilityDB": {"UpdatedAt": "2026-12-16T19:08:46Z"}},
            "external_components": [{"declared": "example.test/runtime:1.0@" + DIGEST, "usage": "runtime"}],
            "scopes": {
                "external-00": {"blocking": [fixed, unfixed], "accepted": [accepted], "unfixed_high": [unfixed, accepted]},
            },
        }
        with tempfile.TemporaryDirectory() as temporary:
            reports = Path(temporary)
            SECURITY["write_scan_summary"](reports, summary)
            content = (reports / "summary.md").read_text()

        self.assertIn("2026-12-16T19:08:46Z", content)
        self.assertIn("example.test/runtime:1.0 | CVE-2026-1000 | HIGH | test-db | 1.0 | 1.1", content)
        self.assertIn("example.test/runtime:1.0 | CVE-2026-1001 | HIGH | test-kerberos | 2.0 | No fix listed", content)
        self.assertNotIn("CVE-2026-1002", content)

    def test_test_scan_findings_are_advisory_and_failed_audits_are_fatal(self):
        scan = SECURITY["scan"]
        manifest = {"scope": "test", "version": "1.0.0", "commit": "a" * 40, "image_digest": DIGEST}
        source = {"Results": [{"Target": "admission/go.mod", "Packages": [{"Name": "test-package"}],
                               "Vulnerabilities": [{"Severity": "HIGH", "VulnerabilityID": "CVE-2026-1000"}]}]}

        def trivy(arguments, _log):
            Path(arguments[arguments.index("--output") + 1]).write_text(json.dumps(source))

        def run(arguments, **_kwargs):
            if "convert" in arguments:
                Path(arguments[arguments.index("--output") + 1]).write_text(json.dumps({
                    "bomFormat": "CycloneDX", "components": [{"name": "test-package"}],
                }))
            return subprocess.CompletedProcess(arguments, 0, "{}")

        for go_status, expected in ((3, 0), (1, 1)):
            with self.subTest(go_status=go_status), tempfile.TemporaryDirectory() as temporary:
                candidate = Path(temporary) / "candidate"
                candidate.mkdir()
                (candidate / "security-manifest.json").write_text("{}")
                (candidate / "external-components.json").write_text("[]")
                reports = Path(temporary) / "reports"
                with patch.dict(scan.__globals__, {
                    "verify": unittest.mock.Mock(return_value=manifest), "unpack_source": unittest.mock.Mock(),
                    "check_package": unittest.mock.Mock(), "external_images": unittest.mock.Mock(return_value=[]),
                    "scan_command": trivy, "TEST_LOCKFILES": (), "run": run,
                }), patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], go_status)), \
                        redirect_stdout(io.StringIO()):
                    self.assertEqual(scan(candidate, reports, scope="test"), expected)
                summary = json.loads((reports / "scan-summary.json").read_text())
                self.assertEqual(bool(summary["errors"]), bool(expected))
                self.assertEqual(bool(summary["advisories"]), not expected)
                self.assertEqual(len(summary["scopes"]["source"]["blocking"]), 1)

    def test_python_audit_distinguishes_findings_from_missing_inventory(self):
        audit = SECURITY["audit_python"]
        for status, dependencies, expected in (
            (1, [{"name": "test-package", "vulns": [{"id": "CVE-2026-1000"}]}], 1),
            (1, [{"name": "test-package", "skip_reason": "no metadata"}], None),
            (0, [], None),
        ):
            with self.subTest(status=status, dependencies=dependencies), tempfile.TemporaryDirectory() as temporary:
                report_path = Path(temporary) / "audit.json"
                report_path.write_text(json.dumps({"dependencies": dependencies}))
                with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], status)):
                    if expected is None:
                        with self.assertRaisesRegex(ValueError, "inventory"):
                            audit(Path("test.lock"), report_path)
                    else:
                        self.assertEqual(audit(Path("test.lock"), report_path), expected)


class VulnerabilityExceptionTests(unittest.TestCase):
    def setUp(self):
        self.advisory = "CVE-2026-1000"
        self.today = date(2026, 12, 16)
        self.finding = {"VulnerabilityID": self.advisory, "Severity": "HIGH",
                        "PkgName": "test-package", "InstalledVersion": "1.0"}
        self.image = {"type": "image", "scope": TEST_IMAGE, "severity": "HIGH",
                      "advisories": [self.advisory], "accepted_on": "2026-12-16",
                      "accepted_by": "maintainer@example.com", "accepted_reason": "Awaiting an upstream rebuild."}
        self.dependency = {**self.image, "type": "dependency", "scope": "source",
                           "package": "test-package", "installed_version": "1.0",
                           "dependencies_sha256": SECURITY["dependency_checksum"]("source", report(self.finding))}
        del self.dependency["accepted_reason"]
        self.os_only = {key: self.image[key] for key in ("type", "scope", "accepted_on", "accepted_by")}
        self.os_only["end_of_life_os"] = {"family": "alpine", "version": "3.20.3"}

    def policy(self, *entries):
        return json.dumps({"schema": 5, "exceptions": entries})

    def assess(self, entries, *findings, scope=TEST_IMAGE, today=None):
        exceptions = SECURITY["parse_vulnerability_exceptions"](self.policy(*entries))
        return SECURITY["assess"](report(*findings), scope, exceptions, today or self.today)

    def os_report(self, *findings):
        os_info = self.os_only["end_of_life_os"]
        data = report(*findings, os_info={"Family": os_info["family"], "Name": os_info["version"], "EOSL": True})
        data["Results"].append({"Class": "os-pkgs", "Type": "alpine",
                                "Packages": [{"Name": "busybox", "Version": "1.36.1-r29"}]})
        return data

    def test_exact_image_and_severity_accept_only_listed_advisories(self):
        alias = "GHSA-6v7p-g79w-8964"
        entry = {**self.image, "advisories": [self.advisory, alias]}
        finding = {**self.finding, "FixedVersion": "2.0"}
        result = self.assess(
            [entry], finding, {**finding, "VulnerabilityID": alias, "PkgName": "another-package"},
            {**finding, "Severity": "CRITICAL"}, {**finding, "VulnerabilityID": "CVE-2026-2000"})
        self.assertEqual([item["VulnerabilityID"] for item in result["accepted"]], [self.advisory, alias])
        self.assertEqual(result["accepted"][0]["exception"], entry)
        self.assertEqual([item["VulnerabilityID"] for item in result["blocking"]], [self.advisory, "CVE-2026-2000"])
        for scope in ("source", "example.com/other/image@" + DIGEST, TEST_IMAGE[:-1] + "b"):
            with self.subTest(scope=scope):
                self.assertEqual(len(self.assess([entry], finding, scope=scope)["blocking"]), 1)

    def test_no_expiry_and_available_fix_requires_a_reason(self):
        entry = {**self.image, "severity": "CRITICAL"}
        del entry["accepted_reason"]
        finding = {**self.finding, "Severity": "CRITICAL"}
        for today, accepted in ((date(2026, 12, 15), False), (self.today, True), (date(2027, 12, 16), True)):
            with self.subTest(today=today):
                self.assertEqual(bool(self.assess([entry], finding, today=today)["accepted"]), accepted)
        fixed = {**finding, "FixedVersion": "2.0"}
        self.assertEqual(len(self.assess([entry], fixed)["blocking"]), 1)
        self.assertEqual(len(self.assess([{**entry, "accepted_reason": "Awaiting rebuild."}], fixed)["accepted"]), 1)
        self.assertEqual(len(self.assess([], finding)["blocking"]), 1)

    def test_unfixed_high_matches_exact_inventory_package_and_version(self):
        entries = [self.dependency]
        result = self.assess(entries, self.finding, scope="source")
        self.assertEqual(result["blocking"], [])
        self.assertEqual(len(result["unfixed_high"]), 1)
        self.assertEqual(result["accepted"][0]["exception"], self.dependency)
        for change in ({"PkgName": "other"}, {"InstalledVersion": "2.0"}, {"Severity": "CRITICAL"},
                       {"FixedVersion": "2.0"}, {"VulnerabilityID": "CVE-2026-2000"}):
            with self.subTest(change=change):
                self.assertEqual(len(self.assess(entries, {**self.finding, **change}, scope="source")["blocking"]), 1)
        data = report(self.finding)
        data["Results"][0]["Packages"][0]["Version"] = "v1.28.0"
        exceptions = SECURITY["parse_vulnerability_exceptions"](self.policy(*entries))
        self.assertEqual(len(SECURITY["assess"](data, "source", exceptions, self.today)["blocking"]), 1)
        self.assertEqual(len(self.assess([self.image], self.finding)["blocking"]), 1)

    def test_invalid_or_overlapping_acceptances_fail_closed(self):
        parse = SECURITY["parse_vulnerability_exceptions"]
        for malformed in (None, {}, {"schema": 5}, {"schema": 4, "exceptions": []},
                          {"schema": 5, "exceptions": {}}, {"schema": 5, "exceptions": [None]}):
            with self.subTest(malformed=malformed), self.assertRaises(ValueError):
                parse(json.dumps(malformed))
        for change in ({"type": []}, {"scope": "example.com/test/image:latest"}, {"scope": "source"},
                       {"severity": "LOW"}, {"advisories": []}, {"advisories": "*"}, {"advisories": [None]},
                       {"advisories": [self.advisory] * 2}, {"accepted_by": "maintainer"},
                       {"accepted_on": "20261216"}, {"accepted_on": None},
                       {"accepted_reason": ""}, {"expires_on": "2026-12-26"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                parse(self.policy({**self.image, **change}))
        for change in ({"dependencies_sha256": "invalid"}, {"package": ""}, {"severity": "CRITICAL"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                parse(self.policy({**self.dependency, **change}))
        overlap = {"advisories": [self.advisory, "CVE-2026-2000"]}
        for entry in (self.image, self.dependency):
            with self.subTest(scope=entry["scope"]), self.assertRaises(ValueError):
                parse(self.policy(entry, {**entry, **overlap}))

    def test_invalid_or_duplicate_os_acceptances_fail_closed(self):
        parse = SECURITY["parse_vulnerability_exceptions"]
        os_info = self.os_only["end_of_life_os"]
        for entry in ({**self.dependency, "end_of_life_os": os_info},
                      {**self.os_only, "scope": "example.com/test/image:latest"},
                      {**self.os_only, "end_of_life_os": {"family": "alpine"}},
                      {**self.os_only, "end_of_life_os": {**os_info, "version": 3}},
                      {**self.os_only, "advisories": [self.advisory]}):
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                parse(self.policy(entry))
        with self.assertRaisesRegex(ValueError, "Duplicate image OS exception"):
            parse(self.policy(self.os_only, {**self.os_only, "advisories": []}))

    def test_os_acceptance_requires_exact_scope_family_version_and_inventory(self):
        assess = SECURITY["assess"]
        parse = SECURITY["parse_vulnerability_exceptions"]
        data = self.os_report(self.finding)
        with self.assertRaisesRegex(ValueError, "OS has reached end of support"):
            assess(data, TEST_IMAGE)
        exceptions = parse(self.policy(self.os_only))
        assessment = assess(data, TEST_IMAGE, exceptions, self.today)
        self.assertEqual(assessment["accepted_os"], {
            **self.os_only["end_of_life_os"], "scope": TEST_IMAGE,
            "accepted_on": "2026-12-16", "accepted_by": "maintainer@example.com",
        })
        self.assertEqual([item["VulnerabilityID"] for item in assessment["blocking"]], [self.advisory])
        for entry in ({**self.os_only, "scope": TEST_IMAGE[:-1] + "b"},
                      {**self.os_only, "end_of_life_os": {"family": "debian", "version": "3.20.3"}},
                      {**self.os_only, "end_of_life_os": {"family": "alpine", "version": "3.20"}},
                      {**self.os_only, "accepted_on": "2026-12-17"}):
            with self.subTest(entry=entry), self.assertRaisesRegex(ValueError, "OS has reached end of support"):
                assess(data, TEST_IMAGE, parse(self.policy(entry)), self.today)
        data["Results"].pop()
        with self.assertRaisesRegex(ValueError, "Missing image OS package inventory"):
            assess(data, TEST_IMAGE, exceptions, self.today)

    def test_publication_rechecks_mixed_acceptances_and_policy_checksum(self):
        verify = SECURITY["verify_scan_policy"]
        image = {"immutable": TEST_IMAGE, "usage": "runtime"}
        with tempfile.TemporaryDirectory() as temporary:
            reports = Path(temporary)
            path = reports / "vulnerability-exceptions.json"
            image_entry = {**self.image, "end_of_life_os": self.os_only["end_of_life_os"]}
            path.write_text(self.policy(image_entry, self.dependency))
            summary = {"files": {path.name: SECURITY["checksum"](path)}}
            (reports / "source.json").write_text(json.dumps(report(self.finding)))
            image_report = reports / "external-00.json"
            finding = {**self.finding, "FixedVersion": "2.0"}
            data = self.os_report(finding)
            image_report.write_text(json.dumps(data))
            with patch.dict(verify.__globals__, VULNERABILITY_EXCEPTIONS=path):
                verify(summary, reports, [image], self.today)
                with self.assertRaisesRegex(ValueError, "Unaccepted findings remain: source"):
                    verify(summary, reports, [image], date(2026, 12, 15))
                data["Metadata"]["OS"]["Name"] = "3.20.4"
                image_report.write_text(json.dumps(data))
                with self.assertRaisesRegex(ValueError, "OS has reached end of support"):
                    verify(summary, reports, [image], self.today)
                data["Metadata"]["OS"]["Name"] = "3.20.3"
                data["Results"][0]["Vulnerabilities"][0]["VulnerabilityID"] = "CVE-2026-2000"
                image_report.write_text(json.dumps(data))
                with self.assertRaisesRegex(ValueError, "Unaccepted findings remain: external-00"):
                    verify(summary, reports, [image], self.today)
                path.write_text(path.read_text() + "\n")
                with self.assertRaisesRegex(ValueError, "policy changed"):
                    verify(summary, reports, [image], self.today)


class QualificationTests(unittest.TestCase):
    def test_uncertain_registry_lookup_cannot_publish(self):
        manifest = {"image": "example.com/test/package", "image_digest": DIGEST}
        failed = subprocess.CompletedProcess([], 1, stderr="proxy returned 404")
        module = RELEASE["SECURITY"]
        with patch.object(module, "verify", return_value=manifest), \
                patch.object(module, "run") as publish_command, \
                patch.object(RELEASE["subprocess"], "run", return_value=failed):
            with self.assertRaises(ValueError):
                RELEASE["publish"]("test/repository", Path("candidate"), Path("reports"),
                                   "1.0.0", "a" * 40, 1, 2, 3)
        publish_command.assert_not_called()

    def test_older_and_prerelease_versions_cannot_move_latest_backward(self):
        published = [release("1.9.0"), release("1.10.0"), release("2.0.0-rc.1")]
        self.assertTrue(RELEASE["advances_latest"]("1.11.0", published))
        self.assertFalse(RELEASE["advances_latest"]("1.9.1", published))
        self.assertFalse(RELEASE["advances_latest"]("2.0.0-rc.2", published))

class ImageUpdateTests(unittest.TestCase):
    def test_test_package_report_uses_locks_and_does_not_update_them(self):
        before = {name: (ROOT / name).read_bytes() for name in SECURITY["TEST_LOCKFILES"]}
        output = subprocess.CompletedProcess([], 0, "\nexample.test/module v1.0.0 v1.1.0\n")
        with patch("urllib.request.urlopen", side_effect=lambda *a, **k: io.BytesIO(b'{"info":{"version":"99.0.0"}}')), \
                patch.object(UPDATES["subprocess"], "run", return_value=output) as command:
            results = UPDATES["test_package_updates"](ROOT)
        self.assertIn("-mod=readonly", command.call_args.args[0])
        self.assertTrue(any(item["package"] == "boto3" and item["update_available"] for item in results))
        self.assertTrue(any(item["package"] == "psycopg" and
                            item["manifest"] == "tests/vcluster/requirements.txt" for item in results))
        self.assertTrue(any(item["package"] == "example.test/module" for item in results))
        self.assertEqual(before, {name: (ROOT / name).read_bytes() for name in before})

    def test_versions_keep_variants_and_prereleases_separate(self):
        result = UPDATES["newer_tags"]("v1.36.6-alpine", [
            "v1.36.7-alpine", "v1.36.8-rc.1-alpine", "v1.38.0-alpine",
            "v1.37.0-alpine", "v2.0.0-alpine", "v1.99.0-bookworm", "latest"])
        self.assertEqual(result, {"patch_or_rebuild": "v1.36.7-alpine", "minor": "v1.38.0-alpine",
                                  "major": "v2.0.0-alpine"})

    def test_dated_database_images_keep_os_and_type(self):
        result = UPDATES["newer_tags"]("17.12-3.7.0-202611231010-standard-trixie", [
            "17.12-3.7.0-202611301010-standard-trixie", "17.12-3.7.0-202611301010-minimal-trixie",
            "17.12-3.7.0-202611301010-standard-bookworm", "18.7-3.7.0-202611231010-standard-trixie"])
        self.assertEqual(result, {"patch_or_rebuild": "17.12-3.7.0-202611301010-standard-trixie",
                                  "major": "18.7-3.7.0-202611231010-standard-trixie"})

    def test_changed_digest_is_reported_without_changing_reference(self):
        reference = "registry:3.1.2@" + DIGEST
        def registry(*arguments):
            return "sha256:" + "b" * 64 if arguments[0] == "digest" else "3.1.2\n3.1.3"
        with patch.dict(UPDATES["check_reference"].__globals__, {"crane": registry}):
            result = UPDATES["check_reference"](reference)
        self.assertEqual(result["reference"], reference)
        self.assertTrue(result["digest_changed"])
        self.assertEqual(result["newer_tags"], {"patch_or_rebuild": "3.1.3"})

    def test_registry_error_does_not_omit_other_images(self):
        def check(reference):
            if reference == "unavailable:1.0":
                raise subprocess.TimeoutExpired("crane", 90)
            return {"reference": reference, "digest_changed": False}
        results = UPDATES["check_all"](["unavailable:1.0", "available:1.0"], check)
        self.assertIn("error", results[0])
        self.assertEqual(results[1]["reference"], "available:1.0")

    def test_non_versioned_tags_need_no_tag_listing(self):
        def registry(*arguments):
            self.assertEqual(arguments[0], "digest")
            return DIGEST
        with patch.dict(UPDATES["check_reference"].__globals__, {"crane": registry}):
            result = UPDATES["check_reference"]("example.test/image:distroless-v1.38.9@" + DIGEST)
        self.assertEqual(result["version_check"], "same_tag_digest_only")
        self.assertFalse(result["digest_changed"])


class IntegrityTests(unittest.TestCase):
    def test_registry_retries_errors_but_rejects_invalid_identity(self):
        with patch.dict(SECURITY["registry_digest"].__globals__, {
                "run": unittest.mock.Mock(side_effect=[subprocess.TimeoutExpired("crane", 90),
                    subprocess.CompletedProcess([], 0, DIGEST + "\n")])}), patch("time.sleep"):
            self.assertEqual(SECURITY["registry_digest"]("registry:3.1.2"), DIGEST)
        with patch.dict(SECURITY["registry_digest"].__globals__, {
                "run": lambda *a, **k: subprocess.CompletedProcess([], 0, "unexpected")}), self.assertRaises(ValueError):
            SECURITY["registry_digest"]("registry:3.1.2")

    def test_source_snapshot_skips_links_and_rejects_credential_stores(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "source"
            source.mkdir()
            (source / "plain.py").write_text("pass\n")
            (source / "linked").symlink_to(Path(temporary), target_is_directory=True)
            def git_paths(*args, **kwargs):
                return subprocess.CompletedProcess([], 0, b"plain.py\0linked/private.py\0")
            with patch.dict(SECURITY["source_paths"].__globals__, {"run": git_paths}):
                self.assertEqual(SECURITY["source_paths"](source), [Path("plain.py")])
            def credential_path(*args, **kwargs):
                return subprocess.CompletedProcess([], 0, b".aws/credentials\0")
            with patch.dict(SECURITY["source_paths"].__globals__, {"run": credential_path}):
                with self.assertRaises(ValueError):
                    SECURITY["source_paths"](source)

    def test_fixture_exception_rejects_changed_content_and_other_rules(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary)
            fixture = source / "fixture.yaml"
            fixture.write_text("synthetic")
            exceptions = {"fixture.yaml": {"rules": ["generic-api-key"], "sha256": SECURITY["checksum"](fixture)}}
            finding = {"File": str(fixture), "RuleID": "generic-api-key"}
            self.assertTrue(SECURITY["secret_is_fixture"](finding, source, exceptions))
            self.assertFalse(SECURITY["secret_is_fixture"]({**finding, "RuleID": "private-key"}, source, exceptions))
            fixture.write_text("changed")
            self.assertFalse(SECURITY["secret_is_fixture"](finding, source, exceptions))

    def test_source_archive_rejects_links_and_escape_paths(self):
        with tempfile.TemporaryDirectory() as temporary:
            for name, kind in [("../outside", tarfile.REGTYPE), ("/outside", tarfile.REGTYPE), ("link", tarfile.SYMTYPE)]:
                archive = Path(temporary) / "source.tar"
                with tarfile.open(archive, "w") as bundle:
                    member = tarfile.TarInfo(name)
                    member.type = kind
                    bundle.addfile(member)
                with self.subTest(name=name), self.assertRaises(ValueError):
                    SECURITY["unpack_source"](archive, Path(temporary) / "out")

    def test_changed_candidate_and_evidence_cannot_be_published(self):
        with tempfile.TemporaryDirectory() as temporary:
            candidate = Path(temporary)
            names = ("datalab.xpkg", "source.tar.gz", "package.cdx.json", "external-components.json")
            for name in names:
                (candidate / name).write_text("original")
            manifest = {"schema": 1, "scope": "production", "version": "1.0.0", "commit": "a" * 40, "worktree_dirty": False,
                        "image": SECURITY["REPOSITORY"], "image_digest": DIGEST,
                        "files": {name: SECURITY["checksum"](candidate / name) for name in names}}
            (candidate / "security-manifest.json").write_text(json.dumps(manifest))
            with patch.dict(SECURITY["verify"].__globals__, {"run": lambda *a, **k: subprocess.CompletedProcess([], 0, DIGEST + "\n")}):
                self.assertEqual(SECURITY["verify"](candidate)["commit"], "a" * 40)
                for name in names:
                    (candidate / name).write_text("changed")
                    with self.subTest(name=name), self.assertRaises(ValueError):
                        SECURITY["verify"](candidate)
                    (candidate / name).write_text("original")
                (candidate / "scan-summary.json").write_text(json.dumps({"passed": True, "manifest_sha256": "wrong"}))
                with self.assertRaises(ValueError):
                    SECURITY["verify"](candidate, candidate)
                with self.assertRaises(ValueError):
                    SECURITY["verify"](candidate, version="2.0.0")
                (candidate / "scan-summary.json").write_text(json.dumps({"passed": True, "scope": "test",
                    "manifest_sha256": SECURITY["checksum"](candidate / "security-manifest.json")}))
                with self.assertRaisesRegex(ValueError, "does not approve"):
                    SECURITY["verify"](candidate, candidate)

    def test_bad_download_does_not_replace_installed_tool(self):
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary)
            (destination / "tool").write_bytes(b"existing")
            with patch("urllib.request.urlopen", return_value=io.BytesIO(b"tampered")):
                with self.assertRaises(ValueError):
                    INSTALLER["install"]("tool", {"url": "https://example.com/tool", "sha256": "0" * 64}, destination)
            self.assertEqual((destination / "tool").read_bytes(), b"existing")


if __name__ == "__main__":
    unittest.main()
