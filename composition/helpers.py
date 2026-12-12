# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

import base64
import hashlib
import json
import re
import secrets

from crossplane.function import request, response
from google.protobuf import json_format


def _to_dict(value):
    if value is None:
        return {}
    if isinstance(value, dict):
        return value
    return json_format.MessageToDict(value, preserving_proto_field_name=True)


def _volume_storage_classes(environment):
    volumes = environment.get("volumes") or {}
    config = volumes.get("storageClasses") if isinstance(volumes, dict) else None
    allowed = config.get("allowed") if isinstance(config, dict) else None
    if (not isinstance(allowed, list) or not allowed
            or any(not isinstance(item, str) or not item.strip() for item in allowed)
            or len(set(allowed)) != len(allowed)):
        raise ValueError("data.volumes.storageClasses.allowed must be a non-empty list of unique StorageClass names.")
    default = config.get("default") or allowed[0]
    if default not in allowed:
        raise ValueError("data.volumes.storageClasses.default must be in data.volumes.storageClasses.allowed.")
    return allowed, default


def _vcluster_cleanup_generation(req, instance, hibernated):
    xr = _to_dict(req.observed.composite.resource)
    generation = int(xr["metadata"].get("generation", 1))
    if not hibernated:
        return generation
    # Composed Objects can be applied before XR status is saved.
    # Use the latest request so stale status cannot reuse a completed cleanup.
    requests = [(0, False)]
    for state in (xr.get("status") or {}).get("vclusters") or []:
        if state.get("name") == instance:
            sleeping = state.get("phase") in ("Hibernating", "Hibernated", "Failed")
            saved = int(state.get("cleanupGeneration" if sleeping else "observedGeneration", 0))
            if saved:
                requests.append((saved, sleeping))
    key = _resource_name("vcluster", xr["metadata"]["name"], instance, "statefulset")
    control = req.observed.resources.get(key)
    if control:
        manifest = (_to_dict(control.resource).get("spec") or {}).get("forProvider", {}).get("manifest") or {}
        marker = json.loads((manifest.get("metadata") or {}).get("annotations", {}).get(
            "datalabs.versioneer.at/lifecycle-request", "{}"))
        if marker.get("generation"):
            requests.append((int(marker["generation"]), marker.get("hibernated") is True))
    saved, sleeping = max(requests, key=lambda item: item[0])
    return saved if sleeping else generation


def set_response_ttl(req, rsp, default_seconds):
    rsp.meta.ttl.FromSeconds(default_seconds)
    environment = (
        _to_dict(req.context).get("apiextensions.crossplane.io/environment") or {}
    )
    datalab = environment.get("datalab") or {}
    if not isinstance(datalab, dict):
        response.fatal(rsp, "datalab must be a mapping with optional responseTTL.")
        return False
    if "responseTTL" not in datalab:
        return True
    match = re.fullmatch(r"([1-9][0-9]*)(s|m|h)", str(datalab["responseTTL"]))
    if match:
        seconds = int(match[1]) * {"s": 1, "m": 60, "h": 3600}[match[2]]
        if seconds <= (2**63 - 1) // 1_000_000_000:
            rsp.meta.ttl.FromSeconds(seconds)
            return True
    response.fatal(
        rsp,
        "datalab.responseTTL must be a positive whole duration, such as 30s, 5m, "
        "or 1h, within the signed 64-bit nanosecond limit.",
    )
    return False


def _boolish(value):
    if isinstance(value, bool):
        return value
    return str(value).lower() in ("true", "1", "yes", "on")


def _safe_str(value):
    return str(value).strip() if value is not None else ""


def _duration_milliseconds(value, setting):
    text = _safe_str(value)
    if not re.fullmatch(r"(?:[0-9]{1,5}(?:ms|h|m|s)){1,4}", text):
        raise ValueError(f"{setting} must be a duration, such as 3600s, 1h30m, or 0s.")
    units = {"h": 3600000, "m": 60000, "s": 1000, "ms": 1}
    return sum(int(number) * units[unit] for number, unit in re.findall(r"([0-9]+)(ms|h|m|s)", text))


