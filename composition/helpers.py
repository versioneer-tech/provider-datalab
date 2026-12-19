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


def _resource_ready(req, rsp, key):
    observed = req.observed.resources.get(key)
    body = _to_dict(observed.resource) if observed else {}
    conditions = (body.get("status") or {}).get("conditions") or []
    desired = rsp.desired.resources.get(key)
    planned = _to_dict(desired.resource) if desired else {}
    if not planned or (body.get("spec") or {}).get("forProvider", {}).get("manifest") != (planned.get("spec") or {}).get("forProvider", {}).get("manifest"):
        return False
    return (not body.get("metadata", {}).get("deletionTimestamp")
            and any(item.get("type") == "Ready" and item.get("status") == "True" for item in conditions)
            and not any(item.get("type") == "Synced" and item.get("status") == "False" for item in conditions))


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


def _postgres_url_key(database):
    return re.sub(r"[^A-Za-z0-9]", "_", database).lower() + "_url"


def _validate_datalab_names(metadata, spec, environment):
    name = metadata["name"]
    if len(name) > 63 or not re.fullmatch(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?", name):
        raise ValueError("Datalab names must be lowercase DNS labels of 1-63 characters.")
    if name == (metadata.get("namespace") or "default") or name == "default" or name.startswith("kube-"):
        raise ValueError("The Datalab service namespace must differ from its claim namespace and Kubernetes system namespaces.")
    for store, config in _stores(spec, "postgres").items():
        keys = [_postgres_url_key(database) for database in config["names"]]
        if len(set(keys)) != len(keys):
            raise ValueError(f"PostgreSQL stores.{store}.names must produce distinct connection URL keys; case and punctuation can map to the same key.")

    ingress = environment.get("ingress") or {}
    route = environment.get("httpRoute") or {}
    domain = _safe_str(ingress.get("domain"))
    exposed = _boolish(ingress.get("enabled")) or _boolish(route.get("enabled"))
    services = (_boolish((environment.get("packageR") or {}).get("enabled", True))
                or _boolish((environment.get("registry") or {}).get("enabled", False)))
    hosts = [name] if spec.get("vclusters") or (exposed and services) else []
    postgres_route = (environment.get("database") or {}).get("tlsRoute") or {}
    if all(postgres_route.get(key) for key in ("parentName", "parentNamespace", "sectionName")):
        hosts.extend(f"{store}-{name}" for store in _stores(spec, "postgres"))
    for host in hosts:
        hostname = f"{host}.{domain}" if domain else host
        if len(hostname) > 253 or any(
            len(label) > 63 or not re.fullmatch(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?", label)
            for label in hostname.split(".")
        ):
            raise ValueError("Generated service hostnames must use DNS labels of at most 63 characters and at most 253 characters in total; shorten the Datalab name, store name, or ingress.domain.")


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
    # Unsigned S3 bucket paths share the host with application routes.
    reserved = {"api", "oauth2", "static", "health", "metrics", "ping", "ready",
                "login", "share", "shares", "files", "settings"}
    for name, export in sorted(exports.items()):
        if (not isinstance(name, str)
                or not re.fullmatch(r"[a-z][a-z0-9-]{1,38}[a-z0-9]", name)):
            raise ValueError("S3 export names must use 3-40 lowercase letters, digits, or hyphens.")
        if name in reserved:
            raise ValueError(f"S3 export name {name} is reserved for an application route.")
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
        public = export.get("public", False)
        if not isinstance(public, bool):
            raise ValueError(f"s3.exports.{name}.public must be a boolean.")
        catalog_name = export.get("catalogName", "")
        if not isinstance(catalog_name, str):
            raise ValueError(f"s3.exports.{name}.catalogName must be a string.")
        result[name] = {"bucket": bucket, "prefix": prefix, "public": public, "catalogName": catalog_name}
    return result


def _s3_profile_data(name, exports):
    profiles, permissions = {}, {}
    for profile, source in exports.items():
        if source.get("public", False):
            continue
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
    lines.extend(["map $request_uri $s3_public_export {", '  default "";'])
    lines.extend(f'  ~^/{profile}(/|\\?|$) "{profile}";'
                 for profile, source in sorted(exports.items()) if source.get("public", False))
    lines.extend(["}", "map $s3_public_export $s3_upstream_port {", '  "" 8081;', "  default 8082;", "}"])
    return {
        "authorization.conf": "\n".join(lines) + "\n",
        **{key + ".json": json.dumps(value, sort_keys=True) for key, value in profiles.items()},
        **({"public.conf": _public_s3_config(exports)} if any(source.get("public", False) for source in exports.values()) else {}),
    }


def _public_s3_config(exports):
    upstreams = [f"{name}=upstream:{source['bucket']}/{source['prefix']}"
                 for name, source in sorted(exports.items()) if source.get("public", False)]
    return "[public]\ntype = combine\nupstreams = " + " ".join(
        '"' + upstream.replace('"', '""') + '"' for upstream in upstreams
    ) + "\n"


def _export_auth(name, export, environment):
    return {
        "issuerUrl": _safe_str((environment.get("iam") or {}).get("issuerURL")),
        "audience": name,
        "requiredRoles": [f"s3_{export}"],
    }


def _export_identity(environment):
    iam = environment.get("iam") or {}
    client = iam.get("exportLoginClientId")
    if client is None:
        return {}
    if (not isinstance(client, str) or not client.strip()
            or any(ord(char) < 33 or ord(char) > 126 for char in client)
            or not isinstance(iam.get("s3ExportsScopeRef"), dict)
            or not _safe_str(iam["s3ExportsScopeRef"].get("name"))):
        raise ValueError("iam.exportLoginClientId requires a client ID and iam.s3ExportsScopeRef.")
    return {"platform-identity": {
        "discoveryUrl": _safe_str(iam.get("issuerURL")).rstrip("/") + "/.well-known/openid-configuration",
        "tokenRequest": {"client_id": client, "scope": "openid s3_exports"},
    }}


def _export_stac_metadata(name, export, source, environment, region):
    metadata = {} if source["public"] else {"httpAuth": _export_auth(name, export, environment)}
    route = environment.get("httpRoute") or {}
    if _boolish(route.get("enabled")) and _boolish(route.get("enableS3")):
        metadata["s3"] = {
            "endpointUrl": f"https://{name}.{(environment.get('ingress') or {}).get('domain')}",
            "bucket": export,
            **({"region": region} if region else {}),
            **({"signingId": f"{name}.s3.{export}", "auth": _export_auth(name, export, environment)}
               if not source["public"] else {}),
        }
    if not source["public"]:
        identities = {"datalab-identity": {
            "discoveryUrl": _safe_str((environment.get("iam") or {}).get("issuerURL")).rstrip("/") + "/.well-known/openid-configuration",
            "tokenRequest": {"client_id": name, "scope": f"openid {name}:s3_{export}"},
        }, **_export_identity(environment)}
        metadata["identities"] = identities
        metadata["httpAuth"]["identityRefs"] = list(identities)
        if "s3" in metadata:
            s3 = metadata["s3"]
            signing_id = s3.pop("signingId")
            s3["credentialProvider"] = {"type": "jwtSessionToken", "signingKeyId": signing_id, "signingValue": signing_id}
            s3["identityRefs"] = list(identities)
    return metadata


def _http_export_gateway(name, exports, hostname):
    route_pattern = r"^/(?:api/public/(?:catalog|share|dl)|share)/([a-z][a-z0-9-]{1,38}[a-z0-9])(?:/|\?|$)"
    lines = [
        "pid /tmp/export-nginx.pid;", "error_log /dev/stderr warn;",
        "events { worker_connections 1024; }", "http {", "  access_log off;",
        "  client_body_temp_path /tmp/body; proxy_temp_path /tmp/proxy;",
        "  fastcgi_temp_path /tmp/fastcgi; uwsgi_temp_path /tmp/uwsgi; scgi_temp_path /tmp/scgi;",
    ]
    for variable, target in (("request_uri", "export_name"), ("uri", "normalized_export_name")):
        lines.extend([f"  map ${variable} ${target} {{", '    default "";', f'    "~{route_pattern}" $1;', "  }"])
    for target, values in (
        ("export_mode", {key: "public" if source["public"] else "private" for key, source in exports.items()}),
        ("export_group", {key: f"role:{name}:s3_{key}" for key in exports}),
    ):
        lines.extend([f"  map $export_name ${target} {{", '    default "";'])
        lines.extend(f'    "{key}" "{value}";' for key, value in sorted(values.items()))
        lines.append("  }")
    lines.extend([
        '  map "$request_method:$http_sec_fetch_mode:$http_accept" $export_browser_navigation {',
        "    default 0;",
        '    "~^GET:navigate:" 1;',
        '    "~*^GET::(?:[^,]*,)*\\s*text/html(?:\\s*;|\\s*,|$)" 1;',
        "  }",
        '  map "$export_browser_navigation:$uri" $export_signin_allowed {',
        "    default 0;",
        '    "~^1:" 1;',
        '    "~^0:/share/" 1;',
        "  }",
    ])
    # Login and session refresh can both return several Set-Cookie headers.
    workspace_proxy = [
        "      proxy_buffer_size 16k;",
        "      proxy_buffers 4 16k;",
        "      proxy_busy_buffers_size 32k;",
        "      proxy_set_header Host $http_host;",
        "      proxy_set_header X-Forwarded-Proto https;",
        "      proxy_pass http://127.0.0.1:4180;",
    ]
    lines.extend([
        "  server {", "    listen 8083;",
        "    large_client_header_buffers 4 16k;",
        "    location = /_ready { proxy_pass http://127.0.0.1:4181/ready; }",
        "    location = /_live { return 200; }",
        "    location ~ ^/(?:api/public/(?:catalog|share|dl)|share)(?:/|$) {",
        '      if ($export_name != $normalized_export_name) { return 400; }',
        '      if ($export_mode = "") { return 404; }',
        "      limit_except GET OPTIONS { deny all; }",
        '      add_header Access-Control-Allow-Origin "*" always;',
        '      add_header Access-Control-Allow-Methods "GET, HEAD, OPTIONS" always;',
        '      add_header Access-Control-Allow-Headers "Authorization, Content-Type, Range" always;',
        '      add_header Access-Control-Expose-Headers "Location, Content-Length, Content-Range, ETag" always;',
        "      if ($request_method = OPTIONS) { return 204; }",
        "      auth_request /_export_auth;",
        "      error_page 401 = @export_signin;",
        "      proxy_hide_header Access-Control-Allow-Origin;",
        "      proxy_hide_header Access-Control-Allow-Methods;",
        "      proxy_hide_header Access-Control-Allow-Headers;",
        "      proxy_hide_header Access-Control-Expose-Headers;",
        f"      proxy_set_header Host {hostname};",
        "      proxy_set_header X-Forwarded-Proto https;",
        "      proxy_buffering off; proxy_read_timeout 3600s;",
        "      proxy_pass http://127.0.0.1:8888;", "    }",
        "    location /api/public/ { return 404; }",
        "    location /oauth2/exports/ {",
        f"      proxy_set_header Host {hostname};",
        "      proxy_set_header X-Forwarded-Proto https;",
        "      proxy_pass http://127.0.0.1:4181;", "    }",
        "    location @export_signin {",
        '      if ($http_authorization != "") { return 401; }',
        '      if ($export_signin_allowed = 0) { return 401; }',
        f"      proxy_set_header Host {hostname};",
        "      proxy_set_header X-Forwarded-Proto https;",
        f"      proxy_set_header X-Auth-Request-Redirect https://{hostname}$request_uri;",
        "      rewrite ^ /oauth2/exports/start? break;",
        "      proxy_pass http://127.0.0.1:4181;", "    }",
        "    location = /_export_auth {", "      internal;",
        '      if ($export_mode = "public") { return 202; }',
        "      proxy_pass_request_body off;", '      proxy_set_header Content-Length "";',
        "      proxy_set_header Cookie $http_cookie;",
        "      proxy_set_header Authorization $http_authorization;",
        "      proxy_pass http://127.0.0.1:4181/oauth2/exports/auth?allowed_groups=$export_group;", "    }",
        "    location = /oauth2/callback {", *workspace_proxy, "    }",
        "    location / {", *workspace_proxy, "    }", "  }", "}", "",
    ])
    return "\n".join(lines)


def _vcluster_role(instance, group):
    return f"vclusters_{instance}_{group}"


def _vcluster_groups(config):
    groups = {group["name"]: group for group in config.get("groups") or []}
    groups["cluster-admin"] = {
        "name": "cluster-admin", "namespace": "*", "role": "cluster-admin"
    }
    return [groups[name] for name in sorted(groups)]
