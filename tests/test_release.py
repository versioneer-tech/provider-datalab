# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check release reuse, fallback, and failure handling with synthetic runs."""

from copy import deepcopy
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
CHECKS = runpy.run_path(str(ROOT / "scripts/release-checks.py"))
RELEASE = runpy.run_path(str(ROOT / "scripts/release.py"))
COMMIT = "a" * 40
JOBS = {name: "success" for name in (
    "changes", "documentation", "runtime_checks", "security_checks", "required_checks",
)}


class ReleaseChecksTests(unittest.TestCase):
    def setUp(self):
        self.run = {
            "id": 1, "run_attempt": 1, "head_sha": COMMIT, "head_branch": "release/main",
            "status": "completed", "conclusion": "success", "event": "push",
            "html_url": "https://example.test/runs/1",
        }
        self.runs = [self.run]
        self.releases = []
        self.jobs = dict(JOBS)
        self.messages = []

    def api(self, path):
        if path == "repos/test/project":
            return {"default_branch": "release/main"}
        if path.endswith("/branches/release%2Fmain"):
            return {"protected": True}
        if "/compare/" in path:
            return {"merge_base_commit": {"sha": COMMIT}}
        if "/workflows/pr.yaml/runs?" in path:
            return {"workflow_runs": self.runs}
        if "/workflows/tag.yaml/runs?" in path:
            return {"workflow_runs": self.releases}
        called_workflow = "/runs/2/" in path
        return {"jobs": [{"name": "full_tests / " + name if called_workflow and name != "full_tests" else name,
                          "conclusion": state}
                         for name, state in self.jobs.items()]}

    def select(self, wait=0):
        with patch.dict(CHECKS["select"].__globals__, api=self.api):
            return CHECKS["select"]("test/project", COMMIT, 2, wait, self.messages.append)

    def test_exact_commit_reuses_full_tests_or_runs_the_missing_cycle(self):
        cases = (
            ({}, False), ({"event": "workflow_dispatch"}, False),
            ({"head_sha": "b" * 40}, True), ({"head_branch": "topic"}, True),
            ({"event": "pull_request"}, True),
        )
        for changes, expected in cases:
            with self.subTest(changes=changes):
                self.runs = [{**self.run, **changes}]
                self.assertEqual(self.select(), expected)
        self.runs = []
        self.assertTrue(self.select())
        self.runs = [self.run]
        self.jobs.update(runtime_checks="skipped", security_checks="skipped")
        self.assertTrue(self.select())

    def test_failed_cancelled_or_incomplete_tests_block_without_a_fallback(self):
        for state in ("failure", "cancelled", "timed_out", None, "skipped"):
            with self.subTest(state=state):
                self.jobs = {**JOBS, "runtime_checks": state}
                with self.assertRaisesRegex(ValueError, "no automatic retry"):
                    self.select()
        self.jobs = dict(JOBS)
        del self.jobs["security_checks"]
        with self.assertRaises(ValueError):
            self.select()
        for conclusion in ("failure", "cancelled"):
            self.run["conclusion"] = conclusion
            with self.subTest(conclusion=conclusion), self.assertRaises(ValueError):
                self.select()

    def test_active_main_tests_are_awaited_and_timeout_blocks_publication(self):
        self.run["status"] = "in_progress"
        with self.assertRaisesRegex(ValueError, "Timed out"):
            self.select()

        def finish(_):
            self.run["status"] = "completed"

        with patch("time.sleep", side_effect=finish):
            self.assertFalse(self.select(wait=60))
        self.assertTrue(any("Wait for Tests" in message for message in self.messages))

    def test_retry_reuses_completed_full_tests_from_an_earlier_release_attempt(self):
        self.runs = []
        self.releases = [{**self.run, "id": 2, "status": "in_progress", "run_attempt": 2}]
        self.assertFalse(self.select())
        self.releases[0]["run_attempt"] = 1
        self.assertTrue(self.select())
        self.releases[0].update(run_attempt=2)
        self.jobs["runtime_checks"] = "failure"
        with self.assertRaisesRegex(ValueError, "full Tests failed"):
            self.select()

    def test_parent_only_failed_full_tests_block_retry(self):
        self.runs = []
        self.releases = [{**self.run, "id": 2, "status": "in_progress", "run_attempt": 2}]
        for state in ("cancelled", "failure", None):
            self.jobs = {"full_tests": state}
            with self.subTest(state=state), self.assertRaisesRegex(ValueError, "full Tests failed or incomplete"):
                self.select()
        self.jobs = {"full_tests": "skipped"}
        self.assertTrue(self.select())

    def test_unprotected_branch_or_api_failure_blocks_publication(self):
        for protected in (False, None, "true"):
            with self.subTest(protected=protected), patch.dict(
                CHECKS["require_protected_branch"].__globals__,
                api=unittest.mock.Mock(side_effect=[
                    {"default_branch": "main"}, {"protected": protected},
                ]),
            ), self.assertRaises(ValueError):
                CHECKS["require_protected_branch"]("test/project")
        with patch.dict(CHECKS["select"].__globals__, api=unittest.mock.Mock(side_effect=OSError)), \
                self.assertRaises(OSError):
            CHECKS["select"]("test/project", COMMIT, 2, 0, self.messages.append)

    def test_selection_reads_beyond_the_first_page(self):
        batches = [{"workflow_runs": [{"id": index} for index in range(100)]},
                   {"workflow_runs": [{"id": 100}]}]
        with patch.dict(CHECKS["pages"].__globals__, api=unittest.mock.Mock(side_effect=batches)):
            self.assertEqual(len(list(CHECKS["pages"]("runs?head_sha=" + COMMIT, "workflow_runs"))), 101)

    def test_off_branch_commit_and_incomplete_release_attempt_block(self):
        with patch.dict(CHECKS["require_protected_branch"].__globals__, api=unittest.mock.Mock(side_effect=[
            {"default_branch": "main"}, {"protected": True}, {"merge_base_commit": {"sha": "b" * 40}},
        ])), self.assertRaisesRegex(ValueError, "belong to"):
            CHECKS["require_protected_branch"]("test/project", COMMIT)
        self.runs = []
        self.releases = [{**self.run, "id": 2, "status": "in_progress", "run_attempt": 2}]
        self.jobs.pop("security_checks")
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.select()


