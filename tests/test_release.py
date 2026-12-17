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

                def run(arguments, **_kwargs):
                    command = "api" if arguments[1] == "api" else arguments[2]
                    actions.append(command)
                    if command == "api":
                        self.assertEqual(arguments[2:], ["--paginate", "--slurp", "repos/test/project/releases"])
                        info = {"tag_name": "1.0.0-rc.1", "draft": True, "assets": [{"name": existing.name}]}
                        return subprocess.CompletedProcess(arguments, 0, json.dumps([[{"tag_name": "0.9.0"}], [info]]), "")
                    if command == "download":
                        (Path(arguments[-1]) / existing.name).write_text("Changed" if changed else "Test publication")
                    elif command == "upload":
                        self.assertEqual(arguments[-1], str(missing))
                    else:
                        self.fail(f"Unexpected release operation: {command}")
                    return subprocess.CompletedProcess(arguments, 0)

                with patch.object(RELEASE["subprocess"], "run", side_effect=run):
                    if changed:
                        with self.assertRaisesRegex(ValueError, "Existing release asset differs"):
                            RELEASE["upload_assets"]("test/project", "1.0.0-rc.1", [missing, existing])
                    else:
                        self.assertTrue(RELEASE["upload_assets"]("test/project", "1.0.0-rc.1", [missing, existing]))
                self.assertEqual(actions, ["api", "download"] if changed else ["api", "download", "upload"])

    def test_resume_rejects_draft_without_saved_artifact_identity(self):
        info = {"tag_name": "1.0.0", "draft": True, "assets": [{"name": "datalab.xpkg"}]}
        result = subprocess.CompletedProcess([], 0, json.dumps([[info]]), "")
        with patch.object(RELEASE["subprocess"], "run", return_value=result) as run:
            with self.assertRaisesRegex(ValueError, "no saved candidate and report identity"):
                RELEASE["upload_assets"]("test/project", "1.0.0", [Path("publication.json"), Path("datalab.xpkg")])
        run.assert_called_once()

    def test_release_lookup_failure_or_duplicate_stops_before_writes(self):
        info = {"tag_name": "1.0.0", "draft": True, "assets": []}
        for response, error in (
            (subprocess.CalledProcessError(1, ["gh", "api"], stderr="HTTP 503"), subprocess.CalledProcessError),
            (subprocess.CompletedProcess([], 0, json.dumps([[info], [info]]), ""), ValueError),
        ):
            with self.subTest(error=error), patch.object(RELEASE["subprocess"], "run", side_effect=[response]) as run:
                with self.assertRaises(error):
                    RELEASE["upload_assets"]("test/project", "1.0.0", [Path("publication.json")])
                run.assert_called_once()

    def test_new_release_verifies_the_draft_before_uploading(self):
        def result(value):
            return subprocess.CompletedProcess([], 0, json.dumps(value), "")

        tag = "1.0.0-rc.1"
        info = {"tag_name": tag, "draft": True, "assets": []}
        with patch.object(RELEASE["subprocess"], "run", side_effect=[result([[]]), result(None), result([[info]]),
                                                                   result(None)]) as run:
            self.assertTrue(RELEASE["upload_assets"]("test/project", tag, [Path("publication.json")]))
        commands = [call.args[0] for call in run.call_args_list]
        self.assertEqual([command[1:3] for command in commands], [["api", "--paginate"], ["release", "create"],
                                                                 ["api", "--paginate"], ["release", "upload"]])
        self.assertIn("--prerelease", commands[1])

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

    def test_publish_finalizes_only_a_verified_draft_with_the_checked_tag(self):
        repository, tag = "test/project", "1.0.0-rc.1"
        image, digest = "ghcr.io/test/project", "sha256:" + "b" * 64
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
                    if arguments[1] == "api":
                        if arguments[-1] == f"repos/{repository}/git/ref/tags/{tag}":
                            info = {"object": {"type": "commit", "sha": next(remote_commits)}}
                            return subprocess.CompletedProcess(arguments, 0, json.dumps(info), "")
                        return subprocess.CompletedProcess(arguments, 0, "[[]]", "")
                    self.assertEqual(arguments[2], "edit")
                    return subprocess.CompletedProcess(arguments, 0, "", "")

                security = RELEASE["SECURITY"]
                manifest = {"image": image, "image_digest": digest, "files": ["datalab.xpkg"]}
                publish = RELEASE["publish"]
                upload = unittest.mock.Mock(return_value=draft)
                with patch.object(security, "verify", return_value=manifest), \
                        patch.object(RELEASE["subprocess"], "run", side_effect=run), \
                        patch.dict(publish.__globals__, upload_assets=upload):
                    if final_commit == COMMIT:
                        publish(repository, candidate, reports, tag, COMMIT, 10, 11, 12)
                    else:
                        with self.assertRaisesRegex(ValueError, "tag does not match the checked commit"):
                            publish(repository, candidate, reports, tag, COMMIT, 10, 11, 12)
                upload.assert_called_once()
                self.assertEqual(upload.call_args.args[2][0].name, "publication.json")
                edits = [arguments for arguments in operations if arguments[:3] == ["gh", "release", "edit"]]
                self.assertEqual(len(edits), int(draft and final_commit == COMMIT))
                if edits:
                    self.assertIn("--draft=false", edits[0])
                    self.assertIn("--verify-tag", edits[0])
                    self.assertIn("--latest=false", edits[0])
                    self.assertIn("--prerelease=true", edits[0])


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


if __name__ == "__main__":
    unittest.main()
