#!/usr/bin/env python3
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check real export grants and preserve an open download during policy updates."""

import base64
import hashlib
import json
import os
from pathlib import Path
import secrets
import tempfile
from threading import Event, Thread
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError


TENANT = "verify-s3"
ISSUER = "http://keycloak.keycloak:8080/realms/integration"
PHASE = Path("/tmp/s3-export-phase")
ACTION = Path("/tmp/s3-export-action")
CONFIG = Config(signature_version="s3v4", s3={"addressing_style": "path"},
                retries={"max_attempts": 0}, connect_timeout=5, read_timeout=180)


def http(path, *, form=None, token=None, body=None, method=None):
    headers = {"Authorization": "Bearer " + token} if token else {}
    data = urlencode(form).encode() if form is not None else None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    with urlopen(Request(path, data=data, headers=headers, method=method), timeout=20) as response:
        value = response.read()
        return json.loads(value) if value else None


def token(scope):
    value = http(ISSUER + "/protocol/openid-connect/token", form={
        "grant_type": "client_credentials", "client_id": TENANT,
        "client_secret": os.environ["CLIENT_SECRET"], "scope": "openid " + scope,
    })["access_token"]
    payload = value.split(".")[1]
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    selected = {item.removeprefix(TENANT + ":") for item in scope.split() if item.startswith(TENANT + ":")}
    roles = set(claims.get("resource_access", {}).get(TENANT, {}).get("roles", []))
    assert roles <= selected, "The S3 token contains an unselected role"
    return value


def reader(access_token, profile=None):
    key = f"{TENANT}.s3.{profile or 'all'}"
    return boto3.client("s3", endpoint_url=f"https://{TENANT}.lab.acme.com", region_name="eu-central-1",
                        aws_access_key_id=key, aws_secret_access_key=key,
                        aws_session_token=access_token, verify="/certs/tls.crt", config=CONFIG)


def denied(client, bucket, key):
    try:
        client.head_object(Bucket=bucket, Key=key)
    except ClientError as error:
        assert error.response["ResponseMetadata"]["HTTPStatusCode"] == 403
    else:
        raise AssertionError("An ungranted S3 request was accepted")


def wait_for(check, message, timeout=240):
    deadline = time.monotonic() + timeout
    while not check():
        if time.monotonic() >= deadline:
            raise AssertionError(message)
        time.sleep(2)


def action(value):
    wait_for(lambda: ACTION.exists() and ACTION.read_text().strip() == value, "No control action: " + value)


def verify_permission_requests(admin, root, key):
    endpoint = ISSUER + "/protocol/openid-connect/token"
    credentials = {"client_id": TENANT, "client_secret": os.environ["CLIENT_SECRET"]}
    subjects = [("service-account", token(""))]
    for label, username in [("user-admin", "verify-s3"), ("user-access", "verify-vcluster-member")]:
        user = http(root + "/users?" + urlencode({"username": username, "exact": "true"}), token=admin)[0]
        password = secrets.token_urlsafe(32)
        path = root + "/users/" + user["id"]
        http(path, token=admin, body={"firstName": "Integration", "lastName": "User",
             "email": username + "@example.invalid", "emailVerified": True, "requiredActions": []}, method="PUT")
        http(path + "/reset-password", token=admin,
             body={"type": "password", "value": password, "temporary": False}, method="PUT")
        source = http(endpoint, form={"grant_type": "password", "client_id": "test-login",
            "username": username, "password": password, "scope": "openid"})["access_token"]
        subjects.append((label, source))
    scenarios = [[], ["ws_api"], ["s3_project-a"], ["ws_api", "s3_project-a"], ["s3_all"]]
    for label, subject in subjects:
        for roles in scenarios:
            scope = " ".join(["openid", *(TENANT + ":" + role for role in roles)])
            forms = [{**credentials, "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
                "subject_token": subject, "subject_token_type": "urn:ietf:params:oauth:token-type:access_token",
                "requested_token_type": "urn:ietf:params:oauth:token-type:access_token",
                "audience": TENANT, "scope": scope}]
            if label == "service-account":
                forms.append({**credentials, "grant_type": "client_credentials", "scope": scope})
            for form in forms:
                result = http(endpoint, form=form)["access_token"]
                payload = result.split(".")[1]
                claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
                assert set(claims.get("resource_access", {}).get(TENANT, {}).get("roles", [])) == set(roles), label
                client = reader(result, "project-a")
                if "s3_project-a" in roles:
                    assert client.get_object(Bucket="project-a", Key="report.txt")["Body"].read() == key.encode()
                else:
                    denied(client, "project-a", "report.txt")
    print("PASS human and service-account S3 scopes, exchange, combined access, and unselected export denial", flush=True)


def main():
    storage = boto3.client("s3", endpoint_url="http://default-hl.minio:9000", region_name="eu-central-1",
                           aws_access_key_id="minioadmin", aws_secret_access_key="minioadmin", config=CONFIG)
    bucket = "verify-s3-exports"
    created = False
    try:
        storage.head_bucket(Bucket=bucket)
    except ClientError as error:
        assert error.response["ResponseMetadata"]["HTTPStatusCode"] == 404
        storage.create_bucket(Bucket=bucket)
        created = True
    if not created:
        assert not storage.list_objects_v2(Bucket=bucket, MaxKeys=1).get("Contents"), (
            "The S3 export fixture bucket contains data; preserve it and stop"
        )
    keys = ("project-a/report.txt", "project-a/stream.bin", "project-b/report.txt", "private/report.txt")
    stream = None
    download = None
    finish_download = Event()
    download_done = Event()
    download_errors = []
    try:
        for key in (keys[0], keys[2], keys[3]):
            storage.put_object(Bucket=bucket, Key=key, Body=key.encode())
        chunk = b"S3 export streaming fixture\n" * 4096
        expected = hashlib.sha256()
        with tempfile.TemporaryFile() as content:
            for _ in range(640):
                content.write(chunk)
                expected.update(chunk)
            size = content.tell()
            content.seek(0)
            storage.put_object(Bucket=bucket, Key=keys[1], Body=content)

        # These are the disposable administrator credentials from the realm fixture.
        admin = http("http://keycloak.keycloak:8080/realms/master/protocol/openid-connect/token", form={
            "grant_type": "password", "client_id": "admin-cli",
            "username": "integration-admin", "password": "integration-admin",
        })["access_token"]
        root = "http://keycloak.keycloak:8080/admin/realms/integration"
        verify_permission_requests(admin, root, keys[0])
        admin = http("http://keycloak.keycloak:8080/realms/master/protocol/openid-connect/token", form={
            "grant_type": "password", "client_id": "admin-cli",
            "username": "integration-admin", "password": "integration-admin",
        })["access_token"]
        client_id = http(root + "/clients?" + urlencode({"clientId": TENANT}), token=admin)[0]["id"]
        service_user = http(root + f"/clients/{client_id}/service-account-user", token=admin)["id"]
        role = http(root + f"/clients/{client_id}/roles/s3_project-a", token=admin)
        mappings = root + f"/users/{service_user}/role-mappings/clients/{client_id}"
        http(mappings, token=admin, body=[role], method="DELETE")
        try:
            ungranted = token(TENANT + ":s3_project-a")
            denied(reader(ungranted, "project-a"), "project-a", "report.txt")
            denied(reader(ungranted), "all", keys[0])
        finally:
            http(mappings, token=admin, body=[role], method="POST")
        print("PASS dynamic Keycloak role removal denies both the requested export and export all", flush=True)

        for requested in ("", TENANT + ":ws_api"):
            denied(reader(token(requested), "project-a"), "project-a", "report.txt")
        print("PASS unscoped and API-only tokens cannot read S3 exports", flush=True)

        first_token = token(TENANT + ":s3_project-a")
        first = reader(first_token, "project-a")

        def first_ready():
            try:
                return {entry["Name"] for entry in first.list_buckets()["Buckets"]} == {"project-a"}
            except ClientError:
                return False
        wait_for(first_ready, "The initial export did not become usable")
        listed = first.list_objects_v2(Bucket="project-a")
        assert {item["Key"] for item in listed["Contents"]} == {"report.txt", "stream.bin"}
        assert first.get_object(Bucket="project-a", Key="report.txt")["Body"].read() == keys[0].encode()
        assert first.get_object(Bucket="project-a", Key="report.txt", Range="bytes=0-6")["Body"].read() == b"project"
        try:
            first.get_object(Bucket=bucket, Key=keys[3])
        except ClientError as error:
            assert error.response["ResponseMetadata"]["HTTPStatusCode"] in (403, 404)
        else:
            raise AssertionError("The virtual view exposes an unmapped backend bucket")
        try:
            first.get_object(Bucket="project-a", Key="../private/report.txt")
        except ClientError as error:
            assert error.response["ResponseMetadata"]["HTTPStatusCode"] in (400, 403, 404)
        else:
            raise AssertionError("An object path escaped the configured export")
        denied(reader(first_token), "all", keys[0])
        denied(reader(first_token, "project-b"), "project-b", "report.txt")
        for operation, extra in (("put_object", {"Body": b"forbidden"}), ("delete_object", {})):
            try:
                getattr(first, operation)(Bucket="project-a", Key="report.txt", **extra)
            except ClientError as error:
                assert error.response["ResponseMetadata"]["HTTPStatusCode"] == 403
            else:
                raise AssertionError("A read-only export accepted a write")
        print("PASS virtual reads, write denial, and cross-export denial", flush=True)

        stream = first.get_object(Bucket="project-a", Key="stream.bin")["Body"]
        actual = hashlib.sha256()
        initial = stream.read(4096)
        actual.update(initial)
        received = len(initial)

        def drain_download():
            nonlocal received
            try:
                while part := stream.read(64 * 1024):
                    received += len(part)
                    actual.update(part)
                    # Keep data moving during policy updates, then finish at full speed.
                    finish_download.wait(0.5)
            except Exception as error:
                download_errors.append(error)
            finally:
                download_done.set()

        download = Thread(target=drain_download, daemon=True)
        download.start()
        PHASE.write_text("add")
        action("added")

        def second_ready():
            try:
                second = reader(token(TENANT + ":s3_project-b"), "project-b")
                return second.get_object(Bucket="project-b", Key="report.txt")["Body"].read() == keys[2].encode()
            except (ClientError, OSError):
                return False
        wait_for(second_ready, "The added export did not become usable")
        denied(reader(first_token, "project-b"), "project-b", "report.txt")
        denied(reader(token(TENANT + ":s3_project-b"), "project-a"), "project-a", "report.txt")
        print("PASS a new export and its Keycloak role work without restarting the S3 Pod", flush=True)
        PHASE.write_text("remove")
        action("removed")

        def removed():
            try:
                first.head_object(Bucket="project-a", Key="report.txt")
            except ClientError as error:
                return error.response["ResponseMetadata"]["HTTPStatusCode"] == 403
            return False
        wait_for(removed, "The removed export still accepts requests")
        if download_errors:
            raise download_errors[0]
        assert not download_done.is_set(), "The download finished before export removal"
        finish_download.set()
        assert download_done.wait(120), "The open download did not finish"
        if download_errors:
            raise download_errors[0]
        assert received == size
        assert actual.digest() == expected.digest()
        print("PASS export removal denies new requests while the open download finishes intact", flush=True)
        PHASE.write_text("done")
    finally:
        finish_download.set()
        if stream is not None:
            stream.close()
        if download is not None:
            download.join(timeout=5)
        for key in keys:
            storage.delete_object(Bucket=bucket, Key=key)
        if created:
            storage.delete_bucket(Bucket=bucket)


if __name__ == "__main__":
    main()
