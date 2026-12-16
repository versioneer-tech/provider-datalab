# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

import json
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
BUILDER = runpy.run_path(str(ROOT / "scripts/build-composition.py"))
RUNTIME_CHECK = """
import copy
import json
import sys

import grpc
from crossplane.function import response
from crossplane.function.proto.v1 import run_function_pb2 as fnv1
from crossplane.function.proto.v1 import run_function_pb2_grpc as fnv1_grpc

data = json.load(sys.stdin)
parser_checked = False
for case in data['cases']:
    for xr in data['xrs']:
        for step in case['pipeline']:
            req = fnv1.RunFunctionRequest()
            req.observed.composite.resource.update(xr)
            req.context.update({'apiextensions.crossplane.io/environment': data['environment']})
            req.input.update(step['input'])
            if step['input']['kind'] == 'Script':
                namespace = {}
                exec(compile(step['input']['script'], step['step'], 'exec'), namespace)
                overrides = [
                    ({}, case['seconds']),
                    ({'datalab': {'responseTTL': '30s'}}, 30),
                ]
                if not parser_checked:
                    overrides.extend([
                        ({'storage': {'responseTTL': '8m'}}, case['seconds']),
                        ({'datalab': {'responseTTL': '5m'}}, 300),
                        ({'datalab': {'responseTTL': '1h'}}, 3600),
                    ])
                for override, seconds in overrides:
                    environment = copy.deepcopy(data['environment'])
                    environment.update(override)
                    req.context.update({'apiextensions.crossplane.io/environment': environment})
                    rsp = response.to(req)
                    namespace['compose'](req, rsp)
                    assert rsp.meta.ttl.seconds == seconds, (step['step'], override, rsp.meta.ttl)
                    assert rsp.meta.ttl.nanos == 0, (step['step'], rsp.meta.ttl)
                if parser_checked:
                    continue
                parser_checked = True
                for invalid in (None, True, 300, 1.5, '', '0s', '-1m', '1.5s', '1m30s', '5d', '9223372037s'):
                    environment = copy.deepcopy(data['environment'])
                    environment['datalab'] = {'responseTTL': invalid}
                    req.context.update({'apiextensions.crossplane.io/environment': environment})
                    rsp = response.to(req)
                    namespace['compose'](req, rsp)
                    assert any(result.severity == fnv1.SEVERITY_FATAL
                               and 'datalab.responseTTL' in result.message for result in rsp.results), (
                                   step['step'], invalid, rsp.results)
                    assert not rsp.desired.resources, (step['step'], invalid)
                    assert not rsp.requirements.resources, (step['step'], invalid)
            else:
                target = (data['environment_function'] if step['functionRef']['name'] == 'function-environment-configs'
                          else data['auto_ready'])
                with grpc.insecure_channel(target + ':9443') as channel:
                    stub = fnv1_grpc.FunctionRunnerServiceStub(channel)
                    rsp = stub.RunFunction(req, timeout=10)
                seconds = case['function_seconds'][step['functionRef']['name']]
                assert rsp.meta.ttl.seconds == seconds, (step['step'], rsp.meta.ttl)
                assert rsp.meta.ttl.nanos == 0, (step['step'], rsp.meta.ttl)
"""