def _http_route_timeouts(environment):
    configured = (environment.get("httpRoute") or {}).get("timeouts")
    if configured is None:
        configured = {}
    if not isinstance(configured, dict):
        raise ValueError("httpRoute.timeouts must contain request and backendRequest durations.")
    request_timeout = _safe_str(configured.get("request", "3600s"))
    timeouts = {"request": request_timeout,
                "backendRequest": _safe_str(configured.get("backendRequest", request_timeout))}
    request, backend = (
        _duration_milliseconds(timeouts[key], f"httpRoute.timeouts.{key}")
        for key in ("request", "backendRequest")
    )
    if request and backend > request:
        raise ValueError("httpRoute.timeouts.backendRequest must not exceed request; use request: 0s for no request timeout.")
    return timeouts


def _extract_manifest(observed_resource):
    if not observed_resource or not getattr(observed_resource, "resource", None):
        return {}
    resource = _to_dict(observed_resource.resource)
    at_provider = (resource.get("status") or {}).get("atProvider") or {}
    return at_provider.get("manifest") or (at_provider.get("raw") or {}).get("manifest") or {}


def require_secret(req, rsp, key, name, namespace):
    response.require_resources(
        rsp, name=key, api_version="v1", kind="Secret",
        namespace=namespace, match_name=name,
    )
    secret = request.get_required_resource(req, key) or {}
    return {} if (secret.get("metadata") or {}).get("deletionTimestamp") else secret


def _secret_manifest(req, rsp, key):
    # The Object supplies the target reference and watches, not credential data.
    desired = rsp.desired.resources.get(key)
    body = _to_dict(desired.resource) if desired else {}
    metadata = (body.get("spec", {}).get("forProvider", {}).get("manifest", {}).get("metadata") or {})
    name, namespace = metadata.get("name"), metadata.get("namespace")
    if not name or not namespace:
        return {}
    return require_secret(req, rsp, "source-" + key, name, namespace)


def _extract_data(req, rsp, key):
    manifest = _secret_manifest(req, rsp, key)
    return manifest.get("data") or manifest.get("stringData") or {}


def _b64get_any(data, keys):
    if not data:
        return None
    for key in keys:
        value = data.get(key)
        if value is None:
            continue
        try:
            return base64.b64decode(value, validate=True).decode("utf-8")
        except Exception:
            return str(value)
    return None


def _stores(spec, kind):
    return {name: {**config, "names": config.get("names") or ["default"]}
            for name, config in (spec.get("stores") or {}).items()
            if isinstance(config, dict) and config.get("type") == kind}


def _postgres_connection_data(data, cluster, namespace):
    from urllib.parse import quote

    username = _b64get_any(data, ["username"])
    password = _b64get_any(data, ["password"])
    if not username or not password:
        return {}
    host = f"{cluster}-rw.{namespace}.svc"
    port = _b64get_any(data, ["port"]) or "5432"
    database = _b64get_any(data, ["dbname"]) or "postgres"
    uri = f"postgresql://{quote(username, safe='')}:{quote(password, safe='')}@{host}:{port}/{quote(database, safe='')}"
    return {key: base64.b64encode(value.encode()).decode() for key, value in {
        "host": host, "port": port, "user": username, "password": password,
        "dbname": database, "uri": uri,
    }.items()}


def _name_hash(seed, *, suffix=":provider-datalab", length=32):
    # Recognize public name hashes so existing credentials can be replaced.
    digest = hashlib.sha256((seed + suffix).encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")[:length]


def _service_token(req, rsp, key, name, namespace, field="password", old=None):
    stored = require_secret(req, rsp, key, name, namespace)
    if not stored:
        # Keep the declared credential while its native Secret is being created.
        for observed in req.observed.resources.values():
            resource = _to_dict(observed.resource)
            if (resource.get("metadata") or {}).get("deletionTimestamp"):
                continue
            manifest = (resource.get("spec") or {}).get("forProvider", {}).get("manifest") or {}
            metadata = manifest.get("metadata") or {}
            if (manifest.get("apiVersion") == "v1" and manifest.get("kind") == "Secret"
                    and metadata.get("name") == name and metadata.get("namespace") == namespace
                    and (manifest.get("data") or {}).get(field)):
                stored = manifest
                break
    value = _b64get_any(stored.get("data") or {}, [field])
    if value and value != old:
        return value
    return secrets.token_urlsafe(32)


def _store_resource_name(kind, name):
    # Leave room for Pod, Secret, and operator suffixes.
    return _resource_name(kind, name, limit=40)


def _resource_name(*parts, limit=63):
    name = "-".join(parts)
    if len(name) <= limit and (
        len(parts) == 1 or all("-" not in part for part in parts)
    ):
        return name
    # Keep component boundaries distinct when instance and profile names have hyphens.
    digest = hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:10]
    return name[: limit - 11].rstrip("-") + "-" + digest


