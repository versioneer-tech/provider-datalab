# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

from crossplane.function.proto.v1 import run_function_pb2 as fnv1

from composition.helpers import _to_dict


def compose(req, rsp):
    status = _to_dict(req.desired.composite.resource).get("status") or {}
    rsp.desired.composite.ready = req.desired.composite.ready
    hibernated = {state["name"] for state in status.get("vclusters", []) if state["phase"] == "Hibernated"}
    if any(connection.get("ready") is not True
           and not (connection.get("type") == "vcluster" and connection.get("instance") in hibernated)
           for connection in status.get("connections", [])):
        rsp.desired.composite.ready = fnv1.READY_FALSE

    # Retry readiness if the watch circuit drops the last startup event.
    if rsp.desired.composite.ready == fnv1.READY_FALSE or any(
        resource.ready != fnv1.READY_TRUE for resource in rsp.desired.resources.values()
    ):
        if rsp.meta.ttl.seconds > 30:
            rsp.meta.ttl.FromSeconds(30)