READINESS_CHECK = """
import json
import sys

from crossplane.function import response
from crossplane.function.proto.v1 import run_function_pb2 as fnv1

data = json.load(sys.stdin)
namespace = {}
exec(compile(data['check']['input']['script'], 'check-connection-readiness', 'exec'), namespace)
for resource_ready, connections, states, expected in (
    (fnv1.READY_TRUE, [{'ready': False}], [], fnv1.READY_FALSE),
    (fnv1.READY_TRUE, [{'ready': True}], [], fnv1.READY_TRUE),
    (fnv1.READY_FALSE, [{'ready': True}], [], fnv1.READY_FALSE),
    (fnv1.READY_TRUE, [], [], fnv1.READY_TRUE),
    (fnv1.READY_TRUE, [{'type': 'vcluster', 'instance': 'vc0', 'ready': False}],
     [{'name': 'vc0', 'phase': 'Hibernated'}], fnv1.READY_TRUE),
    (fnv1.READY_TRUE, [{'type': 'vcluster', 'instance': 'vc0', 'ready': False}],
     [{'name': 'vc0', 'phase': 'Hibernating'}], fnv1.READY_FALSE),
    (fnv1.READY_FALSE, [{'type': 'vcluster', 'instance': 'vc0', 'ready': False}],
     [{'name': 'vc0', 'phase': 'Hibernated'}], fnv1.READY_FALSE),
    (fnv1.READY_TRUE, [{'type': 'postgres', 'ready': False}],
     [{'name': 'vc0', 'phase': 'Hibernated'}], fnv1.READY_FALSE),
):
    req = fnv1.RunFunctionRequest()
    req.desired.composite.ready = resource_ready
    req.desired.composite.resource.update({'status': {'connections': connections, 'vclusters': states}})
    rsp = response.to(req)
    namespace['compose'](req, rsp)
    assert rsp.desired.composite.ready == expected
    assert rsp.meta.ttl.seconds == (30 if expected == fnv1.READY_FALSE else 60)

for composite_ready, child_ready, connection_ready, configured, expected in (
    (fnv1.READY_UNSPECIFIED, fnv1.READY_UNSPECIFIED, True, '5m', 30),
    (fnv1.READY_UNSPECIFIED, fnv1.READY_FALSE, True, '5m', 30),
    (fnv1.READY_UNSPECIFIED, fnv1.READY_TRUE, False, '5m', 30),
    (fnv1.READY_UNSPECIFIED, fnv1.READY_TRUE, True, '5m', 300),
    (fnv1.READY_FALSE, fnv1.READY_TRUE, True, '5m', 30),
    (fnv1.READY_UNSPECIFIED, fnv1.READY_FALSE, True, '10s', 10),
):
    req = fnv1.RunFunctionRequest()
    req.desired.composite.ready = composite_ready
    req.desired.composite.resource.update({'status': {'connections': [{'ready': connection_ready}]}})
    req.desired.resources['child'].ready = child_ready
    req.context.update({'apiextensions.crossplane.io/environment': {'datalab': {'responseTTL': configured}}})
    rsp = response.to(req)
    namespace['compose'](req, rsp)
    assert rsp.meta.ttl.seconds == expected, (composite_ready, child_ready, connection_ready, configured, rsp.meta.ttl)
    assert rsp.desired.resources['child'].ready == child_ready

req = fnv1.RunFunctionRequest()
req.observed.composite.resource.update({'metadata': {'name': 'readiness', 'namespace': 'workspace'}})
req.context.update({'apiextensions.crossplane.io/environment': {
    'customSecrets': [{'name': 'optional', 'namespace': 'shared-secrets'}],
}})
req.input.update(data['observe']['input'])
namespace = {}
exec(compile(data['observe']['input']['script'], 'observe-connection-secrets', 'exec'), namespace)
rsp = response.to(req)
namespace['compose'](req, rsp)
optional = [resource for resource in rsp.desired.resources.values()
            if resource.resource['spec']['forProvider']['manifest']['metadata']['name'] == 'optional']
assert len(optional) == 1 and optional[0].ready == fnv1.READY_TRUE
assert not any(item['type'] == 'custom'
               for item in rsp.desired.composite.resource['status']['connections'])
"""


DATA_STATUS_CHECK = """
import json
import sys

from crossplane.function import response
from crossplane.function.proto.v1 import run_function_pb2 as fnv1
from google.protobuf.json_format import MessageToDict

step = json.load(sys.stdin)
namespace = {}
exec(compile(step['input']['script'], 'publish-data-status', 'exec'), namespace)
for enabled in (True, False):
    req = fnv1.RunFunctionRequest()
    previous = {'data': {'enabled': True, 'ready': True, 'readOnly': False,
                         'url': 'https://test-data.example.test/'}, 'exports': []}
    req.observed.composite.resource.update({'metadata': {'name': 'test-data'}, 'status': previous})
    req.desired.composite.resource.update({'status': previous})
    req.context.update({'apiextensions.crossplane.io/environment': {
        'packageR': {'enabled': enabled, 'readOnlyMount': True}}})
    rsp = response.to(req)
    namespace['compose'](req, rsp)
    status = MessageToDict(rsp.desired.composite.resource)['status']
    assert status['data'] == {'enabled': enabled, 'ready': False, 'readOnly': True}, status
    assert status['exports'] == [], status
"""


