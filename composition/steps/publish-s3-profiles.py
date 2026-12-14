# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

from composition.helpers import (
    _boolish,
    _b64get_any,
    _extract_data,
    _extract_manifest,
    _identity_name,
    _s3_exports,
    _s3_profile_data,
    _to_dict,
)


def compose(req, rsp):
    xr = _to_dict(req.observed.composite.resource)
    name = xr["metadata"]["name"]
    spec = xr.get("spec") or {}
    environment = _to_dict(req.context).get("apiextensions.crossplane.io/environment") or {}
    route = environment.get("httpRoute") or {}
    exports = _s3_exports(spec)
    enabled = (bool(exports) and _boolish((environment.get("packageR") or {}).get("enabled", True))
               and _boolish(route.get("enabled")) and _boolish(route.get("enableS3")))
    status = _to_dict(rsp.desired.composite.resource).get("status") or xr.get("status") or {}
    s3_ready = False
    data_enabled = _boolish((environment.get("packageR") or {}).get("enabled", True))
    exposed = data_enabled and (_boolish(route.get("enabled")) or _boolish((environment.get("ingress") or {}).get("enabled")))
    runtime = _extract_data(req, rsp, f"observe-runtime-storage-secret-{name}")
    region = _b64get_any(runtime, ["AWS_REGION"]) or (environment.get("storage") or {}).get("region", "")

    def ready(key):
        source = req.observed.resources.get(key)
        body = _to_dict(source.resource) if source else {}
        conditions = (body.get("status") or {}).get("conditions") or []
        desired = rsp.desired.resources.get(key)
        planned = _to_dict(desired.resource) if desired else {}
        if not planned or (body.get("spec") or {}).get("forProvider", {}).get("manifest") != (planned.get("spec") or {}).get("forProvider", {}).get("manifest"):
            return False
        return (not body.get("metadata", {}).get("deletionTimestamp")
                and any(item.get("type") == "Ready" and item.get("status") == "True" for item in conditions)
                and not any(item.get("type") == "Synced" and item.get("status") == "False" for item in conditions))

    if enabled:
        endpoint = f"https://{name}.{(environment.get('ingress') or {}).get('domain', 'default')}"
        observed_profiles = req.observed.resources.get(f"data-s3-profiles-{name}")
        profile_data = _extract_manifest(observed_profiles).get("data") or {}
        s3_ready = profile_data == _s3_profile_data(name, exports) and all(
            ready(key) for key in (f"data-s3-deployment-{name}", f"data-route-{name}", f"data-s3-profiles-{name}")
        )
    status.pop("s3", None)
    entries = []
    for profile, source in exports.items():
        identity_ready = source["public"] or all(ready(key) for key in (
            f"keycloak-s3-role-{_identity_name(name, 's3', profile, limit=55)}",
            f"keycloak-optionalScopes-{name}",
            f"keycloak-optional-scope-{_identity_name(_identity_name(name, 's3', profile, limit=55), 'scope')}",
            f"keycloak-optional-role-{_identity_name(_identity_name(name, 's3', profile, limit=55), 'scope')}",
            f"keycloak-selected-role-{_identity_name(_identity_name(name, 's3', profile, limit=55), 'scope')}",
        ))
        http_ready = exposed and identity_ready and all(ready(key) for key in (
            f"data-deployment-{name}", f"data-export-config-{name}",
            f"data-route-{name}" if _boolish(route.get("enabled")) else f"data-ingress-{name}",
        ))
        entry = {"name": profile, "public": source["public"], "ready": http_ready}
        if exposed:
            endpoint = f"https://{name}.{(environment.get('ingress') or {}).get('domain')}"
            entry["http"] = {
                "ready": http_ready, "shareUrl": f"{endpoint}/share/{profile}/",
                "catalogUrl": f"{endpoint}/api/public/catalog/{profile}",
            }
        if enabled:
            entry["s3"] = {"ready": s3_ready and identity_ready, "endpointUrl": endpoint, "bucket": profile}
            if region:
                entry["s3"]["region"] = region
            if not source["public"]:
                entry["s3"]["signingId"] = f"{name}.s3.{profile}"
            entry["ready"] = entry["ready"] and entry["s3"]["ready"]
        entries.append(entry)
    status["exports"] = entries
    # Struct.update merges nested fields, including removed status entries.
    if "status" in rsp.desired.composite.resource:
        del rsp.desired.composite.resource["status"]
    rsp.desired.composite.resource.update({"status": status})