class PublicationRecoveryTests(unittest.TestCase):
    releases_api = "repos/test/project/releases"
    upload_url = "https://uploads.github.com/repos/test/project/releases/7/assets"

    def test_interrupted_publication_reuses_the_original_artifact_pair(self):
        publish = RELEASE["publish"]
        security = RELEASE["SECURITY"]
        tag = "1.0.0-rc.1"
        image, digest = "ghcr.io/test/project", "sha256:" + "b" * 64
        manifest = {"image": image, "image_digest": digest, "files": ["datalab.xpkg"]}
        assets = {}
        uploads = []
        registry_pushes = []
        release = None

        def commands(arguments, stdout=None, **_kwargs):
            nonlocal release
            command = arguments[1:3]
            if command == ["api", "--paginate"]:
                saved_assets = [{"id": number, "name": name} for number, name in enumerate(assets, 1)]
                result = [] if release is None else [{**release, "assets": saved_assets}]
                return subprocess.CompletedProcess(arguments, 0, json.dumps([result]), "")
            if command == ["api", f"repos/test/project/git/ref/tags/{tag}"]:
                return subprocess.CompletedProcess(arguments, 0, json.dumps({"object": {"type": "commit", "sha": COMMIT}}), "")
            if command == ["api", self.releases_api]:
                self.assertIsNone(release)
                marker = next(field.removeprefix("body=") for field in arguments if field.startswith("body="))
                release = {"id": 7, "tag_name": "untagged-fixture", "draft": True, "body": marker, "assets": [],
                           "upload_url": self.upload_url + "{?name,label}"}
                return subprocess.CompletedProcess(arguments, 0, json.dumps(release), "")
            if command[0] == "api" and command[1].startswith(self.releases_api + "/assets/"):
                asset_id = int(command[1].rsplit("/", 1)[1])
                stdout.write(assets[list(assets)[asset_id - 1]])
            elif command[0] == "api" and command[1].startswith(self.upload_url + "?name="):
                source = Path(arguments[-1])
                if source.name == "datalab.xpkg" and source.name not in uploads:
                    uploads.append(source.name)
                    raise subprocess.CalledProcessError(1, arguments)
                uploads.append(source.name)
                assets[source.name] = source.read_bytes()
                return subprocess.CompletedProcess(arguments, 0, "{}", "")
            elif command == ["api", self.releases_api + "/7"]:
                release.update(tag_name=tag, draft=False)
                return subprocess.CompletedProcess(arguments, 0, json.dumps(release), "")
            elif command[0] == "digest":
                if registry_pushes:
                    return subprocess.CompletedProcess(arguments, 0, digest, "")
                return subprocess.CompletedProcess(arguments, 1, "", "MANIFEST_UNKNOWN")
            elif command[0] == "push":
                registry_pushes.append(Path(arguments[2]).read_bytes())
            else:
                self.fail(f"Unexpected command {arguments}")
            return subprocess.CompletedProcess(arguments, 0, "", "")

        with tempfile.TemporaryDirectory() as temporary:
            candidate, reports = (Path(temporary) / name for name in ("candidate", "reports"))
            candidate.mkdir()
            reports.mkdir()
            for name in ("datalab.xpkg", "security-manifest.json"):
                (candidate / name).write_text("Saved package")
            (reports / "scan-summary.json").write_text("Saved scan")
            with patch.object(security, "verify", return_value=manifest), patch.object(subprocess, "run", side_effect=commands):
                with self.assertRaises(subprocess.CalledProcessError):
                    publish("test/project", candidate, reports, tag, COMMIT, 10, 11, 12)
                self.assertEqual(list(assets), ["publication.json"])
                self.assertTrue(release["draft"])
                self.assertEqual(registry_pushes, [])
                with self.assertRaisesRegex(ValueError, "different publication inputs"):
                    publish("test/project", candidate, reports, tag, COMMIT, 20, 21, 12)
                self.assertEqual(list(assets), ["publication.json"])
                publish("test/project", candidate, reports, tag, COMMIT, 10, 11, 12)
            self.assertFalse(release["draft"])
            self.assertEqual(uploads.count("publication.json"), 1)
            self.assertEqual(registry_pushes, [b"Saved package"])
            publication = json.loads(assets["publication.json"])
            self.assertEqual((publication["candidate_artifact_id"], publication["reports_artifact_id"]), (10, 11))

    def test_report_archive_is_stable_across_retries(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            reports = root / "reports"
            reports.mkdir()
            report = reports / "summary.md"
            report.write_text("Test scan")
            first = root / "first.tar.gz"
            second = root / "second.tar.gz"
            RELEASE["report_archive"](reports, first)
            os.utime(report, (1, 1))
            RELEASE["report_archive"](reports, second)
            self.assertEqual(first.read_bytes(), second.read_bytes())

    def test_existing_assets_are_verified_before_resuming_uploads(self):
        for changed in (False, True):
            with self.subTest(changed=changed), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                missing = root / "package.cdx.json"
                missing.write_text("Test inventory")
                existing = root / "publication.json"
                existing.write_text("Test publication")
                actions = []

                def run(arguments, stdout=None, **_kwargs):
                    endpoint = arguments[2]
                    if endpoint == "--paginate":
                        actions.append("list")
                        self.assertEqual(arguments[2:], ["--paginate", "--slurp", self.releases_api])
                        info = {"id": 7, "tag_name": "1.0.0-rc.1", "draft": True,
                                "assets": [{"id": 1, "name": existing.name}],
                                "upload_url": self.upload_url + "{?name,label}"}
                        pages = [[{"tag_name": "0.9.0", "draft": False}], [info]]
                        return subprocess.CompletedProcess(arguments, 0, json.dumps(pages), "")
                    if endpoint == self.releases_api + "/assets/1":
                        actions.append("download")
                        stdout.write(b"Changed" if changed else existing.read_bytes())
                        return subprocess.CompletedProcess(arguments, 0)
                    if endpoint == f"{self.upload_url}?name={missing.name}":
                        actions.append("upload")
                        self.assertEqual(arguments[-1], str(missing))
                        return subprocess.CompletedProcess(arguments, 0, "{}", "")
                    self.fail(f"Unexpected release operation: {arguments}")

                with patch.object(RELEASE["subprocess"], "run", side_effect=run):
                    arguments = ("test/project", "1.0.0-rc.1", COMMIT, [missing, existing])
                    if changed:
                        with self.assertRaisesRegex(ValueError, "Existing release asset differs"):
                            RELEASE["upload_assets"](*arguments)
                    else:
                        self.assertEqual(RELEASE["upload_assets"](*arguments)["id"], 7)
                self.assertEqual(actions, ["list", "download"] if changed else ["list", "download", "upload"])

    def test_resume_rejects_draft_without_saved_artifact_identity(self):
        info = {"id": 7, "tag_name": "1.0.0", "draft": True, "assets": [{"id": 1, "name": "datalab.xpkg"}]}
        result = subprocess.CompletedProcess([], 0, json.dumps([[info]]), "")
        with tempfile.TemporaryDirectory() as temporary, \
                patch.object(RELEASE["subprocess"], "run", return_value=result) as run:
            publication = Path(temporary) / "publication.json"
            publication.write_text("Test publication")
            with self.assertRaisesRegex(ValueError, "no saved candidate and report identity"):
                RELEASE["upload_assets"]("test/project", "1.0.0", COMMIT, [publication, Path("datalab.xpkg")])
        run.assert_called_once()

    def test_release_lookup_failure_or_duplicate_stops_before_writes(self):
        info = {"id": 7, "tag_name": "1.0.0", "draft": True, "assets": []}
        for response, error in (
            (subprocess.CalledProcessError(1, ["gh", "api"], stderr="HTTP 503"), subprocess.CalledProcessError),
            (subprocess.CompletedProcess([], 0, json.dumps([[info], [{**info, "id": 8}]]), ""), ValueError),
        ):
            with self.subTest(error=error), tempfile.TemporaryDirectory() as temporary, \
                    patch.object(RELEASE["subprocess"], "run", side_effect=[response]) as run:
                publication = Path(temporary) / "publication.json"
                publication.write_text("Test publication")
                with self.assertRaises(error):
                    RELEASE["upload_assets"]("test/project", "1.0.0", COMMIT, [publication])
                run.assert_called_once()

    def test_new_release_verifies_the_draft_before_uploading(self):
        def result(value):
            return subprocess.CompletedProcess([], 0, json.dumps(value), "")

        tag = "1.0.0-rc.1"
        with tempfile.TemporaryDirectory() as temporary:
            publication = Path(temporary) / "publication.json"
            publication.write_text("Test publication")
            marker = f"<!-- publication {tag} {RELEASE['SECURITY'].checksum(publication)} -->"
            info = {"id": 7, "tag_name": "untagged-fixture", "draft": True, "assets": [], "body": marker,
                    "upload_url": self.upload_url + "{?name,label}"}
            with patch.object(RELEASE["subprocess"], "run", side_effect=[result([[]]), result(info), result({})]) as run:
                self.assertEqual(RELEASE["upload_assets"]("test/project", tag, COMMIT, [publication]), info)
        commands = [call.args[0] for call in run.call_args_list]
        self.assertEqual([command[1:3] for command in commands], [
            ["api", "--paginate"], ["api", self.releases_api], ["api", self.upload_url + "?name=publication.json"],
        ])
        self.assertIn("body=" + marker, commands[1])
        self.assertIn("prerelease=true", commands[1])

    def test_remote_tag_check_resolves_an_annotated_tag_and_fails_if_missing(self):
        check = RELEASE["check_remote_tag"]
        missing = subprocess.CalledProcessError(1, ["gh", "api"], stderr="HTTP 404")
        for responses, error in (
            ([{"object": {"type": "tag", "sha": "b" * 40}}, {"object": {"type": "commit", "sha": COMMIT}}], None),
            ([missing], subprocess.CalledProcessError),
        ):
            with self.subTest(error=error), patch.dict(check.__globals__, api=unittest.mock.Mock(side_effect=responses)):
                if error:
                    with self.assertRaises(error):
                        check("test/project", "1.0.0", COMMIT)
                else:
                    check("test/project", "1.0.0", COMMIT)

    def test_download_checks_the_saved_commit_and_both_registry_references(self):
        download = RELEASE["download"]
        image, tag, digest = "ghcr.io/test/project", "1.0.0", "sha256:" + "b" * 64
        manifest = {"image": image, "image_digest": digest, "commit": COMMIT}
        security = RELEASE["SECURITY"]
        for tag_matches in (True, False):
            with self.subTest(tag_matches=tag_matches), tempfile.TemporaryDirectory() as temporary:
                remote = unittest.mock.Mock(side_effect=None if tag_matches else ValueError("Tag mismatch"))
                command = unittest.mock.Mock(return_value=subprocess.CompletedProcess([], 0, digest, ""))
                with patch.dict(download.__globals__, api=lambda _path: {"draft": False}, check_remote_tag=remote), \
                        patch.object(security, "verify", return_value=manifest), patch.object(security, "run", command):
                    if tag_matches:
                        download("test/project", tag, Path(temporary) / "saved")
                    else:
                        with self.assertRaisesRegex(ValueError, "Tag mismatch"):
                            download("test/project", tag, Path(temporary) / "saved")
                remote.assert_called_once_with("test/project", tag, COMMIT)
                registry_checks = [call.args[0][-1] for call in command.call_args_list if call.args[0][1] == "digest"]
                self.assertEqual(registry_checks, [image + ":" + tag, image + "@" + digest] if tag_matches else [])

    def test_publish_finalizes_only_a_verified_draft_with_the_checked_tag(self):
        repository, tag = "test/project", "1.0.0-rc.1"
        image, digest = "ghcr.io/test/project", "sha256:" + "b" * 64
        release_api = self.releases_api + "/7"
        for draft, final_commit in ((True, COMMIT), (False, COMMIT), (True, "c" * 40)):
            with self.subTest(draft=draft, final_commit=final_commit), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                candidate, reports = root / "candidate", root / "reports"
                candidate.mkdir()
                reports.mkdir()
                for name in ("datalab.xpkg", "security-manifest.json"):
                    (candidate / name).write_text("Saved candidate")
                (reports / "summary.md").write_text("Passing scan")
                (reports / "scan-summary.json").write_text("{}")
                operations = []
                remote_commits = iter((COMMIT, final_commit))

                def run(arguments, **_kwargs):
                    operations.append(arguments)
                    if arguments[1] == "digest":
                        return subprocess.CompletedProcess(arguments, 0, digest, "")
                    if arguments[1:3] == ["api", f"repos/{repository}/git/ref/tags/{tag}"]:
                        info = {"object": {"type": "commit", "sha": next(remote_commits)}}
                        return subprocess.CompletedProcess(arguments, 0, json.dumps(info), "")
                    if arguments[1:3] == ["api", "--paginate"]:
                        return subprocess.CompletedProcess(arguments, 0, "[[]]", "")
                    self.assertEqual(arguments[1:5], ["api", release_api, "--method", "PATCH"])
                    info = {"id": 7, "tag_name": tag, "draft": False}
                    return subprocess.CompletedProcess(arguments, 0, json.dumps(info), "")

                security = RELEASE["SECURITY"]
                manifest = {"image": image, "image_digest": digest, "files": ["datalab.xpkg"]}
                publish = RELEASE["publish"]
                upload = unittest.mock.Mock(return_value={"id": 7, "draft": draft})
                with patch.object(security, "verify", return_value=manifest), \
                        patch.object(RELEASE["subprocess"], "run", side_effect=run), \
                        patch.dict(publish.__globals__, upload_assets=upload):
                    if final_commit == COMMIT:
                        publish(repository, candidate, reports, tag, COMMIT, 10, 11, 12)
                    else:
                        with self.assertRaisesRegex(ValueError, "tag does not match the checked commit"):
                            publish(repository, candidate, reports, tag, COMMIT, 10, 11, 12)
                upload.assert_called_once()
                self.assertEqual(upload.call_args.args[:3], (repository, tag, COMMIT))
                self.assertEqual(upload.call_args.args[3][0].name, "publication.json")
                edits = [arguments for arguments in operations if arguments[1:3] == ["api", release_api]]
                self.assertEqual(len(edits), int(draft and final_commit == COMMIT))
                if edits:
                    self.assertIn("draft=false", edits[0])
                    self.assertIn("tag_name=" + tag, edits[0])
                    self.assertIn("target_commitish=" + COMMIT, edits[0])
                    self.assertIn("make_latest=false", edits[0])
                    self.assertIn("prerelease=true", edits[0])


class RequiredChecksTests(unittest.TestCase):
    def test_tag_and_manual_runs_always_select_full_checks(self):
        workflow = yaml.safe_load((ROOT / ".github/workflows/pr.yaml").read_text())
        script = workflow["jobs"]["changes"]["steps"][1]["run"]
        cases = (("push", "refs/tags/1.0.0", False),
                 ("workflow_dispatch", "refs/heads/main", False),
                 ("push", "refs/heads/main", True),
                 ("pull_request", "refs/pull/1/merge", True))
        for event, ref, compare in cases:
            with self.subTest(event=event, ref=ref), tempfile.TemporaryDirectory() as temporary:
                output = Path(temporary) / "output"
                result = subprocess.run(
                    ["bash", "-c", 'python3() { printf "%s\\n" "$*"; }; ' + script],
                    env={"PATH": "/usr/bin:/bin", "EVENT_NAME": event, "GITHUB_REF": ref,
                         "GITHUB_OUTPUT": str(output), "BASE_REVISION": "base", "HEAD_REVISION": "head"},
                    capture_output=True, text=True,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual("--base" in output.read_text(), compare)

    def test_only_selected_job_states_pass(self):
        gate = yaml.safe_load((ROOT / ".github/workflows/pr.yaml").read_text())["jobs"]["required_checks"]
        script = gate["steps"][0]["run"]
        variables = {"changes": "CHANGE_RESULT", "documentation": "DOC_RESULT",
                     "runtime_checks": "RUNTIME_RESULT", "security_checks": "SECURITY_RESULT"}
        for docs_only in ("true", "false"):
            results = {"PATH": "/usr/bin:/bin", "DOCS_ONLY": docs_only}
            results.update({variable: "skipped" if docs_only == "true" and job in
                            {"runtime_checks", "security_checks"} else "success"
                            for job, variable in variables.items()})
            cases = [(results, True)]
            for variable in (*variables.values(), "DOCS_ONLY"):
                for state in ("failure", "cancelled", "", "unexpected", "skipped", "success"):
                    if state != results[variable]:
                        changed = deepcopy(results)
                        changed[variable] = state
                        cases.append((changed, False))
            for values, expected in cases:
                with self.subTest(values=values):
                    result = subprocess.run(["bash", "-c", script], env=values, capture_output=True)
                    self.assertEqual(result.returncode == 0, expected, result.stderr)


class ReleaseWorkflowTests(unittest.TestCase):
    def test_docs_alias_requires_the_newest_published_and_deployed_stable(self):
        steps = yaml.safe_load((ROOT / ".github/workflows/tag.yaml").read_text())["jobs"]["build_docs"]["steps"]
        deploy = next(step["run"] for step in steps if step.get("name") == "Publish versioned documentation")
        commands = '''
gh() { :; }
git() { :; }
uv() {
  case "$*" in
    *'scripts/release.py latest'*) printf '%s\\n' "$published_latest" ;;
    *'mike list'*) printf '[{"version":"%s"}]\\n' "$newest_deployed" ;;
    *'mike deploy'*|*'mike set-default'*) printf '%s\\n' "$*" ;;
    *) return 1 ;;
  esac
}
'''
        for latest, deployed, uses_alias in (("true", "1.0.1", True), ("false", "1.0.1", False),
                                             ("true", "1.0.3", False)):
            with self.subTest(latest=latest, deployed=deployed):
                result = subprocess.run(["bash", "-c", commands + deploy], check=True, text=True, capture_output=True,
                                        env={"PATH": "/usr/bin:/bin", "GITHUB_REF_NAME": "1.0.2",
                                             "GITHUB_REPOSITORY": "test/project", "published_latest": latest,
                                             "newest_deployed": deployed})
                self.assertIn("mike deploy -b gh-pages 1.0.2", result.stdout)
                self.assertEqual("--update-alias" in result.stdout, uses_alias)
                self.assertEqual("mike set-default" in result.stdout, uses_alias)

    def test_release_docs_use_matching_checkout_package_and_source_links(self):
        workflow = yaml.safe_load((ROOT / ".github/workflows/tag.yaml").read_text())
        step = next(step for step in workflow["jobs"]["build_docs"]["steps"]
                    if step.get("name") == "Set documentation version and source links")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "docs").mkdir()
            guide = root / "docs/install.md"
            guide.write_text(
                "git clone --branch <!version!> --depth 1 https://github.com/versioneer-tech/provider-datalab.git\n"
                "package: ghcr.io/versioneer-tech/provider-datalab:<!version!>\n"
                "https://github.com/versioneer-tech/provider-datalab/blob/main/SECURITY.md#identity-prerequisites\n"
                "https://github.com/versioneer-tech/provider-datalab/tree/main/dependencies\n"
                "https://raw.githubusercontent.com/versioneer-tech/provider-datalab/main/examples/volume-pod.yaml\n"
                "https://example.com/main/keep\n"
            )
            subprocess.run(["bash", "-c", step["run"]], cwd=root, check=True,
                           env={"PATH": "/usr/bin:/bin", "GITHUB_REF_NAME": "1.0.0-rc.5"})
            content = guide.read_text()
            self.assertIn("--branch 1.0.0-rc.5", content)
            self.assertIn("provider-datalab:1.0.0-rc.5", content)
            self.assertIn("/blob/1.0.0-rc.5/SECURITY.md#identity-prerequisites", content)
            self.assertIn("/tree/1.0.0-rc.5/dependencies", content)
            self.assertIn("/provider-datalab/1.0.0-rc.5/examples/volume-pod.yaml", content)
            self.assertIn("https://example.com/main/keep", content)
            self.assertNotIn("<!version!>", content)

    def test_only_complete_publication_passes(self):
        workflow = yaml.safe_load((ROOT / ".github/workflows/tag.yaml").read_text())
        gate = workflow["jobs"]["required_publication"]
        required = {"select_release_checks", "full_tests", "verify_release_commit",
                    "build_candidate", "publish", "build_docs"}
        self.assertEqual(set(gate["needs"]), required)
        self.assertEqual(gate["if"], "always()")
        self.assertEqual(gate["permissions"], {})
        for selection in ("true", "false"):
            results = {job: {"result": "success"} for job in required}
            results["select_release_checks"]["outputs"] = {"run_full_ci": selection}
            results["full_tests"]["result"] = "success" if selection == "true" else "skipped"
            cases = [("complete publication", results, True)]
            for job in required:
                for state in ("failure", "cancelled", "skipped", "success", None):
                    if state == results[job]["result"]:
                        continue
                    changed = deepcopy(results)
                    if state is None:
                        changed.pop(job)
                    else:
                        changed[job]["result"] = state
                    cases.append((f"{job}={state}", changed, False))
            for invalid in (None, "", "unexpected", True, False):
                changed = deepcopy(results)
                changed["select_release_checks"]["outputs"] = {"run_full_ci": invalid}
                cases.append((f"selection={invalid}", changed, False))
            changed = deepcopy(results)
            changed["publish"] = {}
            cases.append(("missing result", changed, False))
            changed = deepcopy(results)
            changed["unexpected_job"] = {"result": "success"}
            cases.append(("unexpected job", changed, False))
            for name, value, allowed in cases:
                with self.subTest(selection=selection, case=name):
                    result = subprocess.run(
                        ["bash", "-c", gate["steps"][0]["run"]],
                        env={"PATH": "/usr/bin:/bin", "CHECK_RESULTS": json.dumps(value)},
                        capture_output=True, text=True,
                    )
                    self.assertEqual(result.returncode == 0, allowed, result.stderr)

    def test_downstream_jobs_handle_skipped_full_tests(self):
        jobs = yaml.safe_load((ROOT / ".github/workflows/tag.yaml").read_text())["jobs"]
        prerequisites = {"build_candidate": ("verify_release_commit",),
                         "publish": ("verify_release_commit", "build_candidate"),
                         "build_docs": ("publish",)}
        for job, needs in prerequisites.items():
            with self.subTest(job=job):
                condition = jobs[job]["if"]
                self.assertIn("!cancelled()", condition)
                for prerequisite in needs:
                    self.assertIn(f"needs.{prerequisite}.result == 'success'", condition)

    def test_candidate_scan_cannot_be_skipped_or_ignored(self):
        candidate = yaml.safe_load((ROOT / ".github/workflows/tag.yaml").read_text())["jobs"]["build_candidate"]
        scans = [step for step in candidate["steps"] if "scripts/security.py scan" in step.get("run", "")]
        self.assertEqual(len(scans), 1)
        self.assertNotIn("if", scans[0])
        self.assertFalse(scans[0].get("continue-on-error", False))
        self.assertFalse(candidate.get("continue-on-error", False))

    def test_release_smoke_uses_the_package_before_candidate_upload(self):
        job = yaml.safe_load((ROOT / ".github/workflows/tag.yaml").read_text())["jobs"]["build_candidate"]
        steps = job["steps"]
        smoke = next(index for index, step in enumerate(steps) if "verify-registry --kind" in step.get("run", ""))
        upload = next(index for index, step in enumerate(steps) if step.get("id") == "candidate")
        self.assertLess(smoke, upload)
        self.assertIn("--candidate build/candidate/datalab.xpkg", steps[smoke]["run"])
        self.assertEqual(steps[upload]["with"]["path"], "build/candidate/")
        self.assertNotIn("if", steps[smoke])


if __name__ == "__main__":
    unittest.main()
