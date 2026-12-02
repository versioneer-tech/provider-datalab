# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Reject stale inventories and preserve them when an export fails."""

from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import patch

REQUIREMENTS = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/requirements.py"))


class RequirementTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="test-requirements-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for name in REQUIREMENTS["EXPORTS"]:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("previous inventory\n")

    def test_stale_inventory_fails(self):
        output = subprocess.CompletedProcess([], 0, "pyyaml==6.0.4\n")
        with patch("subprocess.run", return_value=output):
            with self.assertRaisesRegex(ValueError, "Stale security inventory"):
                REQUIREMENTS["check"](self.root)
            REQUIREMENTS["export"](self.root)
            REQUIREMENTS["check"](self.root)

    def test_failed_export_preserves_all_inventories(self):
        before = {name: (self.root / name).read_bytes() for name in REQUIREMENTS["EXPORTS"]}
        output = subprocess.CompletedProcess([], 0, "pyyaml==6.0.4\n")
        with patch("subprocess.run", side_effect=[output, subprocess.CalledProcessError(1, "uv")]):
            with self.assertRaises(subprocess.CalledProcessError):
                REQUIREMENTS["export"](self.root)
        self.assertEqual(before, {name: (self.root / name).read_bytes() for name in before})


if __name__ == "__main__":
    unittest.main()
