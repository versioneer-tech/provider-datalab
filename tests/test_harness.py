# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check integration target selection and capability probes."""

import runpy
import base64
import json
import shlex
import subprocess
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError

from helpers import ROOT


class HarnessTests(unittest.TestCase):
    def test_registry_smoke_requires_the_installed_composition_revision(self):
        source = (ROOT / 'tests/integration/verify-registry.bash').read_text()
        body = source.split('main() {\n', 1)[1].split('\n}\n', 1)[0]
        script = '''
set -euo pipefail
PROVIDER_DATALAB_CANDIDATE_COMPOSITION=test-candidate
DATALAB_NAME=test-registry
WORKSPACE_NAMESPACE=test-workspace
require_cluster() { :; }
require_command() { :; }
apply_registry_datalab() { :; }
wait_for_registry() { :; }
run_registry_probe() { printf 'service probe\\n'; }
cleanup_successful_verification() { printf 'cleanup\\n'; }
jq() { printf candidate-revision; }
kube() { printf '%s' "$observed_revision"; }
registry_runtime_namespace=test-runtime
observed_revision="$1"
'''
        script += '\nmain() {\n' + body + '\n}\nmain\n'
        for revision in ('candidate-revision', 'other-revision'):
            with self.subTest(revision=revision):
                result = subprocess.run(['bash', '-c', script, 'test', revision],
                                        capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 0 if revision == 'candidate-revision' else 1, result.stderr)
                self.assertIn('service probe', result.stdout)
                self.assertEqual('cleanup' in result.stdout, revision == 'candidate-revision')

    def test_service_helpers_propagate_mandatory_failures_inside_conditionals(self):
        prefixes = base64.b64encode(json.dumps({'sessions': 'sessions:', 'jobs': 'jobs:'}).encode()).decode()
        setup = '''
set -euo pipefail
POSTGRES_NAMESPACE=test-runtime
DATALAB_NAME=test-team
WORKSPACE_NAMESPACE=test-workspace
CONNECTION_SECRET=test-connection
POSTGRES_URL_KEY=verify_url
STORE_NAMESPACE=test-runtime
store_type=valkey
PROBE_NAME=test-probe
MANIFEST_DIR=/test-manifests
CLIENT_IMAGE=test-image
POSTGRES_CLIENT_IMAGE=test-image
probe_value=test-value
log() { :; }
verify_workload_probes() { [[ "$fault" != probes ]]; }
wait_for_connection_secret() { [[ "$fault" != connection ]]; }
wait_for_runtime_namespace() { [[ "$fault" != discovery ]] || return 1; printf test-runtime; }
resource_budget() { [[ "$fault" != budget ]]; }
render_template() { [[ "$fault" != render ]] || return 1; printf '{}'; }
wait_for_probe() { [[ "$fault" != probe ]]; }
jq() { local body; body="$(cat)"; [[ "$body" != *'"backup":'* ]]; }
kube() {
  [[ "$fault" != "kube-$1" ]] || return 1
  if [[ "$1" == get && "$2" == cluster.* ]]; then
    if [[ "$fault" == backup ]]; then printf '%s' '{"spec":{"backup":{}}}'; else printf '{}'; fi
  elif [[ "$1" == get && "$2" == secret/* ]]; then
    if [[ "$fault" == prefixes ]]; then printf invalid-base64; else printf '%s' "$fixture_prefixes"; fi
  elif [[ "$1" == apply ]]; then
    cat >/dev/null
  fi
}
fault="$1"
fixture_prefixes="$2"
'''
        cases = (
            ('postgres', 'wait_for_postgres', ('kube-wait', 'kube-get', 'connection', 'backup', 'probes')),
            ('postgres', 'run_postgres_probe', ('kube-wait', 'budget', 'kube-delete', 'render', 'kube-apply', 'probe')),
            ('registry', 'wait_for_registry', ('discovery', 'kube-wait', 'kube-rollout', 'probes')),
            ('valkey', 'run_store_probe', ('kube-get', 'prefixes', 'kube-wait', 'kube-delete', 'render', 'kube-apply', 'probe')),
        )
        for service, name, faults in cases:
            source = (ROOT / f'tests/integration/verify-{service}.bash').read_text()
            body = source.split(name + '() {\n', 1)[1].split('\n}\n', 1)[0]
            script = setup + '\n' + name + '() {\n' + body + '\n}\nif ! ' + name + '; then exit 1; fi\n'
            for fault in ('none', *faults):
                with self.subTest(service=service, helper=name, fault=fault):
                    result = subprocess.run(['bash', '-c', script, 'test', fault, prefixes],
                                            capture_output=True, text=True, timeout=10)
                    self.assertEqual(result.returncode, 0 if fault == 'none' else 1, result.stdout + result.stderr)

    def test_valkey_service_checks_continue_without_optional_snapshots(self):
        source = (ROOT / 'tests/integration/verify-valkey.bash').read_text()
        body = source.split('main() {\n', 1)[1].split('\n}\n', 1)[0]
        script = '''
set -euo pipefail
VALKEY_SNAPSHOTS=false
INTEGRATION_DIR=/test-integration
PROVIDER_DATALAB_KUBECONFIG=/test/cluster
KUBECTL_CONTEXT=test-context
WORKSPACE_NAMESPACE=workspace
DATALAB_NAME=test-valkey
require_cluster() { :; }
require_command() { :; }
openssl() { printf test-marker; }
apply_store_datalab() { printf 'apply\\n'; }
wait_for_store() { printf 'ready\\n'; }
run_store_probe() { printf 'service probe\\n'; }
python3() { printf 'connections\\n'; }
verify_valkey_backup() { printf 'backup probe\\n'; }
cleanup_successful_verification() { printf 'cleanup\\n'; }
show_store_diagnostics() { printf 'unexpected diagnostics\\n'; }
snapshot_result="$1"
snapshot_tests_available() { return "$snapshot_result"; }
'''
        script += '\nmain() {\n' + body + '\n}\nmain\n'
        for result_code in ('0', '1'):
            with self.subTest(snapshot_result=result_code):
                result = subprocess.run(['bash', '-c', script, 'test', result_code],
                                        capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('service probe\nconnections\n', result.stdout)
                self.assertIn('cleanup', result.stdout)
                self.assertEqual('backup probe' in result.stdout, result_code == '0')

    def test_browser_only_requests_wait_for_the_browser_rollout(self):
        source = (ROOT / 'tests/integration/verify-s3.bash').read_text()
        body = source.split('verify_disabled_s3() {\n', 1)[1].split('\n}\n', 1)[0]
        script = '''
set -euo pipefail
runtime_namespace=verify-s3
ready=0
log() { :; }
jq() { cat >/dev/null; printf '0\\n'; }
kube() {
  case "$*" in
    'rollout status deployment/package-r '*)
      [[ "$fault" != blocked ]] || return 1
      ready=1 ;;
    'exec '*)
      printf 'browser HTTP request\\n'
      [[ "$ready" == 1 ]] || return 1 ;;
  esac
}
'''
        script += '\nverify_disabled_s3() {\n' + body + '\n}\nfault="$1"\nverify_disabled_s3\n'
        for fault in ('ready', 'blocked'):
            with self.subTest(fault=fault):
                result = subprocess.run(['bash', '-c', script, 'test', fault],
                                        capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 0 if fault == 'ready' else 1, result.stderr)
                self.assertEqual('browser HTTP request' in result.stdout, fault == 'ready')

    def test_focused_units_run_only_the_selected_fixture_and_related_suites(self):
        with TemporaryDirectory(prefix="test-focused-units-") as directory:
            root = Path(directory)
            calls = root / "calls"
            stub = ('#!/bin/bash\n'
                    'printf "%s\\n" "${0##*/} $*" >> ' + shlex.quote(str(calls)) + '\n'
                    'if [[ "${0##*/}" == python3 && "${1:-}" == - ]]; then\n'
                    '  exec /usr/bin/python3 "$@"\n'
                    'fi\n')
            for name in ("python3", "crossplane", "dyff", "docker"):
                tool = root / name
                tool.write_text(stub)
                tool.chmod(0o755)
            for example, suites, count in (("002", "backups stores", 2), ("004", "", 2), ("iam", "token-exchange", 0),
                                           ("s3", "s3-connections s3-exports", 1), ("exports", "export-shares", 0)):
                with self.subTest(example=example):
                    calls.write_text("")
                    result = subprocess.run(["bash", str(ROOT / "tests/unit.bash"), example],
                                            env={"PATH": str(root) + ":/usr/bin:/bin"},
                                            capture_output=True, text=True, timeout=10)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    commands = calls.read_text().splitlines()
                    renders = [line for line in commands if line.startswith("crossplane render ")]
                    self.assertEqual(len(renders), count)
                    fixture = "001" if example == "s3" else example
                    self.assertTrue(all(f"examples/base/{fixture}-lab.yaml" in line for line in renders))
                    executed = [Path(line.split()[1]).stem for line in commands
                                if line.startswith("python3 tests/") and not line.startswith("python3 tests/render.py ")]
                    self.assertCountEqual(executed, suites.split())
                    if example == "s3":
                        self.assertLess(commands.index(renders[0]), min(
                            index for index, line in enumerate(commands) if line.startswith(
                                ("python3 tests/s3-connections.py ", "python3 tests/s3-exports.py "))))
                    self.assertFalse(any("unittest" in line or "tests/environment-" in line
                                         or "tests/response-ttl.py" in line for line in commands))

    def test_admin_requests_continue_after_the_previous_token_expires(self):
        request = runpy.run_path(str(ROOT / "tests/vcluster/e2e.py"))["admin_identity"]
        current_token = "first-test-token"

        def respond(value, **_):
            if value.get_header("Authorization") != "Bearer " + current_token:
                raise HTTPError(value.full_url, 401, "Expired test token", {}, None)
            return BytesIO(b'{"realm":"integration"}')

        with patch.dict(request.__globals__, admin_token=lambda: current_token, urlopen=respond):
            with patch.object(request.__globals__["ssl"], "create_default_context", return_value=None):
                self.assertEqual(request("/admin/realms/integration")["realm"], "integration")
                current_token = "renewed-test-token"
                self.assertEqual(request("/admin/realms/integration")["realm"], "integration")

    def test_explicit_snapshot_class_makes_failed_prerequisites_fatal(self):
        script = '''
set -euo pipefail
export PROVIDER_DATALAB_CLUSTER=existing PROVIDER_DATALAB_SNAPSHOT_CLASS="$2"
source "$1"
check_volume_snapshot_settings() { printf 'API unavailable\\n' >&2; return 2; }
check_snapshot_observer_access() { printf 'unexpected observer check\\n' >&2; }
if snapshot_tests_available; then printf 'snapshots enabled\\n'; fi
printf 'continued after probe\\n'
'''
        for snapshot_class in ("", "test-snapshots"):
            with self.subTest(snapshot_class=snapshot_class):
                result = subprocess.run(["bash", "-c", script, "test",
                                         str(ROOT / "tests/integration/snapshots.bash"), snapshot_class],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 1 if snapshot_class else 0)
                self.assertNotIn("unexpected observer check", result.stderr)
                if snapshot_class:
                    self.assertIn("Required snapshot setup is incomplete", result.stderr)
                    self.assertNotIn("SKIPPED", result.stdout)
                    self.assertNotIn("continued", result.stdout)
                else:
                    self.assertIn("SKIPPED", result.stdout)
                    self.assertIn("continued after probe", result.stdout)

    def test_virtual_target_can_skip_network_traffic_checks_without_a_probe(self):
        script = '''
export PROVIDER_DATALAB_CLUSTER=existing PROVIDER_DATALAB_SKIP_NETWORK_POLICY=1
source "$1"
probe_network_policy() { printf 'unexpected network probe\n' >&2; return 0; }
network_policy_tests_available
'''
        result = subprocess.run(["bash", "-c", script, "test", str(ROOT / "tests/integration/network-policy.bash")],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn("SKIPPED: NetworkPolicy traffic tests", result.stdout)
        self.assertNotIn("unexpected network probe", result.stderr)

    def test_existing_cluster_does_not_adopt_other_namespaces(self):
        script = '''
export PROVIDER_DATALAB_CLUSTER=existing
source "$1"
kube() { printf 'crossplane '; }
check_test_namespaces
'''
        result = subprocess.run(["bash", "-c", script, "test", str(ROOT / "tests/integration/lib.bash")],
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("already exists outside this test suite", result.stderr)

    def test_network_policy_probe_requires_blocking_and_recovery(self):
        script = """
set -euo pipefail
source "$1"
MANIFEST_DIR=/test/manifests
NETWORK_SERVER_IMAGE=test-server
NETWORK_CLIENT_IMAGE=test-client
fault="$2"
policy=0
render_template() { printf 'fixture'; }
sleep() { SECONDS=$((SECONDS + 30)); }
kube() {
  case "$*" in
    'get namespace '*) return 0 ;;
    'get pod '*) printf '10.0.0.2' ;;
    'apply -f -')
      local manifest
      manifest="$(cat)"
      if [[ "$manifest" == *NetworkPolicy* ]]; then
        [[ "$fault" != apply-failed ]] || return 1
        policy=1
      fi ;;
    'exec '*)
      [[ "$fault" != baseline-failed ]] || return 7
      if [[ "$policy" == 1 && "$fault" != unenforced ]]; then return 28; fi
      [[ "$fault" != recovery-failed || "$policy" != 2 ]] || return 28 ;;
    'delete networkpolicy/'*) policy=2 ;;
    'delete namespace '*) printf 'probe namespace removed\\n' ;;
    *) return 0 ;;
  esac
}
probe_network_policy
"""
        for fault in ("none", "unenforced", "baseline-failed", "apply-failed", "recovery-failed"):
            with self.subTest(fault=fault):
                result = subprocess.run(["bash", "-c", script, "test",
                                         str(ROOT / "tests/integration/network-policy.bash"), fault],
                                        capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode == 0, fault == "none", result.stderr)

    def test_network_traffic_checks_follow_the_probe_on_every_target(self):
        script = """
export PROVIDER_DATALAB_CLUSTER="$2"
export PROVIDER_DATALAB_KUBECONFIG=/test/selected.kubeconfig
export PROVIDER_DATALAB_CONTEXT=test-virtual
source "$1"
require_cluster() { :; }
require_command() { :; }
apply_verification_resources() { :; }
wait_for_verification_resources() { printf 'network probes\\n'; }
python3() { printf 'resource limit checks\\n'; }
run_network_checks() { printf 'network traffic checks\\n'; }
cleanup_successful_verification() { :; }
probe_result="$3"
probe_network_policy() { return "$probe_result"; }
main
"""
        for mode in ("kind", "existing"):
            for enforced in (True, False):
                with self.subTest(mode=mode, enforced=enforced):
                    result = subprocess.run(["bash", "-c", script, "test",
                                             str(ROOT / "tests/integration/verify-network.bash"), mode,
                                             "0" if enforced else "1"], capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0 if enforced or mode == "existing" else 1, result.stderr)
                    if enforced:
                        self.assertIn("network traffic checks", result.stdout)
                        self.assertNotIn("SKIPPED", result.stdout)
                    elif mode == "existing":
                        self.assertIn("resource limit checks", result.stdout)
                        self.assertNotIn("network traffic checks", result.stdout)
                        self.assertIn("SKIPPED: NetworkPolicy traffic tests", result.stdout)

    def test_existing_cluster_requires_an_explicit_context(self):
        script = '''
export PROVIDER_DATALAB_CLUSTER=existing
export PROVIDER_DATALAB_KUBECONFIG=/test/selected.kubeconfig
unset PROVIDER_DATALAB_CONTEXT
source "$1"
require_command() { :; }
kube() { printf 'unexpected Kubernetes call\\n'; }
require_cluster
'''
        result = subprocess.run(["bash", "-c", script, "test", str(ROOT / "tests/integration/lib.bash")],
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("explicit kubeconfig and context", result.stderr)
        self.assertNotIn("unexpected Kubernetes call", result.stdout)

    def test_existing_cluster_uses_only_the_selected_target(self):
        with TemporaryDirectory(prefix="test-cluster-target-") as directory:
            kubectl = Path(directory) / "kubectl"
            kubectl.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
            kubectl.chmod(0o755)
            script = '''
export PROVIDER_DATALAB_CLUSTER=existing
export PROVIDER_DATALAB_KUBECONFIG=/test/selected.kubeconfig
export PROVIDER_DATALAB_CONTEXT=test-virtual
source "$1"
PATH="$2:/usr/bin:/bin"
kind_cluster_exists() { printf 'unexpected Kind call\\n'; return 1; }
export_kind_kubeconfig() { printf 'unexpected kubeconfig write\\n'; return 1; }
require_cluster
kube get namespaces
'''
            result = subprocess.run(["bash", "-c", script, "test",
                                     str(ROOT / "tests/integration/lib.bash"), directory],
                                    capture_output=True, text=True, check=True)
            self.assertEqual(result.stdout.splitlines(), [
                "--kubeconfig", "/test/selected.kubeconfig", "--context", "test-virtual",
                "get", "namespaces",
            ])

    def test_existing_cluster_does_not_load_images_into_kind(self):
        script = '''
export PROVIDER_DATALAB_CLUSTER=existing
source "$1"
docker() { printf '%s\\n' "$*"; }
kind() { printf 'unexpected Kind call\\n'; return 1; }
publish_test_image registry.example.org/tests/client:test /test/empty-docker-config
'''
        result = subprocess.run(["bash", "-c", script, "test", str(ROOT / "tests/integration/lib.bash")],
                                capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.strip(), "push registry.example.org/tests/client:test")

    def test_cluster_settings_reach_every_environment(self):
        configure = runpy.run_path(str(ROOT / "tests/integration/environment.py"))["configure"]
        documents = [{"data": {"network": {"internalEgress": [{"namespace": "minio"}]}}},
                     {"data": {"vcluster": {"resources": {"limits": {"cpu": "4"}}}}}]
        result = configure(documents, "test-storage", "10.20.0.0/16", "10.30.0.0/16,10.40.0.0/16")
        for item in result:
            self.assertEqual(item["data"]["network"]["serviceCIDR"], "10.20.0.0/16")
            self.assertEqual(item["data"]["network"]["podCIDRs"], ["10.30.0.0/16", "10.40.0.0/16"])
            self.assertEqual(item["data"]["volumes"]["storageClasses"], {
                "allowed": ["test-storage"], "default": "test-storage",
            })
        self.assertEqual(result[0]["data"]["network"]["internalEgress"], [{"namespace": "minio"}])
        self.assertEqual(result[1]["data"]["vcluster"]["resources"]["limits"]["cpu"], "4")
        for control_plane, allowed in ((None, ["test-snapshots"]),
                                       ("test-snapshots", ["test-snapshots"]),
                                       ("test-local", ["test-snapshots", "test-local"])):
            result = configure([{"data": {}}], "test-snapshots", "10.20.0.0/16", "10.30.0.0/16", control_plane)
            self.assertEqual(result[0]["data"]["vcluster"]["storageClassName"], control_plane or "test-snapshots")
            self.assertEqual(result[0]["data"]["volumes"]["storageClasses"], {
                "allowed": allowed, "default": "test-snapshots",
            })
        with self.assertRaises(ValueError):
            configure(documents, "test-storage", "invalid", "10.30.0.0/16")
        result = configure([{"data": {"volumes": {"maxSnapshots": 3}}}], "test-storage",
                           "10.20.0.0/16", "10.30.0.0/16", snapshot_class="test-snapshots")[0]["data"]
        for group in ("volumes", "database", "cacheStore"):
            self.assertEqual(result[group]["snapshotClassName"], "test-snapshots")
        self.assertEqual(result["volumes"]["maxSnapshots"], 3)

    def test_operator_with_managed_resources_stays_running(self):
        script = '''
source "$1"
kube() {
  if [[ "$1" == get ]]; then printf '{"items":[{"metadata":{"name":"retained"}}]}';
  else printf 'unexpected mutation: %s\\n' "$*"; fi
}
stop_unused_operator database operator databases.example.org
'''
        result = subprocess.run(["bash", "-c", script, "test", str(ROOT / "tests/integration/lib.bash")],
                                capture_output=True, text=True, check=True)
        self.assertIn("Keeping operator running", result.stdout)
        self.assertNotIn("unexpected mutation", result.stdout)

    def test_http_and_command_errors_do_not_prove_network_isolation(self):
        script = '''
source "$1"
test_exit="$2"
kube() { return "$test_exit"; }
verify_connection probe workspace block unused
'''
        for code in (0, 1, 6, 7, 22, 28):
            with self.subTest(exit_code=code):
                result = subprocess.run(
                    ["bash", "-c", script, "test",
                     str(ROOT / "tests/integration/verify-network.bash"), str(code)],
                    capture_output=True, text=True, check=True,
                )
                expected = "PASS" if code in (7, 28) else "FAIL"
                self.assertTrue(result.stdout.startswith(f"{expected} probe"), result.stdout)


if __name__ == "__main__":
    unittest.main()
