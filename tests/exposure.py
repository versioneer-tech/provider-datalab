# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check Data endpoints, credential projection, and invalid exposure settings."""

import base64
from copy import deepcopy
from pathlib import Path

import yaml

from render import arguments, environment, manifest, render, requirements


def oauth_observer(secret):
    return {
        "apiVersion": "kubernetes.m.crossplane.io/v1alpha1", "kind": "Object",
        "metadata": {"name": "observe-oauth-client-secret-s-joe", "annotations": {
            "crossplane.io/composition-resource-name": "observe-oauth-client-secret-s-joe"}},
        "status": {"atProvider": {"manifest": {
            "apiVersion": "v1", "kind": "Secret",
            "metadata": {"name": "s-joe-oauth-client", "namespace": "default"},
            "data": {"clientSecret": base64.b64encode(secret.encode()).decode()}}}},
    }


def check_routes(args, datalab, observed):
    for exposure in ("ingress", "gateway", "gateway-s3", "disabled-data", "internal"):
        env = environment()
        if exposure in ("ingress", "internal"):
            env["data"]["httpRoute"].update(enabled=False, enableS3=False)
            env["data"]["ingress"].update(enabled=exposure == "ingress", **{"class": "test-ingress", "secret": "wildcard-tls"})
        if exposure == "gateway":
            env["data"]["httpRoute"].pop("enableS3")
        if exposure == "disabled-data":
            env["data"].update({"packageR": {"enabled": False}})
        env["data"]["registry"] = {"enabled": False}
        if exposure == "ingress":
            env["data"]["ingress"]["annotations"] = {}
        if exposure == "gateway-s3":
            env["data"]["httpRoute"]["timeouts"] = {"request": "2h", "backendRequest": "1h30m"}
            env["data"]["oauth2Proxy"] = {"upstreamTimeout": "90m"}
        resources = render(args, env, source=datalab, observed=observed + [oauth_observer("initial-client-secret")])
        assert ("oauth2-client-secret-s-joe" in resources) == (
            exposure in ("ingress", "gateway", "gateway-s3")
        )
        gateway = exposure in ("gateway", "gateway-s3")
        s3 = exposure == "gateway-s3"
        assert ("data-ingress-s-joe" in resources) == (exposure == "ingress")
        assert ("data-route-s-joe" in resources) == gateway
        assert ("data-redirect-s-joe" in resources) == gateway
        if exposure == "ingress":
            assert manifest(resources, "data-ingress-s-joe")["metadata"]["annotations"] == env["data"]["ingress"]["annotations"]
        if gateway:
            route = manifest(resources, "data-route-s-joe")
            assert route["kind"] == "HTTPRoute"
            assert route["spec"]["hostnames"] == ["s-joe.lab.acme.com"]
            backends = {backend["name"]: backend["port"] for rule in route["spec"]["rules"]
                        for backend in rule["backendRefs"]}
            assert backends == ({"package-r": 4180, "data-s3": 8080} if s3 else {"package-r": 4180})
            assert all(rule["timeouts"] == env["data"]["httpRoute"].get("timeouts", {
                "request": "3600s", "backendRequest": "3600s"}) for rule in route["spec"]["rules"])
            redirect = manifest(resources, "data-redirect-s-joe")
            assert redirect["spec"]["rules"][0]["filters"][0]["requestRedirect"]["scheme"] == "https"
        for kind in ("config", "deployment", "service", "networkpolicy"):
            assert (f"data-s3-{kind}-s-joe" in resources) == s3
        assert any(item["metadata"]["name"] == "s-joe-s-joe-audience" for item in resources.values())
        assert ("data-deployment-s-joe" in resources) == (exposure != "disabled-data")
        assert ("runtime-storage-secret-s-joe" in resources) == (exposure != "disabled-data")
        if "observe-runtime-storage-secret-s-joe" in resources:
            assert manifest(resources, "observe-runtime-storage-secret-s-joe")["metadata"]["name"] == "s-joe-storage"
        if exposure != "disabled-data":
            storage = manifest(resources, "runtime-storage-secret-s-joe")["data"]
            assert "aws-credentials" in storage
            assert all(key.startswith("AWS_") or key == "aws-credentials" for key in storage)
        if s3:
            for name in ("data-deployment-s-joe", "data-s3-deployment-s-joe"):
                pod = manifest(resources, name)["spec"]["template"]["spec"]
                containers = pod["containers"]
                names = {entry["name"] for container in containers for entry in container.get("env", [])}
                assert "AWS_SHARED_CREDENTIALS_FILE" in names
                assert names.isdisjoint({"AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN",
                                         "OAUTH2_PROXY_CLIENT_SECRET", "OAUTH2_PROXY_COOKIE_SECRET"})
                mounts = [mount for container in containers for mount in container.get("volumeMounts", [])]
                assert any(mount["name"] == "oauth2-credentials" for mount in mounts)
                assert all("subPath" not in mount for mount in mounts if mount["name"] == "oauth2-credentials")
                container_args = [arg for container in containers for arg in container.get("args", [])]
                assert "--client-secret-file=/var/run/datalab/oauth2/client_secret" in container_args
                assert "--cookie-secret-file=/var/run/datalab/oauth2/cookie_secret" in container_args
                assert "--upstream-timeout=90m" in container_args
        if exposure in ("ingress", "gateway"):
            containers = manifest(resources, "data-deployment-s-joe")["spec"]["template"]["spec"]["containers"]
            assert "--upstream-timeout=3600s" in next(c["args"] for c in containers if c["name"] == "oauth2-proxy")
        print(f"PASS Data exposure: {exposure}", flush=True)


