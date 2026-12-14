# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check random credentials, stored values, and service name separation."""

import ast
import base64
import secrets
from types import SimpleNamespace
import unittest

from helpers import HELPER_SOURCE, load_helpers


class HelperTests(unittest.TestCase):
    def test_datalab_names_and_complete_hostnames_fit_namespace_and_dns_limits(self):
        validate = load_helpers('_validate_datalab_names')['_validate_datalab_names']
        for name in ('a' * 64, 'team.example', 'default', 'kube-team', 'workspace'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                validate({'name': name, 'namespace': 'workspace'}, {}, {})
        validate({'name': '0team', 'namespace': 'workspace'}, {}, {})
        metadata = {'name': 'a' * 32, 'namespace': 'workspace'}
        spec = {'stores': {'b' * 30: {'type': 'postgres'}}}
        environment = {'ingress': {'domain': 'example.test'}, 'database': {'tlsRoute': {
            'parentName': 'gateway', 'parentNamespace': 'gateway', 'sectionName': 'postgres'}}}
        validate(metadata, spec, environment)
        spec['stores'] = {'b' * 32: {'type': 'postgres'}}
        with self.assertRaisesRegex(ValueError, 'Generated service hostnames'):
            validate(metadata, spec, environment)
        spec['stores'] = {'pg0': {'type': 'postgres'}}
        for domain in ('a' * 64 + '.test', '.test', '.'.join(['a' * 63] * 4)):
            with self.subTest(domain=domain), self.assertRaisesRegex(ValueError, 'Generated service hostnames'):
                validate(metadata, spec, {**environment, 'ingress': {'domain': domain}})

    def token(self, stored=None, old=None, pending=()):
        namespace = load_helpers("_b64get_any")
        namespace.update(secrets=secrets, require_secret=lambda *args: stored or {}, _to_dict=lambda value: value)
        tree = ast.parse(HELPER_SOURCE)
        function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "_service_token")
        exec(ast.get_source_segment(HELPER_SOURCE, function), namespace)
        observed = {str(index): SimpleNamespace(resource={"spec": {"forProvider": {"manifest": secret}}})
                    for index, secret in enumerate(pending)}
        request = SimpleNamespace(observed=SimpleNamespace(resources=observed))
        return namespace["_service_token"](request, None, "test-auth", "test-auth", "test-team", old=old)

    def test_new_credentials_have_independent_random_entropy(self):
        first, second = self.token(), self.token()
        self.assertNotEqual(first, second)
        self.assertEqual(len(base64.urlsafe_b64decode(first + "=")), 32)

    def test_reconciliation_retains_a_stored_password(self):
        stored = {"data": {"password": base64.b64encode(b"test-random-password").decode()}}
        self.assertEqual(self.token(stored), "test-random-password")

    def test_pending_secret_keeps_credentials_until_native_secret_is_available(self):
        pending = {"apiVersion": "v1", "kind": "Secret",
                   "metadata": {"name": "test-auth", "namespace": "test-team"},
                   "data": {"password": base64.b64encode(self.token().encode()).decode()}}
        expected = base64.b64decode(pending["data"]["password"]).decode()
        observer = {key: value for key, value in pending.items() if key != "data"}
        for order, observed in (("pending only", [pending]), ("observer first", [observer, pending]),
                                ("observer last", [pending, observer])):
            with self.subTest(order=order):
                self.assertEqual(self.token(pending=observed), expected)
        native = {"data": {"password": base64.b64encode(b"test-replacement-password").decode()}}
        self.assertEqual(self.token(native, pending=[observer, pending]), "test-replacement-password")
        self.assertNotEqual(self.token(old=expected, pending=[pending]), expected)
        for metadata in ({"name": "other-auth", "namespace": "test-team"},
                         {"name": "test-auth", "namespace": "other-team"}):
            with self.subTest(metadata=metadata):
                self.assertNotEqual(self.token(pending=[dict(pending, metadata=metadata)]), expected)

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