def _identity_name(*parts, limit=63):
    # Connection labels and object references share these names.
    name = ".".join(parts)
    if len(name) <= limit:
        return name
    digest = hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:10]
    return name[: limit - 11].rstrip(".-") + "." + digest


def _vcluster_profile(name, instance, group):
    return _identity_name(name, "vclusters", instance, group, limit=55)


def _s3_exports(spec):
    exports = (spec.get("s3") or {}).get("exports") or {}
    if not isinstance(exports, dict) or len(exports) > 20:
        raise ValueError("s3.exports must contain at most 20 named exports.")
    result = {}
    for name, export in sorted(exports.items()):
        if (not isinstance(name, str)
                or not re.fullmatch(r"[a-z][a-z0-9-]{1,38}[a-z0-9]", name)):
            raise ValueError("S3 export names must use 3-40 lowercase letters, digits, or hyphens.")
        source = export.get("source") if isinstance(export, dict) else None
        if not isinstance(source, dict):
            raise ValueError(f"s3.exports.{name}.source must define a bucket and prefix.")
        bucket, prefix = source.get("bucket"), source.get("prefix", "")
        if (not isinstance(bucket, str) or not 3 <= len(bucket) <= 63
                or not re.fullmatch(r"[a-z0-9][a-z0-9.-]*[a-z0-9]", bucket)
                or ".." in bucket or re.fullmatch(r"[0-9]+(?:\.[0-9]+){3}", bucket)):
            raise ValueError(f"s3.exports.{name}.source.bucket must be an S3 bucket name.")
        if (not isinstance(prefix, str) or len(prefix.encode()) > 1024
                or any(ord(char) < 32 or ord(char) == 127 for char in prefix)
                or "\\" in prefix or prefix.startswith("/")
                or (prefix and not prefix.endswith("/")) or "//" in prefix
                or any(part in (".", "..") for part in prefix.split("/"))):
            raise ValueError(f"s3.exports.{name}.source.prefix must be empty or a canonical relative path ending in /.")
        result[name] = {"bucket": bucket, "prefix": prefix}
    return result


def _s3_profile_data(name, exports):
    profiles, permissions = {}, {}
    for profile, source in exports.items():
        access_key = f"{name}.s3.{profile}"
        upstream = f"{profile}=upstream:{source['bucket']}/{source['prefix']}"
        profiles[access_key] = {
            "type": "combine", "_root": "",
            "upstreams": '"' + upstream.replace('"', '""') + '"',
            "_secret_access_key": access_key,
        }
        permissions[access_key] = f"role:{name}:s3_{profile}"
    lines = ["map $s3_access_key $s3_allowed_groups {", '  default "";']
    lines.extend(f'  "{key}" "{value}";' for key, value in sorted(permissions.items()))
    lines.append("}")
    return {
        "authorization.conf": "\n".join(lines) + "\n",
        **{key + ".json": json.dumps(value, sort_keys=True) for key, value in profiles.items()},
    }


def _vcluster_role(instance, group):
    return f"vclusters_{instance}_{group}"


def _vcluster_groups(config):
    groups = {group["name"]: group for group in config.get("groups") or []}
    groups["cluster-admin"] = {
        "name": "cluster-admin", "namespace": "*", "role": "cluster-admin"
    }
    return [groups[name] for name in sorted(groups)]