def check_storage_settings(args, datalab):
    env = environment()
    env["data"]["iam"]["namespace"] = "identity"
    env["data"]["storage"].update(forcePathStyle=False)
    resources = render(args, env, source=datalab)
    policy = manifest(resources, "data-s3-networkpolicy-s-joe")["spec"]
    destinations = [target for rule in policy["egress"] for target in rule.get("to", [])]
    assert any(target.get("namespaceSelector", {}).get("matchLabels", {}).get("kubernetes.io/metadata.name") == "identity"
               for target in destinations)
    assert "Egress" in policy["policyTypes"]
    assert any(port["port"] == 8080 for rule in policy["egress"] for port in rule.get("ports", []))
    generated = resources["connection-s-joe-s3"]["stringData"]
    assert generated["AWS_S3_FORCE_PATH_STYLE"] == "false"
    containers = manifest(resources, "data-s3-deployment-s-joe")["spec"]["template"]["spec"]["containers"]
    assert any(entry == {"name": "RCLONE_CONFIG_UPSTREAM_FORCE_PATH_STYLE", "value": "false"}
               for container in containers for entry in container.get("env", []))
    print("PASS custom IAM namespace and storage path style", flush=True)


def check_credential_rotation(args, datalab, observed):
    outputs = []
    cookie_secrets = []
    for secret in ("initial-client-secret", "rotated-client-secret"):
        resources = render(args, environment(), source=datalab, observed=observed + [oauth_observer(secret)])
        projected = manifest(resources, "oauth2-client-secret-s-joe")
        assert "stringData" not in projected
        credentials = {key: base64.b64decode(value).decode() for key, value in projected["data"].items()}
        cookie_secrets.append(credentials.pop("cookie_secret"))
        assert credentials == {"client_id": "s-joe", "client_secret": secret}
        assert len(cookie_secrets[-1].encode()) == 32
        generated = resources["connection-s-joe-s3"]["stringData"]
        assert not any(key.startswith("OAUTH2_") for key in generated)
        assert "secret-s-joe-datalab" not in resources
        assert "[default]" in generated["aws-credentials"]
        outputs.append(resources)
    assert cookie_secrets[0] != cookie_secrets[1], "Client secret rotation must replace the cookie secret"
    for name in ("data-deployment-s-joe", "data-s3-deployment-s-joe"):
        checksums = [manifest(output, name)["spec"]["template"]["metadata"]["annotations"][
            "datalabs.versioneer.at/oauth2-cookie-checksum"] for output in outputs]
        assert checksums[0] != checksums[1]
    print("PASS OAuth credential projection and rotation", flush=True)

    sources = observed + [oauth_observer("initial-client-secret")]
    required = requirements(environment(), sources)
    sanitized = deepcopy(sources)
    for body in sanitized:
        source = body.get("status", {}).get("atProvider", {}).get("manifest", {})
        if source.get("kind") == "Secret":
            source["data"] = {"redacted": None}
    secured = render(args, required, source=datalab, observed=sanitized)
    assert secured == outputs[0]
    print("PASS redacted observer status does not change current credentials", flush=True)

    return outputs[0]


