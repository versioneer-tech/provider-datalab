# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check installed platform content and scan inventory boundaries."""

import hashlib
from io import BytesIO
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
COMPONENTS = runpy.run_path(str(ROOT / "scripts/components.py"))
SECURITY = runpy.run_path(str(ROOT / "scripts/security.py"))
TOOL_UPDATES = runpy.run_path(str(ROOT / "scripts/check-tool-updates.py"))


class ComponentTests(unittest.TestCase):
    def test_production_scope_keeps_platform_and_shared_images(self):
        production = set(SECURITY["external_images"](ROOT, "production"))
        tests = set(SECURITY["external_images"](ROOT, "test"))
        self.assertFalse(production & tests)
        self.assertEqual(production | tests, set(SECURITY["external_images"](ROOT)))
        for name in ("cloudnative-pg/cloudnative-pg:", "crossplane/crossplane:",
                     "cloudnative-pg/postgis:", "nginx-unprivileged:"):
            with self.subTest(name=name):
                self.assertTrue(any(name in ref for ref in production))
                self.assertFalse(any(name in ref for ref in tests))
        self.assertTrue(any(ref.startswith("python:") and "alpine" in ref for ref in production))
        for name in ("cgr.dev/chainguard/minio:", "longhornio/longhorn-share-manager:",
                     "kindest/node:", "keycloak/keycloak:"):
            self.assertTrue(any(name in ref for ref in tests))

    def test_platform_images_are_pinned_before_installation(self):
        expected = COMPONENTS["image_pin"]("xpkg.crossplane.io/crossplane/crossplane")
        rendered = COMPONENTS["pin_images"]({"spec": {"containers": [
            {"image": expected.split("@")[0]}]}})
        self.assertEqual(rendered["spec"]["containers"][0]["image"], expected)

    def test_provisioner_creates_pinned_runtime_images(self):
        contour = COMPONENTS["image_pin"]("ghcr.io/projectcontour/contour")
        result = COMPONENTS["pin_images"]({"args": ["gateway-provisioner"],
            "image": contour.split("@")[0]})
        for prefix in ("--contour-image=", "--envoy-image="):
            self.assertTrue(any(arg.startswith(prefix) and "@sha256:" in arg for arg in result["args"]))

    def test_crd_argument_schema_remains_valid(self):
        schema = {"properties": {"args": {"type": "array", "items": {"type": "string"}}}}
        self.assertEqual(COMPONENTS["pin_images"](schema), schema)

    def test_empty_yaml_documents_do_not_reach_kubectl(self):
        result = subprocess.run([sys.executable, str(ROOT / "scripts/components.py")],
                                input="---\napiVersion: v1\nkind: Namespace\nmetadata: {name: test-input}\n---\n",
                                capture_output=True, text=True, check=True)
        self.assertNotIn("null", result.stdout)
        self.assertEqual(result.stdout.count("kind: Namespace"), 1)

    def test_unlisted_platform_image_is_rejected(self):
        for image in ("example.test/new:1.0", "example.test/new", "example.test/new@sha256:invalid"):
            with self.subTest(image=image), self.assertRaisesRegex(ValueError, "Unpinned platform image"):
                COMPONENTS["pin_images"]({"image": image})
        result = subprocess.run([sys.executable, str(ROOT / "scripts/components.py")],
                                input="apiVersion: v1\nkind: Namespace\nmetadata: {name: test-input}\n---\nimage: example.test/new:1.0\n",
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")

    def test_candidate_rejects_unsupported_profile(self):
        with tempfile.TemporaryDirectory() as temporary:
            package = Path(temporary) / "test.xpkg"
            package.write_bytes(b"test")
            result = subprocess.run(["bash", str(ROOT / "tests/integration/run.bash"), "verify-valkey",
                                     "--kind", "--candidate", str(package), "--check"],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn("requires all or verify-registry on Kind", result.stderr)

    def test_tool_update_authentication_is_limited_to_https_github_api_requests(self):
        cases = (("https://api.github.com/repos/test/tool/releases/latest", "Bearer test-token"),
                 ("https://example.test/versions.json", None),
                 ("http://api.github.com/repos/test/tool/releases/latest", None))
        for url, expected in cases:
            with self.subTest(url=url), patch("os.getenv", return_value="test-token"), patch(
                    "urllib.request.urlopen", return_value=BytesIO(b"{}")) as fetch:
                TOOL_UPDATES["fetch"](url)
                request = fetch.call_args.args[0]
                self.assertEqual(request.unredirected_hdrs.get("Authorization"), expected)
                self.assertNotIn("Authorization", request.headers)

    def test_changed_download_is_rejected_before_installation(self):
        with tempfile.TemporaryDirectory() as temporary:
            namespace = COMPONENTS["artifact"].__globals__
            lock = {"artifacts": {"test": {"filename": "test.yaml", "url": "https://example.test/input",
                     "sha256": hashlib.sha256(b"checked").hexdigest()}}}
            import io
            with patch.dict(namespace, ROOT=Path(temporary), LOCK=lock), patch(
                    "urllib.request.urlopen", return_value=io.BytesIO(b"changed")):
                with self.assertRaisesRegex(ValueError, "Checksum mismatch"):
                    COMPONENTS["artifact"]("test")
                self.assertFalse((Path(temporary) / "build/components/test.yaml").exists())


if __name__ == "__main__":
    unittest.main()
