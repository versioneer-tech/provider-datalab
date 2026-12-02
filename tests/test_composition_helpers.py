# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check random credentials, stored values, and service name separation."""

import ast
import base64
import secrets
import unittest

from helpers import HELPER_SOURCE, load_helpers


class HelperTests(unittest.TestCase):
    def token(self, stored=None, old=None):
        namespace = load_helpers("_b64get_any")
        namespace.update(secrets=secrets, require_secret=lambda *args: stored or {})
        tree = ast.parse(HELPER_SOURCE)
        function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "_service_token")
        exec(ast.get_source_segment(HELPER_SOURCE, function), namespace)
        return namespace["_service_token"](None, None, "test-auth", "test-auth", "test-team", old=old)

    def test_new_credentials_have_independent_random_entropy(self):
        first, second = self.token(), self.token()
        self.assertNotEqual(first, second)
        self.assertGreaterEqual(len(first), 40)
        self.assertEqual(len(base64.urlsafe_b64decode(first + "=")), 32)

    def test_reconciliation_retains_a_stored_password(self):
        stored = {"data": {"password": base64.b64encode(b"test-random-password").decode()}}
        self.assertEqual(self.token(stored), "test-random-password")

    def test_identity_names_preserve_hyphens_and_distinguish_component_boundaries(self):
        name = load_helpers("_identity_name")["_identity_name"]
        self.assertEqual(name("s-joe", "s3", "all"), "s-joe.s3.all")
        self.assertNotEqual(name("s-joe", "vclusters", "vc0-demo", "admin"),
                            name("s-joe", "vclusters", "vc0", "demo-admin"))
        first = name("test-team", "vclusters", "a" * 63, "demo")
        second = name("test-team", "vclusters", "a" * 62 + "b", "demo")
        self.assertLessEqual(len(first), 63)
        self.assertNotEqual(first, second)
        self.assertEqual(first, name("test-team", "vclusters", "a" * 63, "demo"))


if __name__ == "__main__":
    unittest.main()
