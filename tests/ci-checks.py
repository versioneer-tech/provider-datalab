# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check that documentation selection cannot skip runtime changes."""

from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/ci-checks.py"
CHECKS = runpy.run_path(str(SCRIPT))


class CheckSelectionTests(unittest.TestCase):
    def test_documentation_changes(self):
        self.assertTrue(CHECKS["documentation_only"]([
            "README.md", "docs/index.md", "docs/imgs/logo.png", "tests/README.md",
        ]))

    def test_runtime_and_unknown_paths_require_full_checks(self):
        for path in ["composition.yaml", "xrd.yaml", "templates/keycloak/client.yaml",
                     "scripts/ci-checks.py", "tests/ci-checks.py", ".github/workflows/pr.yaml", "unknown.txt",
                     "docs/requirements.txt", "docs/requirements.in", "docs/unknown.py", "mkdocs.yml",
                     "tests/fixture.md", "docs/fixtures/input.md"]:
            with self.subTest(path=path):
                self.assertFalse(CHECKS["documentation_only"](["README.md", path]))

    def test_untracked_code_requires_full_checks(self):
        def git(*arguments):
            if arguments[0] == "rev-parse":
                return b"1234\n"
            return b"README.md\0" if arguments[0] == "diff" else b"scripts/new.py\0"

        with patch.dict(CHECKS["select_checks"].__globals__, {"git": git}):
            self.assertFalse(CHECKS["select_checks"]("HEAD"))

    def test_explicit_head_ignores_local_files(self):
        def git(*arguments):
            if arguments[0] == "rev-parse":
                return b"1234\n"
            if arguments[0] == "diff":
                return b"README.md\0"
            self.fail("An explicit head must not inspect local files")

        with patch.dict(CHECKS["select_checks"].__globals__, {"git": git}):
            self.assertTrue(CHECKS["select_checks"]("base", "head"))

    def test_cancelling_staged_runtime_edit_still_requires_full_checks(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "worktree"
            subprocess.run(["git", "clone", "--quiet", "--shared", "--no-checkout", str(SCRIPT.parents[1]), str(root)],
                           check=True, capture_output=True)
            subprocess.run(["git", "sparse-checkout", "set", "--no-cone", "/README.md", "/scripts/ci-checks.py"],
                           cwd=root, check=True, capture_output=True)
            subprocess.run(["git", "checkout", "--quiet", "HEAD"], cwd=root, check=True, capture_output=True)
            readme = root / "README.md"
            readme.write_text(readme.read_text() + "\nReview the documentation.\n")

            def selected():
                return subprocess.run([sys.executable, str(SCRIPT), "--base", "HEAD"], cwd=root,
                                      check=True, capture_output=True, text=True).stdout

            self.assertEqual(selected(), "docs_only=true\n")
            runtime = root / "scripts/ci-checks.py"
            original = runtime.read_text()
            runtime.write_text(original + "\n# Test runtime edit.\n")
            subprocess.run(["git", "add", "--", "scripts/ci-checks.py"], cwd=root, check=True, capture_output=True)
            runtime.write_text(original)
            self.assertEqual(selected(), "docs_only=false\n")

    def test_empty_or_unavailable_comparison_requires_full_checks(self):
        for arguments in [[], ["--base", "0" * 40, "--head", "HEAD"],
                          ["--base", "HEAD", "--head", "HEAD"]]:
            with self.subTest(arguments=arguments):
                result = subprocess.run([sys.executable, str(SCRIPT), *arguments],
                                        capture_output=True, text=True, check=True)
                self.assertEqual(result.stdout, "docs_only=false\n")


if __name__ == "__main__":
    unittest.main()
