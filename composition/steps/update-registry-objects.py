# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

import hashlib
import json

from composition.helpers import (
    _b64get_any,
    _boolish,
    _extract_data,
    _http_route_timeouts,
    _safe_str,
    _name_hash,
    _service_token,
    _to_dict,
)
from composition.render import _render_template


def compose(req, rsp):
    xr = _to_dict(req.observed.composite.resource)
    meta = xr["metadata"]
    name, namespace = meta["name"], meta.get("namespace") or "default"
    env = _to_dict(req.context).get("apiextensions.crossplane.io/environment") or {}
    registry_image = _safe_str((env.get("images") or {}).get("registry")) or "registry:3.1.2@sha256:82f6ff4a7f982960c8aa51617fea3aabc485df6e55cce80d22deb1de36f1bc3c"
    if not _boolish((env.get("registry") or {}).get("enabled", False)):
        return
    runtime_namespace = name

    def emit(suffix, manifest, readiness=None):
        key = f"registry-{suffix}-{name}"
        rsp.desired.resources[key].resource.update(_render_template(
            req, "common/object", key=key, xr_namespace=namespace, manifest=manifest,
            readiness=readiness or {"policy": "SuccessfulCreate"},
        ))

    auth = {"user": name}
    for field, seed, length in (("password", f"{name}:registry", 28),
                                ("http-secret", f"{name}:registry:http", 32)):
        auth[field] = _service_token(
            req, rsp, f"registry-auth-{name}", "registry-auth", runtime_namespace, field,
            old=_name_hash(seed, length=length),
        )
    emit("auth-secret", {
        "apiVersion": "v1", "kind": "Secret",
        "metadata": {"name": "registry-auth", "namespace": runtime_namespace},
        "type": "Opaque", "stringData": auth,
    })
    storage_data = _extract_data(req, rsp, f"observe-runtime-storage-secret-{name}")
    if not _b64get_any(storage_data, ["aws-credentials"]):
        return
    storage = env.get("storage") or {}
    endpoint = _b64get_any(storage_data, ["AWS_ENDPOINT_URL"]) or storage.get("endpoint", "")
    config = {
        "version": 0.1,
        "log": {"level": "info"},
        "storage": {
            "s3": {"bucket": name, "region": _b64get_any(storage_data, ["AWS_REGION"]) or storage.get("region") or "eu-central-1",
                   "forcepathstyle": _boolish(
                       _b64get_any(storage_data, ["AWS_S3_FORCE_PATH_STYLE"]) or storage.get("forcePathStyle", True)),
                   "secure": not endpoint.startswith("http://")},
            # Keep downloads on the authenticated registry route.
            "redirect": {"disable": True},
        },
        "http": {"addr": "0.0.0.0:5000", "relativeurls": True,
                 "debug": {"addr": "0.0.0.0:5001"}},
        "auth": {"htpasswd": {"realm": "Datalab registry", "path": "/auth/htpasswd"}},
        "health": {"storagedriver": {"enabled": True, "interval": "10s", "threshold": 3}},
    }
    config_text = json.dumps(config, indent=2, sort_keys=True)
    checksum = hashlib.sha256(json.dumps([storage_data, auth, config_text], sort_keys=True).encode()).hexdigest()
    labels = {"app.kubernetes.io/name": "registry", "app.kubernetes.io/instance": name}
    emit("config", _render_template(req, "registry/config", runtime_namespace=runtime_namespace, config=config_text))
    emit("deployment", _render_template(
        req, "registry/deployment", runtime_namespace=runtime_namespace, labels=labels,
        registry_image=registry_image,
        checksum=checksum, storage_secret_name=f"{name}-storage",
    ), {"policy": "DeriveFromCelQuery", "celQuery":
        "has(object.status) && has(object.status.observedGeneration) && object.status.observedGeneration >= object.metadata.generation && has(object.status.availableReplicas) && object.status.availableReplicas >= 1"})
    emit("service", _render_template(req, "registry/service", runtime_namespace=runtime_namespace, labels=labels))
    emit("networkpolicy", {
        "apiVersion": "networking.k8s.io/v1", "kind": "NetworkPolicy",
        "metadata": {"name": "registry", "namespace": runtime_namespace},
        "spec": {"podSelector": {"matchLabels": labels}, "policyTypes": ["Ingress"],
                 "ingress": [{"ports": [{"protocol": "TCP", "port": 5000}]}]},
    })
    ingress, gateway = env.get("ingress") or {}, env.get("httpRoute") or {}
    hostname = f"{name}.{ingress.get('domain', 'default')}"
    backend = {"name": "registry", "port": 5000}
    if _boolish(gateway.get("enabled")):
        parent = {"name": gateway["parentName"], "namespace": gateway["parentNamespace"],
                  "sectionName": gateway["sectionName"]}
        emit("route", {
            "apiVersion": "gateway.networking.k8s.io/v1", "kind": "HTTPRoute",
            "metadata": {"name": "registry", "namespace": runtime_namespace},
            "spec": {"parentRefs": [parent], "hostnames": [hostname], "rules": [
                {"matches": [{"path": {"type": "PathPrefix", "value": "/v2"}}],
                 "backendRefs": [backend], "timeouts": _http_route_timeouts(env)},
            ]},
        }, {"policy": "DeriveFromCelQuery", "celQuery":
            f"has(object.status) && has(object.status.parents) && object.status.parents.exists(p, p.parentRef.name == {json.dumps(parent['name'])} && has(p.parentRef.namespace) && p.parentRef.namespace == {json.dumps(parent['namespace'])} && has(p.parentRef.sectionName) && p.parentRef.sectionName == {json.dumps(parent['sectionName'])} && has(p.conditions) && p.conditions.exists(c, c.type == 'Accepted' && c.status == 'True' && c.observedGeneration == object.metadata.generation) && p.conditions.exists(c, c.type == 'ResolvedRefs' && c.status == 'True' && c.observedGeneration == object.metadata.generation))"})
    elif _boolish(ingress.get("enabled")):
        emit("ingress", {
            "apiVersion": "networking.k8s.io/v1", "kind": "Ingress",
            "metadata": {"name": "registry", "namespace": runtime_namespace,
                         "annotations": ingress.get("annotations") or {}},
            "spec": {"ingressClassName": ingress.get("class", ""), "rules": [{"host": hostname,
                "http": {"paths": [{"path": "/v2", "pathType": "Prefix", "backend": {
                    "service": {"name": "registry", "port": {"number": 5000}}}}]}}],
                "tls": [{"hosts": [hostname], "secretName": ingress.get("secret", "wildcard-tls")}]},
        })