class FunctionResponseTests(unittest.TestCase):
    def check_runtime(self, script, data):
        result = subprocess.run(
            ["docker", "exec", "-i", RUNTIME, "/venv/fn/bin/python", "-c", script],
            input=json.dumps(data), text=True, capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_connection_readiness_preserves_optional_sources_and_resource_checks(self):
        pipeline = yaml.safe_load((ROOT / "composition.yaml").read_text())["spec"]["pipeline"]
        self.check_runtime(
            READINESS_CHECK, {
                "check": next(step for step in pipeline if step["step"] == "check-connection-readiness"),
                "observe": next(step for step in pipeline if step["step"] == "observe-connection-secrets"),
            },
        )

    def test_browser_status_removes_url_when_routing_or_browser_is_disabled(self):
        pipeline = yaml.safe_load((ROOT / "composition.yaml").read_text())["spec"]["pipeline"]
        self.check_runtime(DATA_STATUS_CHECK, next(step for step in pipeline if step["step"] == "publish-data-status"))

    def test_responses_use_environment_override_and_separate_function_settings(self):
        example = yaml.safe_load((ROOT / "examples/base/002-lab.yaml").read_text())
        environments = list(
            yaml.safe_load_all((ROOT / "tests/environmentconfig.yaml").read_text())
        )
        composition = yaml.safe_load((ROOT / "composition.yaml").read_text())
        cases = [{
            "seconds": 60,
            "function_seconds": {
                "function-environment-configs": 600,
                "crossplane-contrib-function-auto-ready": 600,
            },
            "pipeline": composition["spec"]["pipeline"],
        }]
        with tempfile.TemporaryDirectory(prefix="datalab-ttl-") as directory:
            root = Path(directory)
            shutil.copytree(ROOT / "composition", root / "composition")
            shutil.copytree(ROOT / "scripts", root / "scripts")
            (root / "templates").symlink_to(
                ROOT / "templates", target_is_directory=True
            )
            (root / "composition/settings.yaml").write_text(
                yaml.safe_dump({
                    "responseTTL": "5m",
                    "environmentConfigsTTL": "11m",
                    "autoReadyTTL": "12m",
                })
            )

            composition = yaml.safe_load(BUILDER["build"](root))
            pipeline = composition["spec"]["pipeline"]
            cases.append(
                {
                    "seconds": 300,
                    "function_seconds": {
                        "function-environment-configs": 660,
                        "crossplane-contrib-function-auto-ready": 720,
                    },
                    "pipeline": pipeline,
                }
            )

            settings = (root / "composition/settings.yaml").read_text()
            composition = yaml.safe_load(BUILDER["build"](root, response_ttl="1m"))
            cases.append({
                "seconds": 60,
                "function_seconds": cases[-1]["function_seconds"],
                "pipeline": composition["spec"]["pipeline"],
            })
            self.assertEqual((root / "composition/settings.yaml").read_text(), settings)

            for key in ("responseTTL", "environmentConfigsTTL", "autoReadyTTL"):
                invalid = yaml.safe_load(settings)
                invalid[key] = "0s"
                (root / "composition/settings.yaml").write_text(yaml.safe_dump(invalid))
                with self.subTest(key=key), self.assertRaises(ValueError):
                    BUILDER["build"](root)
            (root / "composition/settings.yaml").write_text(settings)

            pipeline = yaml.safe_load((root / "composition/pipeline.yaml").read_text())
            pipeline["spec"]["pipeline"].append(
                {"step": "unsupported", "functionRef": {"name": "unsupported-function"}}
            )
            (root / "composition/pipeline.yaml").write_text(yaml.safe_dump(pipeline))
            with self.assertRaisesRegex(ValueError, "No response TTL configuration"):
                BUILDER["build"](root)

        self.check_runtime(
            RUNTIME_CHECK, {
                "cases": cases,
                "xrs": [example],
                "environment": environments[0]["data"],
                "auto_ready": RUNTIME.removesuffix("-python") + "-auto-ready",
                "environment_function": RUNTIME.removesuffix("-python") + "-function-environment-configs",
            },
        )


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(
            "Usage: python3 tests/response-ttl.py <Python function container>"
        )
    RUNTIME = sys.argv.pop()
    unittest.main()
