# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check export visibility, access descriptions, and public storage boundaries."""

import json
import unittest

from helpers import load_helpers


class ExportShareTests(unittest.TestCase):
    def setUp(self):
        self.helpers = load_helpers("_s3_exports", "_s3_profile_data", "_export_stac_metadata")
        self.environment = {
            "iam": {"issuerURL": "https://identity.example/realms/test"},
            "ingress": {"domain": "lab.example"},
            "httpRoute": {"enabled": True, "enableS3": True},
        }

    def test_visibility_defaults_private_and_requires_a_boolean(self):
        parse = self.helpers["_s3_exports"]
        source = {"bucket": "test-data", "prefix": "imagery/"}
        exports = parse({"s3": {"exports": {"public": {"source": source}, "rgb": {"source": source}}}})
        self.assertFalse(exports["public"]["public"])
        self.assertEqual(exports["public"], exports["rgb"])
        for value in ("true", "false", 1, None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse({"s3": {"exports": {"rgb": {"source": source, "public": value}}}})
        with self.assertRaises(ValueError):
            parse({"s3": {"exports": {"oauth2": {"source": source}}}})
        self.assertIn("api-data", parse({"s3": {"exports": {"api-data": {"source": source}}}}))

    def test_catalog_name_requires_a_string(self):
        for value in (None, True, 1, ["catalog.parquet"]):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "catalogName must be a string"):
                self.helpers["_s3_exports"]({"s3": {"exports": {
                    "imagery": {"source": {"bucket": "test-data"}, "catalogName": value},
                }}})

    def test_public_reader_contains_only_public_sources(self):
        data = self.helpers["_s3_profile_data"]("test-team", {
            "public": {"bucket": "test-data", "prefix": "public/", "public": True},
            "rgb": {"bucket": "test-data", "prefix": "private/", "public": False},
        })
        self.assertIn("public=upstream:test-data/public/", data["public.conf"])
        self.assertNotIn("private/", data["public.conf"])
        self.assertNotIn("test-team.s3.public.json", data)
        self.assertEqual(json.loads(data["test-team.s3.rgb.json"])["_secret_access_key"], "test-team.s3.rgb")

    def test_access_metadata_matches_visibility_and_external_s3(self):
        metadata = self.helpers["_export_stac_metadata"]
        public = metadata("test-team", "public", {"public": True}, self.environment, "eu-central-1")
        self.assertEqual(public, {"s3": {"endpointUrl": "https://test-team.lab.example", "bucket": "public", "region": "eu-central-1"}})
        private = metadata("test-team", "rgb", {"public": False}, self.environment, "eu-central-1")
        self.assertEqual(private["httpAuth"]["requiredRoles"], private["s3"]["auth"]["requiredRoles"])
        self.assertEqual(private["httpAuth"]["requiredRoles"], ["s3_rgb"])
        self.assertEqual(private["identities"], {"datalab-identity": {
            "discoveryUrl": "https://identity.example/realms/test/.well-known/openid-configuration",
            "tokenRequest": {"client_id": "test-team", "scope": "openid test-team:s3_rgb"},
        }})
        self.assertEqual(private["httpAuth"]["identityRefs"], ["datalab-identity"])
        self.assertEqual(private["s3"]["identityRefs"], ["datalab-identity"])
        self.assertEqual(private["s3"]["credentialProvider"]["signingKeyId"], "test-team.s3.rgb")
        self.environment["httpRoute"]["enableS3"] = False
        self.assertEqual(metadata("test-team", "rgb", {"public": False}, self.environment, ""), {
            "httpAuth": private["httpAuth"], "identities": private["identities"],
        })

    def test_registered_login_client_supplies_machine_readable_token_and_signing_settings(self):
        self.environment["iam"].update(exportLoginClientId="test-login", s3ExportsScopeRef={"name": "test-exports"})
        result = self.helpers["_export_stac_metadata"]("test-team", "composite", {"public": False}, self.environment, "eu-central-1")
        self.assertEqual(result["identities"]["platform-identity"]["tokenRequest"], {"client_id": "test-login", "scope": "openid s3_exports"})
        self.assertEqual(result["s3"]["credentialProvider"], {
            "type": "jwtSessionToken", "signingKeyId": "test-team.s3.composite", "signingValue": "test-team.s3.composite",
        })
        self.assertNotIn("signingId", result["s3"])
        self.assertNotIn("loginScopes", result["httpAuth"])
        self.assertEqual(result["httpAuth"]["identityRefs"], result["s3"]["identityRefs"])
        self.assertEqual(result["s3"]["identityRefs"], ["datalab-identity", "platform-identity"])


if __name__ == "__main__":
    unittest.main()
