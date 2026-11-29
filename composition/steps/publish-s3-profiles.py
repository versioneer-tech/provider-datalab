# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

from composition.helpers import (
    _boolish,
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
    published = {"ready": False, "profiles": []}

    def ready(key):
        source = req.observed.resources.get(key)
        body = _to_dict(source.resource) if source else {}
        conditions = (body.get("status") or {}).get("conditions") or []
        return (not body.get("metadata", {}).get("deletionTimestamp")
                and any(item.get("type") == "Ready" and item.get("status") == "True" for item in conditions)
                and not any(item.get("type") == "Synced" and item.get("status") == "False" for item in conditions))

    if enabled:
        published["endpoint"] = f"https://{name}.{(environment.get('ingress') or {}).get('domain', 'default')}"
        observed_profiles = req.observed.resources.get(f"data-s3-profiles-{name}")
        profile_data = _extract_manifest(observed_profiles).get("data") or {}
        published["ready"] = profile_data == _s3_profile_data(name, exports) and all(
            ready(key) for key in (f"data-s3-deployment-{name}", f"data-route-{name}", f"data-s3-profiles-{name}")
        )
        for profile in exports:
            role = _identity_name(name, "s3", profile, limit=55)
            scope = _identity_name(role, "scope")
            entry = {
                "name": profile, "role": f"s3_{profile}", "scope": f"{name}:s3_{profile}",
                "accessKeyId": f"{name}.s3.{profile}",
                "ready": published["ready"] and all(ready(key) for key in (
                    f"keycloak-s3-role-{role}", f"keycloak-optional-scope-{scope}",
                    f"keycloak-optional-role-{scope}",
                    f"keycloak-selected-role-{scope}",
                    f"keycloak-optionalScopes-{name}",
                )),
            }
            entry["bucket"] = profile
            published["profiles"].append(entry)
    status["s3"] = published
    rsp.desired.composite.resource.update({"status": status})
