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

    def test_profile_selects_only_its_configured_virtual_bucket(self):
        data = self.helpers["_s3_profile_data"]("test-team", {"project-a": self.source})
        self.assertNotIn("test-team.s3.all.json", data)
        selected = json.loads(data["test-team.s3.project-a.json"])
        self.assertEqual(selected["type"], "combine")
        self.assertEqual(selected["upstreams"], '"project-a=upstream:satellite-data/processed/region-a/"')
        policy = data["authorization.conf"]
        self.assertIn('"test-team.s3.project-a" "role:test-team:s3_project-a"', policy)
        self.assertNotIn("ws_api", policy)
        self.assertNotIn("role:test-team:s3_all", policy)
        self.assertNotIn("ws_access", policy)
        self.assertNotIn("ws_admin", policy)

    def test_all_is_an_explicit_export_of_one_bucket(self):
        exports = self.helpers["_s3_exports"]({"s3": {"exports": {
            "all": {"source": {"bucket": "satellite-data"}},
        }}})
        data = self.helpers["_s3_profile_data"]("test-team", exports)
        selected = json.loads(data["test-team.s3.all.json"])
        self.assertEqual(selected["type"], "combine")
        self.assertEqual(selected["upstreams"], '"all=upstream:satellite-data/"')
        self.assertIn('"test-team.s3.all" "role:test-team:s3_all"', data["authorization.conf"])

    def test_empty_exports_create_no_profile(self):
        for spec in ({}, {"s3": {}}, {"s3": {"exports": {}}}):
            with self.subTest(spec=spec):
                exports = self.helpers["_s3_exports"](spec)
                self.assertEqual(exports, {})
                data = self.helpers["_s3_profile_data"]("test-team", exports)
                self.assertEqual(set(data), {"authorization.conf"})
                self.assertNotIn("role:", data["authorization.conf"])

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
