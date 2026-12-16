# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

from composition.helpers import _boolish, _resource_ready, _to_dict


def compose(req, rsp):
    xr = _to_dict(req.observed.composite.resource)
    name = xr["metadata"]["name"]
    environment = _to_dict(req.context).get("apiextensions.crossplane.io/environment") or {}
    config = environment.get("packageR") or {}
    enabled = config.get("enabled")
    enabled = enabled is None or _boolish(enabled)
    route = environment.get("httpRoute") or {}
    ingress = environment.get("ingress") or {}
    exposed = _boolish(route.get("enabled")) or _boolish(ingress.get("enabled"))
    status = _to_dict(rsp.desired.composite.resource).get("status") or xr.get("status") or {}
    data = {"enabled": enabled, "ready": False, "readOnly": _boolish(config.get("readOnlyMount"))}
    if enabled:
        keys = [f"data-{suffix}-{name}" for suffix in ("deployment", "service", "networkpolicy")]
        keys.extend((f"runtime-storage-secret-{name}", f"observe-runtime-storage-secret-{name}"))
        dns = f"data-dns-networkpolicy-{name}"
        if dns in rsp.desired.resources:
            keys.append(dns)
        identity_ready = True
        if exposed:
            data["url"] = f"https://{name}.{ingress['domain']}/"
            keys.extend((
                f"data-route-{name}" if _boolish(route.get("enabled")) else f"data-ingress-{name}",
                f"oauth2-client-secret-{name}", f"keycloak-client-{name}",
                f"keycloak-group-{name}", f"keycloak-mapper-{name}",
            ))
            keys.extend(key for key in rsp.desired.resources if key.startswith("keycloak-memberships-"))
            identity_ready = any(item.get("name") == name and item.get("ready") is True
                                 for item in status.get("oauth2", []))
        data["ready"] = identity_ready and all(_resource_ready(req, rsp, key) for key in keys)
    status["data"] = data
    # Replace the nested object so disabled exposure clears its previous URL.
    if "status" in rsp.desired.composite.resource:
        del rsp.desired.composite.resource["status"]
    rsp.desired.composite.resource.update({"status": status})
