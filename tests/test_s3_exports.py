# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check virtual S3 source boundaries and the rclone lookup protocol."""

import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

import yaml

from helpers import ROOT, load_helpers


class S3ExportTests(unittest.TestCase):
    def setUp(self):
        self.helpers = load_helpers("_s3_exports", "_s3_profile_data")
        self.source = {"bucket": "satellite-data", "prefix": "processed/region-a/"}

    def test_sources_reject_paths_that_can_escape_or_alias_a_prefix(self):
        for prefix in ("/private/", "../private/", "project/../private/", "a//b/", "a\\b/", "a\n/", "a"):
            with self.subTest(prefix=prefix), self.assertRaises(ValueError):
                self.helpers["_s3_exports"]({"s3": {"exports": {
                    "project-a": {"source": {**self.source, "prefix": prefix}},
                }}})

    def test_lookup_accepts_rclone_json_and_observes_added_profiles(self):
        runtime = yaml.safe_load((ROOT / "templates/data/s3-runtime.yaml").read_text())["data"]
        with TemporaryDirectory(prefix="test-s3-profiles-") as directory:
            root = Path(directory)
            program = root / "lookup.sh"
            program.write_text(runtime["resolve-profile.sh"])

            def lookup(key, indent=None):
                return subprocess.run(
                    ["sh", str(program), str(root)],
                    input=json.dumps({"client_ip": "127.0.0.1", "user": key}, indent=indent),
                    text=True, capture_output=True, check=False,
                )

            key = "test-team.s3.project-a"
            self.assertNotEqual(lookup(key).returncode, 0)
            data = self.helpers["_s3_profile_data"]("test-team", {"project-a": self.source})
            (root / (key + ".json")).write_text(data[key + ".json"])
            for indent in (None, "\t"):
                response = lookup(key, indent)
                self.assertEqual(response.returncode, 0, response.stderr)
                self.assertEqual(json.loads(response.stdout), json.loads(data[key + ".json"]))
            for unknown in ("missing", "../../private", 'a"user":"test-team.s3.project-a'):
                response = lookup(unknown)
                self.assertNotEqual(response.returncode, 0)
                self.assertEqual(response.stdout, "")


if __name__ == "__main__":
    unittest.main()
