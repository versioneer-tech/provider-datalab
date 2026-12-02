#!/usr/bin/env python3
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check HTTPS path routing, Datalab authorization, and persistent cluster state."""

import argparse
import base64
import http.client
import http.server
import json
import os
import secrets
from pathlib import Path
import select
import socket
import threading
import ssl
import subprocess
import time
from tempfile import TemporaryDirectory
from urllib.parse import urlencode
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ISSUER = "https://keycloak.keycloak:8443/realms/integration"
LAB = "verify-vcluster"
HOST = "verify-vcluster.lab.acme.com"


CATALOG_PATH = "/api/v1/namespaces/demo/services/catalog:8080/proxy"
COLLECTION = "verify-vcluster-catalog"


class ApiError(AssertionError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def wait_until(check, message, seconds=300):
    deadline = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < deadline, message
        time.sleep(3)


def check_workload_quota(api, bearer):
    # These limits exceed the host budget even when this profile uses a larger quota.
    for resource, limit in (("cpu", "1000"), ("memory", "1Ti")):
        name = "test-" + resource + "-quota"
        api("/api/v1/namespaces/demo/pods", bearer, {
            "apiVersion": "v1", "kind": "Pod", "metadata": {"name": name},
            "spec": {"restartPolicy": "Never", "automountServiceAccountToken": False,
                     "containers": [{"name": "probe", "image": "python:3.13-alpine@sha256:9ef1a599f863231c3d91e941389bfdc4a2d6070557243d54df1a4e57015b960e",
                                     "command": ["sleep", "3600"],
                                     "resources": {"requests": {"cpu": "10m", "memory": "16Mi"},
                                                   "limits": {"cpu": "1", "memory": "512Mi", resource: limit}}}]},
        }, method="POST", expected=201)
        wait_until(lambda: any(
            "exceeded quota" in event.get("message", "") and "limits." + resource in event["message"]
            for event in api("/api/v1/namespaces/demo/events?fieldSelector=involvedObject.name%3D" + name, bearer)["items"]
        ), "Virtual " + resource + " probe did not report host quota rejection", seconds=60)
        api("/api/v1/namespaces/demo/pods/" + name, bearer, method="DELETE", expected=(200, 202))
    print("PASS virtual workloads cannot exceed host CPU and memory quotas", flush=True)


def check_catalog(api, bearer):
    result = None

    def searchable():
        nonlocal result
        try:
            result = api(
                CATALOG_PATH + "/search",
                bearer,
                {"collections": [COLLECTION], "bbox": [16, 47, 18, 49]},
                method="POST",
            )
        except ApiError as error:
            if error.status != 503:
                raise
            return False
        return True

    # The virtual API can be ready before the catalog Pod after resume.
    wait_until(searchable, "STAC catalog search stayed unavailable", seconds=300)
    assert [item["id"] for item in result["features"]] == ["catalog-item"]
    assert result["features"][0]["collection"] == COLLECTION
    print(
        "PASS Datalab catalog item is searchable through the vcluster API", flush=True
    )


def deploy_catalog(api, bearer):
    postgres = Path("/postgres")
    admin_values = {
        key: (postgres / key).read_text().strip()
        for key in ("host", "port", "user", "password")
    }
    values = {"PG" + key.upper(): value for key, value in admin_values.items()}
    values["PGDATABASE"] = "catalog"
    for name, data in (
        ("catalog-postgres-admin", admin_values),
        (
            "catalog-postgres",
            {**values, "PGUSER": "catalog", "PGPASSWORD": secrets.token_urlsafe(32)},
        ),
    ):
        api(
            "/api/v1/namespaces/demo/secrets",
            bearer,
            method="POST",
            expected=201,
            body={
                "apiVersion": "v1",
                "kind": "Secret",
                "metadata": {"name": name},
                "stringData": data,
            },
        )
    documents = json.loads(Path("/test/catalog.json").read_text())
    api(
        "/apis/batch/v1/namespaces/demo/jobs",
        bearer,
        documents[0],
        method="POST",
        expected=201,
    )

    def initialization_finished():
        status = api("/apis/batch/v1/namespaces/demo/jobs/catalog-initialize", bearer).get(
            "status", {}
        )
        assert not status.get("failed"), "PgSTAC initialization Job failed"
        return status.get("succeeded") == 1

    wait_until(initialization_finished, "PgSTAC initialization did not finish")
    # Remove the administrator credential before starting the application.
    api(
        "/api/v1/namespaces/demo/secrets/catalog-postgres-admin",
        bearer,
        method="DELETE",
    )
    api(
        "/apis/apps/v1/namespaces/demo/deployments",
        bearer,
        documents[1],
        method="POST",
        expected=201,
    )
    api(
        "/api/v1/namespaces/demo/services",
        bearer,
        documents[2],
        method="POST",
        expected=201,
    )

    def catalog_ready():
        deployment = api("/apis/apps/v1/namespaces/demo/deployments/catalog", bearer)
        status = deployment.get("status", {})
        return (
            status.get("observedGeneration") == deployment["metadata"]["generation"]
            and status.get("replicas") == 1
            and status.get("readyReplicas") == 1
            and status.get("updatedReplicas") == 1
            and status.get("unavailableReplicas", 0) == 0
        )

    wait_until(catalog_ready, "STAC FastAPI did not become ready")
    api(
        CATALOG_PATH + "/collections",
        bearer,
        {
            "type": "Collection",
            "stac_version": "1.0.0",
            "id": COLLECTION,
            "description": "The Datalab integration catalog.",
            "license": "proprietary",
            "links": [],
            "extent": {
                "spatial": {"bbox": [[16, 47, 18, 49]]},
                "temporal": {"interval": [["2025-01-01T00:00:00Z", None]]},
            },
        },
        method="POST",
        expected=(200, 201),
    )
    api(
        CATALOG_PATH + f"/collections/{COLLECTION}/items",
        bearer,
        {
            "type": "Feature",
            "stac_version": "1.0.0",
            "id": "catalog-item",
            "collection": COLLECTION,
            "geometry": {"type": "Point", "coordinates": [17, 48]},
            "bbox": [17, 48, 17, 48],
            "properties": {"datetime": "2025-01-01T00:00:00Z"},
            "links": [],
            "assets": {},
        },
        method="POST",
        expected=(200, 201),
    )
    check_catalog(api, bearer)
    before = {
        p["metadata"]["uid"]
        for p in api(
            "/api/v1/namespaces/demo/pods?labelSelector=app%3Dcatalog", bearer
        )["items"]
    }
    api(
        "/apis/apps/v1/namespaces/demo/deployments/catalog",
        bearer,
        {
            "spec": {
                "template": {
                    "metadata": {
                        "annotations": {"test.datalab/restart": str(time.time())}
                    }
                }
            }
        },
        method="PATCH",
    )
    wait_until(catalog_ready, "STAC FastAPI did not recover after restart")
    after = {
        p["metadata"]["uid"]
        for p in api(
            "/api/v1/namespaces/demo/pods?labelSelector=app%3Dcatalog", bearer
        )["items"]
    }
    assert after - before, "The catalog API did not restart"
    check_catalog(api, bearer)
    print("PASS PostgreSQL catalog survives a STAC API restart", flush=True)


def admin_identity(path, values=None, method=None):
    data = json.dumps(values).encode() if values is not None else None
    headers = {"Content-Type": "application/json"}
    # Master-realm tokens can expire during reconciliation waits.
    headers["Authorization"] = "Bearer " + admin_token()
    context = ssl.create_default_context(cafile="/test/issuer.crt")
    with urlopen(
        Request(
            "https://keycloak.keycloak:8443" + path,
            data=data,
            headers=headers,
            method=method,
        ),
        context=context,
        timeout=30,
    ) as result:
        body = result.read()
        return json.loads(body) if body else None


def token(client, secret, realm="integration", origin="https://keycloak.keycloak:8443", scope=""):
    values = {
        "grant_type": "client_credentials",
        "client_id": client,
        "client_secret": secret,
    }
    if scope:
        values["scope"] = scope
    data = urlencode(values).encode()
    context = ssl.create_default_context(cafile="/test/issuer.crt")
    with urlopen(
        Request(f"{origin}/realms/{realm}/protocol/openid-connect/token", data=data),
        context=context,
        timeout=30,
    ) as result:
        return json.load(result)["access_token"]


def admin_token():
    data = urlencode(
        {
            "grant_type": "password",
            "client_id": "admin-cli",
            "username": "integration-admin",
            "password": "integration-admin",
        }
    ).encode()
    context = ssl.create_default_context(cafile="/test/issuer.crt")
    with urlopen(
        Request(
            "https://keycloak.keycloak:8443/realms/master/protocol/openid-connect/token",
            data=data,
        ),
        context=context,
        timeout=30,
    ) as result:
        return json.load(result)["access_token"]


def verify_member_roles(removed, instances):
    profile_roles = {
        f"vclusters_{instance}_cluster-admin" for instance in instances
    }
    if "vc0" in instances:
        profile_roles.add("vclusters_vc0_namespace-demo")
    if "vc1" in instances:
        profile_roles.add("vclusters_vc1_namespace-other")
    expected = set() if removed else profile_roles

    def assigned():
        clients = admin_identity("/admin/realms/integration/clients?clientId=" + LAB)
        users = admin_identity("/admin/realms/integration/users?username=verify-s3&exact=true")
        assert len(clients) == len(users) == 1
        client = "/admin/realms/integration/clients/" + clients[0]["id"]
        claims = admin_identity(
            client + "/evaluate-scopes/generate-example-access-token?"
            + urlencode({"userId": users[0]["id"], "scope": "openid " + LAB + ":ws_access"
                         + "".join(" " + LAB + ":vclusters_" + instance + "_cluster-admin" for instance in instances)
                         + (" " + LAB + ":vclusters_vc0_namespace-demo" if "vc0" in instances else "")
                         + (" " + LAB + ":vclusters_vc1_namespace-other" if "vc1" in instances else "")}),
        )
        roles = set(claims.get("resource_access", {}).get(LAB, {}).get("roles", []))
        if {role for role in roles if role.startswith("vclusters_")} != expected:
            return False
        if ("ws_access" in roles) != (not removed):
            return False
        account = admin_identity(client + "/service-account-user")
        mappings = admin_identity(
            "/admin/realms/integration/users/" + account["id"]
            + "/role-mappings/clients/" + clients[0]["id"] + "/composite",
        )
        return {role["name"] for role in mappings} == {"ws_api", *profile_roles}

    wait_until(assigned, "Datalab member roles did not reach the expected state")
    print("PASS Datalab member and service-account profile grants", flush=True)


def verify_user_exchange(api):
    context = ssl.create_default_context(cafile="/test/issuer.crt")
    secret = next((Path("/oauth") / key).read_text().strip()
                  for key in ("clientSecret", "client_secret")
                  if (Path("/oauth") / key).is_file())
    endpoint = ISSUER + "/protocol/openid-connect/token"
    profile = LAB + ":vclusters_vc0_namespace-demo"

    def claims(value):
        return json.loads(base64.urlsafe_b64decode(value.split(".")[1] + "=="))

    def issue(values):
        with urlopen(Request(endpoint, data=urlencode(values).encode()), context=context, timeout=30) as result:
            return json.load(result)

    def permission_matrix(label, subject, eligible, machine=False):
        scenarios = [[], ["vclusters_vc0_namespace-demo"], ["vclusters_vc0_cluster-admin"],
                     ["ws_api"], ["vclusters_vc0_namespace-demo", "vclusters_vc0_cluster-admin", "ws_api"]]
        for roles in scenarios:
            scope = " ".join(["openid", *(LAB + ":" + role for role in roles)])
            forms = [{"grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
                "client_id": LAB, "client_secret": secret, "subject_token": subject,
                "subject_token_type": "urn:ietf:params:oauth:token-type:access_token",
                "requested_token_type": "urn:ietf:params:oauth:token-type:access_token",
                "audience": LAB, "scope": scope}]
            if machine:
                forms.append({"grant_type": "client_credentials", "client_id": LAB,
                              "client_secret": secret, "scope": scope})
            for form in forms:
                result = issue(form)["access_token"]
                actual = set(claims(result).get("resource_access", {}).get(LAB, {}).get("roles", []))
                assert actual == (set(roles) if eligible else set()), (label, roles, actual)
                allowed = bool(actual & {"vclusters_vc0_namespace-demo", "vclusters_vc0_cluster-admin"})
                api("/api/v1/namespaces/demo/configmaps", result, expected=200 if allowed else (401, 403))
                api("/api/v1/namespaces", result,
                    expected=200 if "vclusters_vc0_cluster-admin" in actual else (401, 403))

    client = admin_identity("/admin/realms/integration/clients?clientId=" + LAB)[0]
    for scope in admin_identity("/admin/realms/integration/clients/" + client["id"] + "/default-client-scopes"):
        path = "/admin/realms/integration/client-scopes/" + scope["id"]
        mappings = admin_identity(path + "/scope-mappings")
        assert not mappings.get("realmMappings") and not mappings.get("clientMappings"), (
            "Identity scope contains role grants: " + scope["name"]
        )
        mappers = admin_identity(path + "/protocol-mappers/models")
        assert not any("role" in mapper["protocolMapper"] for mapper in mappers), (
            "Identity scope contains a role mapper: " + scope["name"]
        )
    print("PASS default identity scopes contain no role grants or role mappers", flush=True)
    wait_until(lambda: admin_identity("/admin/realms/integration/clients/" + client["id"])
               .get("attributes", {}).get("standard.token.exchange.enabled") == "true",
               "Standard token exchange did not become enabled")
    for username, eligible, is_admin in (
        ("verify-s3", True, True),
        ("verify-vcluster-member", True, False),
        ("verify-vcluster-unassigned", False, False),
    ):
        user = admin_identity("/admin/realms/integration/users?" + urlencode({"username": username, "exact": "true"}))[0]
        password = secrets.token_urlsafe(32)
        admin_identity("/admin/realms/integration/users/" + user["id"],
                 {"firstName": "Integration", "lastName": "User", "email": username + "@example.invalid",
                  "emailVerified": True, "requiredActions": []}, method="PUT")
        admin_identity("/admin/realms/integration/users/" + user["id"] + "/reset-password",
                 {"type": "password", "value": password, "temporary": False}, method="PUT")
        subject = issue({"grant_type": "password", "client_id": "test-login",
                         "username": username, "password": password, "scope": "openid"})["access_token"]
        original = claims(subject)
        assert LAB in ([original["aud"]] if isinstance(original["aud"], str) else original["aud"])
        original_roles = set(original.get("resource_access", {}).get(LAB, {}).get("roles", []))
        expected_original = {"ws_api", "ws_access", "vclusters_vc0_namespace-demo", "vclusters_vc1_namespace-other",
                             "vclusters_vc0_cluster-admin", "vclusters_vc1_cluster-admin"} if eligible else set()
        if is_admin:
            expected_original |= {"ws_admin", "vclusters_vc0_cluster-admin", "vclusters_vc1_cluster-admin"}
        assert original_roles == expected_original
        request = [
            ("grant_type", "urn:ietf:params:oauth:grant-type:token-exchange"),
            ("client_id", LAB), ("client_secret", secret), ("subject_token", subject),
            ("subject_token_type", "urn:ietf:params:oauth:token-type:access_token"),
            ("requested_token_type", "urn:ietf:params:oauth:token-type:access_token"),
            ("audience", "test-login"), ("audience", LAB),
        ]
        response = issue([*request, ("scope", profile)])
        exchanged = response["access_token"]
        output = claims(exchanged)
        assert output["sub"] == original["sub"] and output["iss"] == ISSUER
        assert set(output["aud"]) == {LAB, "test-login"}
        assert not output.get("realm_access", {}).get("roles")
        authorization = output.get("resource_access", {})
        if eligible:
            assert set(authorization) == {LAB}
            actual_roles = set(authorization[LAB]["roles"])
            assert actual_roles == {"vclusters_vc0_namespace-demo"}, (
                f"{username}: unexpected exchanged roles {sorted(actual_roles)}"
            )
            assert profile in response["scope"].split()
            api("/api/v1/namespaces/demo/configmaps", exchanged)
            api("/api/v1/namespaces", exchanged, expected=403)
        else:
            assert not authorization
            assert profile not in response["scope"].split()
            api("/api/v1/namespaces/demo/configmaps", exchanged, expected=(401, 403))
        for requested in (LAB + ":" + role + suffix
                          for role in ("ws_access", "ws_admin") for suffix in ("", " " + profile)):
            try:
                issue([*request, ("scope", requested)])
            except HTTPError as error:
                assert error.code == 400 and json.load(error).get("error")
            else:
                raise AssertionError("Exchange accepted a human workspace scope")
        permission_matrix(username, subject, eligible)
    permission_matrix("service-account", issue({"grant_type": "client_credentials",
        "client_id": LAB, "client_secret": secret})["access_token"], True, machine=True)
    print("PASS human and service-account namespace, administrator, API-only, combined, and unscoped service access", flush=True)
    print("PASS user identity, exact exchanged roles and audiences, unauthorized profile omission, and privileged scope rejection", flush=True)
    print("PASS signed exchanged tokens permit namespace reads and reject cluster access", flush=True)


def workspace_account():
    clients = admin_identity("/admin/realms/integration/clients")
    owned = [client for client in clients if client["clientId"] == LAB or client["clientId"].startswith(LAB + "-vcluster-")]
    assert len(owned) == 1 and owned[0]["clientId"] == LAB
    client = "/admin/realms/integration/clients/" + owned[0]["id"]
    account = admin_identity(client + "/service-account-user")
    mapping = "/admin/realms/integration/users/" + account["id"] + "/role-mappings/clients/" + owned[0]["id"]
    return client, mapping


def recreate_workspace_client():
    previous, _ = workspace_account()
    admin_identity(previous, method="DELETE")
    last_report = 0

    def recovered():
        nonlocal last_report
        # Keep the long exec stream active while provider drift checks run.
        if time.monotonic() - last_report >= 30:
            print("Waiting for recreated client scopes, credentials, and roles", flush=True)
            last_report = time.monotonic()
        clients = admin_identity("/admin/realms/integration/clients?clientId=" + LAB)
        if len(clients) != 1:
            return False
        client = "/admin/realms/integration/clients/" + clients[0]["id"]
        if client == previous:
            return False
        try:
            scopes = admin_identity(client + "/optional-client-scopes")
            expected = {
                LAB + ":ws_access", LAB + ":ws_admin", LAB + ":ws_api", "offline_access",
                LAB + ":vclusters_vc0_cluster-admin", LAB + ":vclusters_vc1_cluster-admin",
                LAB + ":vclusters_vc0_namespace-demo", LAB + ":vclusters_vc1_namespace-other",
            }
            if {scope["name"] for scope in scopes} != expected:
                return False
            secret = next((Path("/oauth") / key).read_text().strip()
                          for key in ("clientSecret", "client_secret")
                          if (Path("/oauth") / key).is_file())
            value = token(LAB, secret)
        except HTTPError as error:
            if error.code not in (400, 401, 404):
                raise
            return False
        claims = json.loads(base64.urlsafe_b64decode(value.split(".")[1] + "=="))
        return set(claims.get("resource_access", {}).get(LAB, {}).get("roles", [])) == set()

    # Allow three 10-minute drift polls and credential projection.
    wait_until(recovered, "Datalab authentication did not recover after client recreation", seconds=2100)
    verify_member_roles(False, ["vc0", "vc1"])
    print("PASS recreated Keycloak client recovers scopes, credentials, and member and service-account roles", flush=True)


def set_workspace_roles(roles):
    client, mapping = workspace_account()
    assigned = admin_identity(mapping)
    old = [role for role in assigned if role["name"].startswith("vclusters_")]
    if old:
        admin_identity(mapping, old, method="DELETE")
    if roles:
        available = admin_identity(client + "/roles")
        selected = [role for role in available if role["name"] in roles]
        assert {role["name"] for role in selected} == set(roles)
        admin_identity(mapping, selected, method="POST")


def negative_token(label, roles, audience=LAB, lifetime=None):
    client = "vcluster-test-" + label
    clients = admin_identity(
        "/admin/realms/integration/clients?clientId=" + client
    )
    for existing in clients:
        admin_identity(
            "/admin/realms/integration/clients/" + existing["id"],
            method="DELETE",
        )
    claims = json.dumps({LAB: {"roles": roles}})
    admin_identity(
        "/admin/realms/integration/clients",
        {
            "clientId": client,
            "secret": "vcluster-test-secret",
            "enabled": True,
            "serviceAccountsEnabled": True,
            "standardFlowEnabled": False,
            "fullScopeAllowed": False,
            "attributes": {"access.token.lifespan": str(lifetime)} if lifetime else {},
            "protocolMappers": [
                {
                    "name": "test-roles",
                    "protocol": "openid-connect",
                    "protocolMapper": "oidc-hardcoded-claim-mapper",
                    "config": {
                        "claim.name": "resource_access",
                        "claim.value": claims,
                        "jsonType.label": "JSON",
                        "access.token.claim": "true",
                        "id.token.claim": "false",
                    },
                },
                {
                    "name": "test-audience",
                    "protocol": "openid-connect",
                    "protocolMapper": "oidc-audience-mapper",
                    "config": {
                        "included.custom.audience": audience,
                        "access.token.claim": "true",
                    },
                },
            ],
        },
    )
    return token(client, "vcluster-test-secret")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gateway_ip")
    parser.add_argument("--storage-class", default="standard")
    parser.add_argument("--other-only", action="store_true")
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--read-only", action="store_true")
    parser.add_argument("--revoked", action="store_true")
    parser.add_argument("--member-roles", action="store_true")
    parser.add_argument("--member-removed", action="store_true")
    parser.add_argument("--member-instance", action="append")
    parser.add_argument("--recreate-client", action="store_true")
    parser.add_argument("--volume-binding", choices=("write", "recreate-claim", "check", "absent"))
    args = parser.parse_args()
    if args.recreate_client:
        recreate_workspace_client()
        return
    if args.member_roles or args.member_removed:
        verify_member_roles(args.member_removed, args.member_instance or ["vc0", "vc1"])
        return
    context = ssl.create_default_context(cafile="/test/gateway.crt")

    def api(
        path,
        bearer="",
        body=None,
        method="GET",
        expected=200,
        raw=False,
        instance="vc0",
    ):
        connection = http.client.HTTPSConnection(HOST, timeout=30, context=context)
        connection.sock = context.wrap_socket(
            socket.create_connection((args.gateway_ip, 443), timeout=30),
            server_hostname=HOST,
        )
        headers = {
            "Content-Type": (
                "application/merge-patch+json"
                if method == "PATCH"
                else "application/json"
            )
        }
        if bearer:
            headers["Authorization"] = "Bearer " + bearer
        connection.request(
            method,
            f"/.{instance}" + path,
            body=json.dumps(body) if body is not None else None,
            headers=headers,
        )
        result = connection.getresponse()
        data = result.read()
        connection.close()
        allowed = expected if isinstance(expected, tuple) else (expected,)
        if result.status not in allowed:
            raise ApiError(
                result.status,
                f"{method} {path}: expected {expected}, got {result.status}",
            )
        if result.status == 404 and not raw:
            return {"kind": "Status", "code": 404}
        return data.decode() if raw else (json.loads(data) if data else None)

    def profile_token(profile, instance="vc0", bearer=None):
        config = json.loads(Path(f"/profiles/{profile}/kubeconfig").read_text())
        assert (
            config["clusters"][0]["cluster"]["server"] == f"https://{HOST}/.{instance}"
        )
        assert (
            base64.b64decode(
                config["clusters"][0]["cluster"]["certificate-authority-data"]
            )
            == Path("/test/gateway.crt").read_bytes()
        )
        values = {path.name: path.read_text().strip() for path in Path(f"/profiles/{profile}").iterdir() if path.is_file() and not path.name.startswith(".")}
        assert set(values) == {"kubeconfig", "client-id", "issuer-url"}
        assert values["client-id"] == LAB
        assert set(config["users"][0]["user"]) == {"exec"}
        command = config["users"][0]["user"]["exec"]
        assert "env" not in command
        secret_file = next(Path("/oauth") / key for key in ("clientSecret", "client_secret") if (Path("/oauth") / key).is_file())
        with TemporaryDirectory(prefix="test-vcluster-") as directory:
            # Automated probes supply a token and do not start user login.
            value = bearer if bearer is not None else token(LAB, secret_file.read_text().strip())
            token_file = Path(directory) / "access-token"
            token_file.write_text(value)
            token_file.chmod(0o600)
            sources = {"DATALAB_ACCESS_TOKEN_FILE": str(token_file)}
            credential = subprocess.run(
                [command["command"], *command["args"]],
                check=True,
                capture_output=True,
                text=True,
                env={**os.environ, **sources},
            )
        actual = json.loads(credential.stdout)["status"]["token"]
        assert actual == value, "The profile helper changed the caller token"
        return actual

    def granted_token(profile, role, instance="vc0"):
        # Restore the composed grants after each temporary permission check.
        set_workspace_roles([role])
        try:
            scope = LAB + ":" + role
            value = token(LAB, next((Path("/oauth") / key).read_text().strip()
                                   for key in ("clientSecret", "client_secret")
                                   if (Path("/oauth") / key).is_file()), scope=scope)
            claims = json.loads(base64.urlsafe_b64decode(value.split(".")[1] + "=="))
            assert set(claims["resource_access"][LAB]["roles"]) == {role}
            assert LAB in ([claims["aud"]] if isinstance(claims["aud"], str) else claims["aud"])
            return profile_token(profile, instance, value)
        finally:
            set_workspace_roles(original_profile_roles)

    _, mapping = workspace_account()
    assigned = admin_identity(mapping + "/composite")
    original_profile_roles = [role["name"] for role in assigned if role["name"].startswith("vclusters_")]
    expected_instances = ["vc1"] if args.other_only else ["vc0", "vc1"]
    assert {"vclusters_" + instance + "_cluster-admin" for instance in expected_instances} <= set(original_profile_roles)
    assert {"ws_access", "ws_admin"}.isdisjoint(role["name"] for role in assigned)
    print("PASS workspace account has profile grants without human workspace roles", flush=True)

    if args.other_only:
        other = granted_token("other", "vclusters_vc1_cluster-admin", "vc1")
        assert (
            api(
                "/api/v1/namespaces/default/configmaps/instance-probe",
                other,
                instance="vc1",
            )["data"]["instance"]
            == "vc1"
        )
        print("PASS vc1 remains available after vc0 removal", flush=True)
        return

    for profile, instance in (("administrator", "vc0"), ("editor", "vc0"), ("other", "vc1")):
        if args.revoked and profile == "editor":
            continue
        denied = profile_token(profile, instance)
        claims = json.loads(base64.urlsafe_b64decode(denied.split(".")[1] + "=="))
        assert not claims.get("resource_access", {}).get(LAB, {}).get("roles", [])
        api("/api/v1/namespaces", denied, expected=401, instance=instance)
    print("PASS every downloaded profile rejects an unscoped workspace token", flush=True)
    bearer = granted_token("administrator", "vclusters_vc0_cluster-admin")
    if args.volume_binding:
        from volume_bindings import check_volume_binding
        check_volume_binding(api, bearer, args.volume_binding)
        return
    marker = Path("/tmp/vcluster-editor-token")
    if args.read_only or args.revoked:
        editor = marker.read_text()
        deadline = time.monotonic() + 180
        while True:
            try:
                api(
                    "/api/v1/namespaces/demo/configmaps/editor-probe",
                    editor,
                    expected=(401, 403) if args.revoked else 200,
                )
                api(
                    "/api/v1/namespaces/demo/configmaps",
                    editor,
                    method="POST",
                    body={
                        "apiVersion": "v1",
                        "kind": "ConfigMap",
                        "metadata": {"name": "denied-probe"},
                    },
                    expected=(401, 403),
                )
                claims = json.loads(
                    base64.urlsafe_b64decode(editor.split(".")[1] + "==")
                )
                assert (
                    claims["exp"] > time.time()
                ), "Profile token expired before revocation was verified"
                break
            except (AssertionError, OSError):
                if time.monotonic() > deadline:
                    raise
                time.sleep(3)
        api("/api/v1/namespaces/demo/configmaps/editor-probe", bearer)
        print(
            (
                "PASS revoked profile with retained namespace data"
                if args.revoked
                else "PASS profile downgrade removes write permission"
            ),
            flush=True,
        )
        return
    other = granted_token("other", "vclusters_vc1_cluster-admin", "vc1")
    api("/api/v1/namespaces", other, instance="vc1")
    api("/api/v1/namespaces", other, expected=(401, 403))
    api("/api/v1/namespaces", bearer, expected=(401, 403), instance="vc1")
    print("PASS each virtual cluster rejects the other profile", flush=True)
    editor = granted_token("editor", "vclusters_vc0_namespace-demo")
    verify_user_exchange(api)
    admin_profile = granted_token("administrator", "vclusters_vc0_namespace-demo")
    api("/api/v1/namespaces", admin_profile, expected=403)
    api("/api/v1/namespaces/demo/configmaps", admin_profile)
    print("PASS cluster-admin download keeps the caller's namespace role", flush=True)
    marker.write_text(editor)
    deadline = time.monotonic() + 90
    while True:
        try:
            api("/api/v1/namespaces", bearer)
            break
        except (AssertionError, OSError):
            if time.monotonic() > deadline:
                raise
            time.sleep(3)
    print("PASS HTTPS prefix route and downloaded credential helper", flush=True)

    def volume_pod(pod_name, command, *, http_port=None):
        path = "/api/v1/namespaces/demo/pods/" + pod_name
        api(path, editor, method="DELETE", expected=(200, 202, 404))
        wait_until(lambda: api(path, editor, expected=(200, 404)).get("kind") != "Pod",
                   "The previous volume probe did not terminate")
        api(
            "/api/v1/namespaces/demo/pods",
            editor,
            method="POST",
            expected=201,
            body={
                "apiVersion": "v1",
                "kind": "Pod",
                "metadata": {"name": pod_name},
                "spec": {
                    "containers": [
                        {
                            "name": "worker",
                            "image": "python:3.13-alpine@sha256:9ef1a599f863231c3d91e941389bfdc4a2d6070557243d54df1a4e57015b960e",
                            "command": ["sh", "-ec", command],
                            **({"readinessProbe": {
                                "httpGet": {"path": "/", "port": http_port},
                                "periodSeconds": 1, "timeoutSeconds": 3,
                            }} if http_port is not None else {}),
                            "resources": {
                                "requests": {
                                    "cpu": "10m",
                                    "memory": "16Mi",
                                    "ephemeral-storage": "1Mi",
                                },
                                "limits": {
                                    "cpu": "100m",
                                    "memory": "64Mi",
                                    "ephemeral-storage": "32Mi",
                                },
                            },
                            "volumeMounts": [{"name": "data", "mountPath": "/data"}],
                        }
                    ],
                    "volumes": [
                        {
                            "name": "data",
                            "persistentVolumeClaim": {"claimName": "workload-data"},
                        }
                    ],
                },
            },
        )
        deadline = time.monotonic() + 300
        while not any(
            condition.get("type") == "Ready" and condition.get("status") == "True"
            for condition in api(
                "/api/v1/namespaces/demo/pods/" + pod_name, editor
            ).get("status", {}).get("conditions", [])
        ):
            assert time.monotonic() < deadline, "PVC workload did not become ready"
            time.sleep(3)

    path = "/api/v1/namespaces/default/configmaps/restart-marker"
    if args.check_only:
        assert api(path, bearer)["data"]["marker"] == "persistent"
        claim = api("/api/v1/namespaces/demo/persistentvolumeclaims/workload-data", editor)
        assert claim["metadata"]["uid"] == Path("/tmp/vcluster-volume-uid").read_text()
        volume_pod("volume-reader", "cat /data/marker && echo && sleep 3600")
        deadline = time.monotonic() + 60
        while (
            api(
                "/api/v1/namespaces/demo/pods/volume-reader/log", editor, raw=True
            ).strip()
            != "persistent"
        ):
            assert time.monotonic() < deadline, "Workload PVC data did not survive"
            time.sleep(2)
        check_catalog(api, bearer)
        print(
            "PASS cluster state and workload PVC data after control-plane restart",
            flush=True,
        )
        return
    for instance, value in (("vc0", bearer), ("vc1", other)):
        api(
            "/api/v1/namespaces/default/configmaps",
            value,
            method="POST",
            expected=201,
            instance=instance,
            body={
                "apiVersion": "v1",
                "kind": "ConfigMap",
                "metadata": {"name": "instance-probe"},
                "data": {"instance": instance},
            },
        )
    assert (
        api("/api/v1/namespaces/default/configmaps/instance-probe", bearer)["data"][
            "instance"
        ]
        == "vc0"
    )
    assert (
        api(
            "/api/v1/namespaces/default/configmaps/instance-probe", other, instance="vc1"
        )["data"]["instance"]
        == "vc1"
    )
    print("PASS same-named objects have separate state in vc0 and vc1", flush=True)
    classes = api("/apis/storage.k8s.io/v1/storageclasses", bearer)["items"]
    defaults = [item["metadata"]["name"] for item in classes
                if item["metadata"].get("annotations", {}).get(
                    "storageclass.kubernetes.io/is-default-class") == "true"]
    assert defaults == [args.storage_class], defaults
    print("PASS workloads use the configured default StorageClass", flush=True)
    if api(path, bearer, expected=(200, 404)).get("kind") == "ConfigMap":
        api(path, bearer, method="DELETE")
    api(
        "/api/v1/namespaces/default/configmaps",
        bearer,
        {
            "apiVersion": "v1",
            "kind": "ConfigMap",
            "metadata": {"name": "restart-marker"},
            "data": {"marker": "persistent"},
        },
        method="POST",
        expected=201,
    )
    api(
        "/apis/apiextensions.k8s.io/v1/customresourcedefinitions/checks.vcluster-test.internal",
        bearer,
        method="DELETE",
        expected=(200, 404),
    )
    api(
        "/apis/apiextensions.k8s.io/v1/customresourcedefinitions",
        bearer,
        {
            "apiVersion": "apiextensions.k8s.io/v1",
            "kind": "CustomResourceDefinition",
            "metadata": {"name": "checks.vcluster-test.internal"},
            "spec": {
                "group": "vcluster-test.internal",
                "scope": "Namespaced",
                "names": {"plural": "checks", "singular": "check", "kind": "Check"},
                "versions": [
                    {
                        "name": "v1",
                        "served": True,
                        "storage": True,
                        "schema": {"openAPIV3Schema": {"type": "object"}},
                    }
                ],
            },
        },
        method="POST",
        expected=201,
    )
    api(
        "/api/v1/namespaces/default/pods/admin-workload",
        bearer,
        method="DELETE",
        expected=(200, 404),
    )
    api(
        "/api/v1/namespaces/default/pods",
        bearer,
        {
            "apiVersion": "v1",
            "kind": "Pod",
            "metadata": {"name": "admin-workload"},
            "spec": {
                "containers": [
                    {
                        "name": "worker",
                        "image": "python:3.13-alpine@sha256:9ef1a599f863231c3d91e941389bfdc4a2d6070557243d54df1a4e57015b960e",
                        "command": ["sleep", "3600"],
                        "resources": {
                            "requests": {
                                "cpu": "10m",
                                "memory": "16Mi",
                                "ephemeral-storage": "1Mi",
                            },
                            "limits": {
                                "cpu": "100m",
                                "memory": "64Mi",
                                "ephemeral-storage": "32Mi",
                            },
                        },
                    }
                ]
            },
        },
        method="POST",
        expected=201,
    )
    deadline = time.monotonic() + 300
    while (
        api("/api/v1/namespaces/default/pods/admin-workload", bearer)
        .get("status", {})
        .get("phase")
        != "Running"
    ):
        assert time.monotonic() < deadline, "Virtual workload did not start"
        time.sleep(3)
    print(
        "PASS administrator profile can write data, install a CRD, and run a workload",
        flush=True,
    )
    api(
        "/api/v1/namespaces/demo/configmaps",
        editor,
        {
            "apiVersion": "v1",
            "kind": "ConfigMap",
            "metadata": {"name": "editor-probe"},
            "data": {"marker": "retained"},
        },
        method="POST",
        expected=201,
    )
    api("/api/v1/namespaces/default/configmaps", editor, expected=403)
    api(
        "/api/v1/namespaces",
        editor,
        method="POST",
        body={
            "apiVersion": "v1",
            "kind": "Namespace",
            "metadata": {"name": "denied-probe"},
        },
        expected=403,
    )
    api("/apis/apiextensions.k8s.io/v1/customresourcedefinitions", editor, expected=403)
    api(
        "/apis/rbac.authorization.k8s.io/v1/clusterrolebindings",
        editor,
        method="POST",
        body={
            "apiVersion": "rbac.authorization.k8s.io/v1",
            "kind": "ClusterRoleBinding",
            "metadata": {"name": "denied-probe"},
            "roleRef": {
                "apiGroup": "rbac.authorization.k8s.io",
                "kind": "ClusterRole",
                "name": "cluster-admin",
            },
            "subjects": [
                {
                    "kind": "Group",
                    "apiGroup": "rbac.authorization.k8s.io",
                    "name": f"datalab:{LAB}:vclusters_vc0_namespace-demo",
                }
            ],
        },
        expected=403,
    )
    api("/api/v1/namespaces/demo/persistentvolumeclaims", editor, method="POST", expected=201, body={
        "apiVersion": "v1", "kind": "PersistentVolumeClaim", "metadata": {"name": "workload-data"},
        "spec": {"accessModes": ["ReadWriteOnce"], "storageClassName": args.storage_class,
                 "resources": {"requests": {"storage": "1Mi"}}},
    })
    claim = api("/api/v1/namespaces/demo/persistentvolumeclaims/workload-data", editor)
    assert not any(owner.get("kind") in ("Pod", "Deployment", "StatefulSet")
                   for owner in claim["metadata"].get("ownerReferences", []))
    Path("/tmp/vcluster-volume-uid").write_text(claim["metadata"]["uid"])
    volume_pod(
        "volume-writer",
        "printf persistent > /data/marker; echo stream-log; mkdir -p /www; echo stream-forward > /www/index.html; exec python3 -m http.server 8080 --directory /www",
        http_port=8080,
    )
    assert (
        api("/api/v1/namespaces/demo/persistentvolumeclaims/workload-data", editor)[
            "status"
        ]["phase"]
        == "Bound"
    )
    print(
        "PASS namespace profile, denied escalation, and workload PVC",
        flush=True,
    )

    class GatewayProxy(http.server.BaseHTTPRequestHandler):
        # Keep the public hostname and TLS checks without changing cluster DNS.
        def do_CONNECT(self):
            assert self.path == HOST + ":443"
            with socket.create_connection(
                (args.gateway_ip, 443), timeout=30
            ) as upstream:
                self.send_response(200)
                self.end_headers()
                try:
                    while True:
                        readable, _, _ = select.select(
                            [self.connection, upstream], [], [], 30
                        )
                        if not readable:
                            return
                        for source in readable:
                            chunk = source.recv(65536)
                            if not chunk:
                                return
                            (
                                upstream
                                if source is self.connection
                                else self.connection
                            ).sendall(chunk)
                except ConnectionError:
                    return

        def log_message(self, *_):
            pass

    proxy = http.server.ThreadingHTTPServer(("127.0.0.1", 0), GatewayProxy)
    proxy.daemon_threads = True
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    config = json.loads(Path("/profiles/editor/kubeconfig").read_text())
    config["users"][0]["user"]["exec"]["env"] = [
        {"name": "DATALAB_ACCESS_TOKEN_FILE", "value": str(marker)},
        {"name": "DATALAB_CLIENT_SECRET_FILE", "value": ""},
    ]
    config["clusters"][0]["cluster"][
        "proxy-url"
    ] = f"http://127.0.0.1:{proxy.server_port}"
    kubeconfig = Path("/tmp/vcluster-kubeconfig")
    kubeconfig.write_text(json.dumps(config))
    kubeconfig.chmod(0o600)
    command = [
        "/tmp/kubectl",
        "--kubeconfig",
        str(kubeconfig),
        "--context",
        config["current-context"],
        "-n",
        "demo",
    ]
    try:
        result = subprocess.run(
            [*command, "exec", "volume-writer", "--", "printf", "stream-exec"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == 0 and result.stdout == "stream-exec", result.stderr
        result = subprocess.run(
            [*command, "logs", "volume-writer"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert result.returncode == 0 and "stream-log" in result.stdout, result.stderr
        events = api(
            "/api/v1/namespaces/demo/configmaps?watch=true&timeoutSeconds=2",
            editor,
            raw=True,
        )
        assert any(
            json.loads(line)["object"]["metadata"]["name"] == "editor-probe"
            for line in events.splitlines()
            if line.strip()
        ), events
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        forward = subprocess.Popen(
            [*command, "port-forward", "pod/volume-writer", f"{port}:8080"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            deadline = time.monotonic() + 45
            while True:
                try:
                    with urlopen(f"http://127.0.0.1:{port}/", timeout=3) as response:
                        assert response.read().strip() == b"stream-forward"
                    break
                except OSError:
                    if forward.poll() is not None or time.monotonic() > deadline:
                        raise AssertionError(
                            "Port forwarding failed: "
                            + (
                                forward.stderr.read()
                                if forward.poll() is not None
                                else "timeout"
                            )
                        )
                    time.sleep(1)
        finally:
            forward.terminate()
            forward.communicate(timeout=10)
        print(
            "PASS kubectl exec, logs, watch, and port forwarding through /.vc0",
            flush=True,
        )
        check_workload_quota(api, bearer)
    finally:
        proxy.shutdown()
        proxy.server_close()
        kubeconfig.unlink()
    deploy_catalog(api, editor)
    api("/api/v1/namespaces", expected=(401, 403))
    for label, roles, audience in (
        ("access", ["ws_access"], LAB),
        ("admin", ["ws_admin"], LAB),
        ("api", ["ws_api"], LAB),
        ("no-role", [], LAB),
        ("unknown-profile", ["vcluster-unconfigured"], LAB),
        ("wrong-audience", ["vclusters_vc0_cluster-admin"], "another-datalab"),
    ):
        denied = negative_token(label, roles, audience)
        claims = json.loads(base64.urlsafe_b64decode(denied.split(".")[1] + "=="))
        assert claims["resource_access"][LAB]["roles"] == roles
        assert audience in (
            [claims["aud"]] if isinstance(claims["aud"], str) else claims["aud"]
        )
        api("/api/v1/namespaces", denied, expected=(401, 403))
        print("PASS denied " + label, flush=True)
    set_workspace_roles(["vclusters_vc0_cluster-admin"])
    try:
        wrong_issuer = token(
            Path("/profiles/administrator/client-id").read_text().strip(),
            next((Path("/oauth") / key).read_text().strip() for key in ("clientSecret", "client_secret") if (Path("/oauth") / key).is_file()),
            origin="http://keycloak.keycloak:8080",
            scope=LAB + ":vclusters_vc0_cluster-admin",
        )
    finally:
        set_workspace_roles(original_profile_roles)
    claims = json.loads(base64.urlsafe_b64decode(wrong_issuer.split(".")[1] + "=="))
    assert claims["iss"] != ISSUER
    assert "vclusters_vc0_cluster-admin" in claims["resource_access"][LAB]["roles"]
    api("/api/v1/namespaces", wrong_issuer, expected=(401, 403))
    print("PASS denied wrong issuer", flush=True)
    expired = negative_token("expired", ["vclusters_vc0_cluster-admin"], lifetime=1)
    time.sleep(3)
    api("/api/v1/namespaces", expired, expected=(401, 403))
    parts = bearer.split(".")
    # A changed signature must fail even when claims still contain an allowed role.
    signature = bytearray(base64.urlsafe_b64decode(parts[2] + "=="))
    signature[0] ^= 1
    parts[2] = base64.urlsafe_b64encode(signature).decode().rstrip("=")
    api("/api/v1/namespaces", ".".join(parts), expected=(401, 403))
    print("PASS denied expired token and invalid signature", flush=True)


if __name__ == "__main__":
    main()