def check_disabled_data(args, datalab, observed, baseline):
    pending = render(args, environment(), source=datalab, observed=[oauth_observer("initial-client-secret")])
    assert "oauth2-client-secret-s-joe" in pending
    disabled_env = environment()
    disabled_env["data"].update({"packageR": {"enabled": False}})
    disabled = render(args, disabled_env, source=datalab, observed=observed + [
        oauth_observer("initial-client-secret"), baseline["oauth2-client-secret-s-joe"],
    ])
    assert "oauth2-client-secret-s-joe" not in disabled
    assert "observe-oauth-client-secret-s-joe" in disabled
    assert disabled["keycloak-client-s-joe"]["spec"]["writeConnectionSecretToRef"]["name"] == "s-joe-oauth-client"
    print("PASS runtime OAuth credentials use the service namespace and are removed with the proxy", flush=True)


def check_invalid_settings(args, datalab):
    for path, value, error in (
        (("ingress", "enabled"), True, "Enable only one"),
        (("httpRoute", "enabled"), False, "enableS3 requires"),
        (("httpRoute", "parentName"), None, "httpRoute.parentName"),
    ):
        env = environment()
        if value is None:
            env["data"][path[0]].pop(path[1])
        else:
            env["data"][path[0]][path[1]] = value
        render(args, env, source=datalab, error=error)
    env = environment()
    env["data"]["ingress"].update(enabled=True, **{"class": "test-ingress"})
    env["data"]["httpRoute"].update(enabled=False, enableS3=False)
    render(args, env, source=datalab, error="ingress.secret")
    print("PASS invalid exposure settings rejected", flush=True)


def check_timeouts(args, datalab):
    for request, backend, error in (
        ("10s", "11s", "backendRequest must not exceed request"),
        ("-1s", "1s", "httpRoute.timeouts.request must be a duration"),
        ("1h", "invalid", "httpRoute.timeouts.backendRequest must be a duration"),
    ):
        env = environment()
        env["data"]["httpRoute"]["timeouts"] = {"request": request, "backendRequest": backend}
        render(args, env, source=datalab, error=error)
    env = environment()
    env["data"]["oauth2Proxy"] = {"upstreamTimeout": "invalid"}
    render(args, env, source=datalab, error="oauth2Proxy.upstreamTimeout must be a duration")
    for request in ("10m", "0s"):
        env = environment()
        env["data"]["httpRoute"]["timeouts"] = {"request": request}
        env["data"]["oauth2Proxy"] = {"upstreamTimeout": "0s"}
        resources = render(args, env, source=datalab)
        assert all(rule["timeouts"] == {"request": request, "backendRequest": request}
                   for rule in manifest(resources, "data-route-s-joe")["spec"]["rules"])
        containers = manifest(resources, "data-deployment-s-joe")["spec"]["template"]["spec"]["containers"]
        assert "--upstream-timeout=0s" in next(c["args"] for c in containers if c["name"] == "oauth2-proxy")
    print("PASS route timeouts inherit request limits; zero disables deadlines", flush=True)


def main():
    args = arguments()
    datalab = yaml.safe_load(Path("examples/base/001-lab.yaml").read_text())
    datalab["spec"] = {key: datalab["spec"][key] for key in ("users", "s3")}
    observed = list(yaml.safe_load_all(Path("tests/observed/001-lab.yaml").read_text()))

    check_routes(args, datalab, observed)
    check_storage_settings(args, datalab)
    baseline = check_credential_rotation(args, datalab, observed)
    check_disabled_data(args, datalab, observed, baseline)
    check_invalid_settings(args, datalab)
    check_timeouts(args, datalab)


if __name__ == "__main__":
    main()
