#!/usr/bin/env python3
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Run the S3 access examples on the dedicated Kind cluster."""

import argparse
import base64
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen
from urllib.parse import urlsplit

import yaml


ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples/raster-access"
INPUTS = yaml.safe_load((EXAMPLE / "inputs.yaml").read_text())
INPUTS["images"] = {key: value["image"] for key, value in INPUTS["images"].items()}
NAMESPACE = "test-raster"
CLUSTER = "provider-datalab-it"
KUBECONFIG = "/tmp/provider-datalab-it.kubeconfig"
CONTEXT = "kind-provider-datalab-it"
BASE = ["kubectl", "--kubeconfig", KUBECONFIG, "--context", CONTEXT]
RESULTS = {}
FIXTURE = {}
WEB_ORIGIN = INPUTS["web"]["origin"]
REALM = INPUTS["web"]["realm"]


def vienna_fixture(directory):
    if directory is None:
        existing = json.loads(kube("get", "configmap/vienna", "-n", NAMESPACE, "--ignore-not-found", "-o", "json", capture=True) or "null")
        return json.loads(existing["data"]["vienna.json"]) if existing else {}
    root = Path(directory).resolve(strict=True)
    descriptor = json.loads((EXAMPLE / "vienna.json").read_text())
    required = {"vienna-s2l2a-26.parquet", "vienna-boundary.geojson"}
    required.update(asset["href"] for item in descriptor["items"] for asset in item["assets"].values())
    files = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise RuntimeError("The Vienna fixture must not contain symbolic links")
        if path.is_file():
            relative = path.relative_to(root).as_posix()
            if relative not in required:
                continue
            files[relative] = {"size": path.stat().st_size, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    missing = required - files.keys()
    if missing:
        raise RuntimeError("Vienna fixture files are missing: " + ", ".join(sorted(missing)))
    return {**descriptor, "files": files}


def run(command, *, data=None, capture=False):
    result = subprocess.run(command, input=data, text=True, capture_output=capture, check=False)
    if result.returncode:
        raise RuntimeError("Command failed: " + " ".join(command[:3]))
    return result.stdout if capture else None


def kube(*args, data=None, capture=False):
    return run([*BASE, *args], data=data, capture=capture)


def apply(*documents):
    kube("apply", "-f", "-", data=yaml.safe_dump_all(documents, sort_keys=False))


def configmap(name, data):
    apply({"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": name, "namespace": NAMESPACE}, "data": data})


def wait(check, message, seconds=600):
    deadline = time.monotonic() + seconds
    while not check():
        if time.monotonic() >= deadline:
            raise RuntimeError(message)
        time.sleep(3)


def workload(name, image, command, *, env=None, secret=None, mounts=(), port=8080, probe="/healthz", memory="256Mi", init_containers=(), pod_security=None):
    container = {"name": name, "image": image, "command": command,
                 "resources": {"requests": {"cpu": "50m", "memory": memory},
                               "limits": {"cpu": "1", "memory": "1Gi"}},
                 "env": [{"name": key, "value": value} for key, value in (env or {}).items()],
                 "volumeMounts": [{"name": "tmp", "mountPath": "/tmp"}]}
    if secret:
        container["envFrom"] = [{"secretRef": {"name": secret}}]
    volumes = [{"name": "tmp", "emptyDir": {}}]
    for volume, path, source in mounts:
        volumes.append({"name": volume, **source})
        container["volumeMounts"].append({"name": volume, "mountPath": path, "readOnly": True})
    if port:
        container["ports"] = [{"containerPort": port}]
        check = {"tcpSocket": {"port": port}} if probe is None else {"httpGet": {"path": probe, "port": port}}
        container["startupProbe"] = {**check, "periodSeconds": 3, "failureThreshold": 120}
        container["readinessProbe"] = {**check, "periodSeconds": 5}
        container["livenessProbe"] = {**check, "periodSeconds": 20, "failureThreshold": 6}
    apply({"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": name, "namespace": NAMESPACE},
           "spec": {"replicas": 1, "selector": {"matchLabels": {"app": name}},
                    "template": {"metadata": {"labels": {"app": name}, "annotations": {
                        "example-code-sha256": hashlib.sha256(b"".join(path.read_bytes() for path in
                            sorted(path for path in EXAMPLE.iterdir() if path.is_file())) + (ROOT / "tests/raster/e2e.py").read_bytes() +
                            json.dumps(FIXTURE, sort_keys=True).encode()).hexdigest()
                    } if mounts else {}}, "spec": {
                        "automountServiceAccountToken": False, "containers": [container], "volumes": volumes,
                        "initContainers": list(init_containers), "securityContext": pod_security or {}}}}})
    if port:
        apply({"apiVersion": "v1", "kind": "Service", "metadata": {"name": name, "namespace": NAMESPACE},
               "spec": {"selector": {"app": name}, "ports": [{"port": port, "targetPort": port}]}})


def ready(name, namespace=NAMESPACE):
    kube("rollout", "status", "deployment/" + name, "-n", namespace, "--timeout=10m")


@contextmanager
def forward(namespace, service, remote_port):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    process = subprocess.Popen([*BASE, "port-forward", "-n", namespace, "service/" + service,
                                f"{port}:{remote_port}", "--address=127.0.0.1"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        def listening():
            if process.poll() is not None:
                raise RuntimeError("Port forwarding failed")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=1):
                    return True
            except OSError:
                return False
        wait(listening, "Port forwarding did not start", seconds=30)
        yield "http://127.0.0.1:" + str(port)
    finally:
        process.terminate()
        process.wait(timeout=10)


def prepare_cluster():
    run(["docker", "ps"], capture=True)
    clusters = run(["kind", "get", "clusters"], capture=True).splitlines()
    nodes = run(["docker", "ps", "-a", "--filter", "label=io.x-k8s.kind.cluster=" + CLUSTER,
                 "--format", "{{.Names}} {{.State}}"], capture=True).splitlines()
    if nodes:
        for node in nodes:
            name, state = node.split()
            if state == "paused":
                run(["docker", "unpause", name])
            elif state in {"exited", "created"}:
                run(["docker", "start", name])
            elif state != "running":
                raise RuntimeError("The dedicated Kind node cannot be resumed")
        run(["kind", "export", "kubeconfig", "--name", CLUSTER, "--kubeconfig", KUBECONFIG])
    elif CLUSTER in clusters:
        raise RuntimeError("Kind reports a cluster without matching nodes")
    else:
        run(["kind", "create", "cluster", "--name", CLUSTER, "--kubeconfig", KUBECONFIG,
             "--config", str(ROOT / "tests/integration/manifests/kind.yaml"), "--wait", "5m"])
    kube("get", "--raw=/readyz", capture=True)
    manifest = run([sys.executable, str(ROOT / "scripts/components.py"), "network-policy", "--manifest"], capture=True)
    kube("apply", "-f", "-", data=manifest)
    run(["env", "PROVIDER_DATALAB_CLUSTER=kind", "PROVIDER_DATALAB_KUBECONFIG=" + KUBECONFIG,
         "PROVIDER_DATALAB_CONTEXT=" + CONTEXT, "PROVIDER_DATALAB_STORAGE_CLASS=standard",
         "PROVIDER_DATALAB_CONTROL_PLANE_STORAGE_CLASS=standard", "bash", str(ROOT / "tests/integration/deploy-platform.bash")])


def webeditor(mounts):
    apply({"apiVersion": "v1", "kind": "Service", "metadata": {"name": "titiler-openeo", "namespace": NAMESPACE},
           "spec": {"selector": {"app": "titiler-openeo"}, "ports": [{"port": 8080, "targetPort": 8080}]}})
    configmap("webeditor", {"default.conf": (EXAMPLE / "webeditor.conf").read_text().replace("DEMO_ORIGIN", WEB_ORIGIN)})
    nginx = run([sys.executable, str(ROOT / "scripts/components.py"), "--image", "nginx/nginx-unprivileged"], capture=True).strip()
    # Copy trusted static assets without running the upstream image's web server.
    assets = {"name": "editor-assets", "image": INPUTS["images"]["webeditor"],
              "command": ["cp", "-R", "/usr/share/nginx/html/.", "/webeditor/"],
              "volumeMounts": [{"name": "editor-assets", "mountPath": "/webeditor"}],
              "resources": {"requests": {"cpu": "10m", "memory": "32Mi"}, "limits": {"cpu": "1", "memory": "128Mi"}},
              "securityContext": {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True,
                                  "capabilities": {"drop": ["ALL"]}}}
    workload("webeditor", nginx, ["nginx", "-g", "daemon off;"],
             mounts=(mounts[0], ("nginx", "/etc/nginx/conf.d", {"configMap": {"name": "webeditor"}}),
                     ("editor-assets", "/usr/share/nginx/html", {"emptyDir": {}})),
             probe="/index.html", memory="64Mi", init_containers=[assets],
             pod_security={"runAsNonRoot": True, "runAsUser": 101, "runAsGroup": 101, "fsGroup": 101})
    ready("webeditor")
    address = kube("get", "service/webeditor", "-n", NAMESPACE, "-o", "jsonpath={.spec.clusterIP}", capture=True)
    hostname = urlsplit(WEB_ORIGIN).hostname
    dns = json.loads(kube("get", "configmap/coredns", "-n", "kube-system", "-o", "json", capture=True))
    corefile = dns["data"]["Corefile"]
    # The browser resolves .localhost to loopback. Pods need the same issuer at the editor Service.
    block = ("# BEGIN test-raster-web\n" + hostname + ":53 {\n    hosts {\n        " + address + " " + hostname +
             "\n    }\n}\n# END test-raster-web\n")
    replacement = re.sub(r"# BEGIN test-raster-web\n.*?# END test-raster-web\n?", "", corefile, flags=re.DOTALL).rstrip() + "\n\n" + block
    if replacement != corefile:
        kube("patch", "configmap/coredns", "-n", "kube-system", "--type=merge", "-p", json.dumps({"data": {"Corefile": replacement}}))
        kube("rollout", "restart", "deployment/coredns", "-n", "kube-system")
        ready("coredns", "kube-system")


def services(resume=False, prepare=False):
    existing = json.loads(kube("get", "namespace", NAMESPACE, "--ignore-not-found", "-o", "json", capture=True) or "null")
    if existing and (not resume or existing["metadata"].get("labels", {}).get("datalabs.versioneer.at/integration") != "true"):
        raise RuntimeError("The example namespace already exists; preserve it and inspect the previous run")
    apply({"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": NAMESPACE,
           "labels": {"datalabs.versioneer.at/integration": "true"}}})
    # Reuse Keycloak on resume; --prepare applies the platform fixtures.
    if prepare or not resume or not kube("get", "deployment/keycloak", "-n", "keycloak", "--ignore-not-found", "-o", "name", capture=True):
        kube("apply", "-f", str(ROOT / "tests/integration/manifests/s3/keycloak.yaml"))
    ready("keycloak", "keycloak")
    manifest = run([sys.executable, str(ROOT / "scripts/components.py"), "contour-provisioner", "--manifest"], capture=True)
    kube("apply", "--server-side", "-f", "-", data=manifest)
    ready("contour-gateway-provisioner", "projectcontour")
    kube("apply", "-f", str(ROOT / "tests/integration/manifests/s3/gateway.yaml"))
    kube("wait", "gateway/verify-s3", "-n", "projectcontour", "--for=condition=Programmed", "--timeout=10m")
    ca = json.loads(kube("get", "secret/wildcard-tls", "-n", "workspace", "-o", "json", capture=True))["data"]["tls.crt"]
    configmap("certificate", {"tls.crt": base64.b64decode(ca).decode()})
    configmap("vienna", {"vienna.json": json.dumps(FIXTURE)})
    code = {path.name: path.read_text() for path in EXAMPLE.glob("*.py")}
    code["john-process.json"] = (EXAMPLE / "john-process.json").read_text()
    code["web-process.json"] = json.dumps({"id": "vienna-rgb", "summary": "Vienna Sentinel-2 RGB", **json.loads(code["john-process.json"])["process"]})
    code["demo-settings.json"] = json.dumps(INPUTS["web"])
    with urlopen(INPUTS["filters"]["url"], timeout=30) as response:
        filters = response.read()
    assert hashlib.sha256(filters).hexdigest() == INPUTS["filters"]["sha256"], "Catalogue filter checksum differs"
    code["eoepca_filters.py"] = filters.decode()
    configmap("code", code)
    configmap("client-code", {**code, "e2e.py": (ROOT / "tests/raster/e2e.py").read_text()})
    configmap("static-code", {"static_client.py": (ROOT / "tests/raster/static_client.py").read_text(),
                              "s3_request.py": (EXAMPLE / "s3_request.py").read_text()})
    if not existing:
        configmap("profiles", {"profiles.json": "{}"})
    mounts = (("code", "/example", {"configMap": {"name": "code"}}),
              ("profiles", "/config", {"configMap": {"name": "profiles"}}),
              ("certificate", "/certs", {"configMap": {"name": "certificate"}}),
              ("vienna", "/fixture", {"configMap": {"name": "vienna"}}))
    webeditor(mounts)
    workload("client", INPUTS["images"]["raster"], ["python", "-c", "import time; time.sleep(86400)"],
             env={"PYTHONPATH": "/example", "SSL_CERT_FILE": "/certs/tls.crt"},
             mounts=(("code", "/example", {"configMap": {"name": "client-code"}}), *mounts[1:]), port=None)
    ready("client")
    check("identity")
    if not existing:
        check("seed")
    return mounts


def check(mode):
    command = [*BASE, "exec", "deployment/client", "-n", NAMESPACE, "--", "python", "-u", "/example/e2e.py", mode]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    print(result.stdout, end="", flush=True)
    if result.returncode:
        print(result.stderr, file=sys.stderr, end="", flush=True)
        raise RuntimeError("The example check failed: " + mode)
    RESULTS[mode] = "passed"


def storage(vienna_directory=None):
    with tempfile.TemporaryDirectory(prefix="raster-storage.") as temporary:
        directory = Path(temporary)
        executable = ROOT / "build/raster-tools/mc"
        if not executable.exists():
            executable.parent.mkdir(parents=True, exist_ok=True)
            installer = "import json,runpy,sys; from pathlib import Path; runpy.run_path(sys.argv[1])['install']('mc',json.loads(sys.argv[2]),Path(sys.argv[3]))"
            run(["env", "GOPATH=" + str(directory / "go"), "GOMODCACHE=" + str(directory / "modules"),
                 "GOCACHE=" + str(directory / "cache"), "GOBIN=" + str(executable.parent),
                 "GOPROXY=https://proxy.golang.org", "GOSUMDB=sum.golang.org", sys.executable, "-c", installer,
                 str(ROOT / "scripts/install-tools.py"), json.dumps(INPUTS["mc"]), str(executable.parent)])

        def mc(*args):
            run([str(executable), "--config-dir", str(directory / "mc"), *args], capture=True)

        with forward("minio", "default-hl", 9000) as endpoint:
            mc("alias", "set", "fixture", endpoint, "minioadmin", "minioadmin")
            for user, buckets, readonly in (("joe", ["test-raster-joe-private", "test-raster-joe-shared"], False),
                                             ("jim", ["test-raster-jim-private", "test-raster-joe-shared"], True)):
                access = "test-raster-" + user
                existing = json.loads(kube("get", "secret/" + access, "-n", "workspace", "--ignore-not-found", "-o", "json", capture=True) or "null")
                secret = base64.b64decode(existing["data"]["AWS_SECRET_ACCESS_KEY"]).decode() if existing else secrets.token_urlsafe(32)
                mc("admin", "user", "add", "fixture", access, secret)
                statements = []
                for bucket in buckets:
                    read = readonly and bucket == "test-raster-joe-shared"
                    statements.extend([
                        {"Effect": "Allow", "Action": ["s3:ListBucket", "s3:GetBucketLocation"], "Resource": ["arn:aws:s3:::" + bucket]},
                        {"Effect": "Allow", "Action": ["s3:GetObject"] if read else ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
                         "Resource": ["arn:aws:s3:::" + bucket + "/*"]}])
                policy = directory / (user + ".json")
                policy.write_text(json.dumps({"Version": "2012-10-17", "Statement": statements}))
                mc("admin", "policy", "create", "fixture", access, str(policy))
                mc("admin", "policy", "attach", "fixture", access, "--user", access)
                apply({"apiVersion": "v1", "kind": "Secret", "metadata": {"name": access, "namespace": "workspace"},
                       "stringData": {"AWS_ACCESS_KEY_ID": access, "AWS_SECRET_ACCESS_KEY": secret,
                                      "AWS_ENDPOINT_URL": "http://default-hl.minio:9000", "AWS_REGION": "us-east-1"}})
            mc("anonymous", "set", "download", "fixture/test-raster-public")
            if vienna_directory:
                for relative in FIXTURE["files"]:
                    mc("cp", str(Path(vienna_directory) / relative), "fixture/test-raster-joe-shared/imagery/vienna-s2l2a-26/" + relative)
                print(f"PASS copied {len(FIXTURE['files'])} Vienna fixture files into Joe's shared bucket", flush=True)
    print("PASS Jim's own storage identity has read-only access to Joe's shared bucket", flush=True)


def datalabs():
    config = yaml.safe_load((ROOT / "tests/integration/manifests/s3/environmentconfig.yaml").read_text())
    config["metadata"]["name"] = "test-raster"
    config["metadata"]["labels"] = {"datalabs.versioneer.at/name": "test-raster"}
    config["data"]["iam"].update({"realm": REALM, "issuerURL": WEB_ORIGIN + "/auth/realms/" + REALM,
                                    "internalURL": "http://keycloak.keycloak:8080/realms/" + REALM})
    apply(config)
    kube("apply", "-f", str(EXAMPLE / "datalabs.yaml"))
    profiles = {}
    for name in ("test-raster-joe", "test-raster-jim"):
        def published():
            lab = json.loads(kube("get", "datalabs.versioneer.at", name, "-n", "workspace", "-o", "json", capture=True))
            s3 = lab.get("status", {}).get("s3", {})
            return bool(s3.get("profiles")) and all(value.get("ready") for value in s3["profiles"])
        wait(published, name + " did not publish ready S3 profiles")
        lab = json.loads(kube("get", "datalabs.versioneer.at", name, "-n", "workspace", "-o", "json", capture=True))
        for descriptor in lab["status"]["s3"]["profiles"]:
            key = name.removeprefix("test-raster-") + "-" + ("shared" if descriptor["name"] == "shared-rasters" else
                                                           "partner" if descriptor["name"] == "partner-rasters" else descriptor["name"])
            profiles[key] = {**descriptor, "endpoint": lab["status"]["s3"]["endpoint"], "datalab": name}
        # Only the test client receives static credentials. Raster services receive profile metadata.
        source = json.loads(kube("get", "secret/" + name, "-n", "workspace", "-o", "json", capture=True))
        apply({"apiVersion": "v1", "kind": "Secret", "metadata": {"name": "static-" + name, "namespace": NAMESPACE},
               "data": source["data"]})
    configmap("profiles", {"profiles.json": json.dumps(profiles)})
    service = json.loads(kube("get", "services", "-n", "projectcontour", "-l", "gateway.networking.k8s.io/gateway-name=verify-s3", "-o", "json", capture=True))
    addresses = [value["spec"]["clusterIP"] for value in service["items"] if any(port["port"] == 443 for port in value["spec"].get("ports", []))]
    assert len(addresses) == 1
    # Keep the TLS names while directing test traffic to the Gateway's cluster address.
    aliases = [{"ip": addresses[0], "hostnames": ["test-raster-joe.lab.acme.com", "test-raster-jim.lab.acme.com"]}]
    client = json.loads(kube("get", "deployment/client", "-n", NAMESPACE, "-o", "json", capture=True))
    spec = client["spec"]["template"]["spec"]
    spec["hostAliases"] = aliases
    spec["volumes"] = [entry for entry in spec["volumes"] if not entry["name"].startswith("static-")]
    spec["containers"][0]["volumeMounts"] = [entry for entry in spec["containers"][0]["volumeMounts"] if not entry["name"].startswith("static-")]
    kube("patch", "deployment/client", "-n", NAMESPACE, "--type=merge", "-p", json.dumps({"spec": {"template": {"spec": spec}}}))
    ready("client")
    check("identity")
    check("grants")
    for user in ("joe", "jane", "jim"):
        source_user = "joe" if user == "jane" else user
        name = "static-" + user
        workload(name, INPUTS["images"]["raster"], ["python", "-c", "import time; time.sleep(86400)"],
                 env={"PYTHONPATH": "/example"}, port=None, memory="64Mi", mounts=(
                     ("code", "/example", {"configMap": {"name": "static-code"}}),
                     ("vienna", "/fixture", {"configMap": {"name": "vienna"}}),
                     ("credentials", "/static/current", {"secret": {"secretName": "static-test-raster-" + source_user}})))
        ready(name)
        kube("exec", "deployment/" + name, "-n", NAMESPACE, "--", "python", "-u", "/example/static_client.py", user)
        RESULTS[name] = "passed"
    return aliases


def raster(mounts, aliases):
    existing = kube("get", "secret/database", "-n", NAMESPACE, "--ignore-not-found", "-o", "name", capture=True)
    if not existing:
        password = secrets.token_urlsafe(24)
        apply({"apiVersion": "v1", "kind": "Secret", "metadata": {"name": "database", "namespace": NAMESPACE},
           "stringData": {"POSTGRES_USER": "postgres", "POSTGRES_PASSWORD": password, "POSTGRES_DB": "postgis",
                          "PGUSER": "postgres", "PGPASSWORD": password, "PGDATABASE": "postgis", "PGPORT": "5432", "PGHOST": "database"}})
    workload("database", INPUTS["images"]["database"],
             ["docker-entrypoint.sh", "postgres", "-c", "shared_buffers=64MB", "-c", "maintenance_work_mem=64MB", "-c", "work_mem=4MB"],
             env={"PGHOST": "/var/run/postgresql"}, secret="database", port=5432, probe=None)
    ready("database")
    workload("catalogue", INPUTS["images"]["catalogue"],
             ["uvicorn", "stac_fastapi.pgstac.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8080"],
             env={"ENABLE_TRANSACTIONS_EXTENSIONS": "true"}, secret="database", probe="/")
    ready("catalogue")
    discovery = WEB_ORIGIN + "/auth/realms/" + REALM + "/.well-known/openid-configuration"
    workload("catalogue-proxy", INPUTS["images"]["proxy"],
             ["uvicorn", "stac_auth_proxy.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8080"],
             env={"UPSTREAM_URL": "http://catalogue:8080", "OIDC_DISCOVERY_URL": discovery,
                  "OIDC_DISCOVERY_INTERNAL_URL": discovery, "ALLOWED_JWT_AUDIENCES": "test-raster", "DEFAULT_PUBLIC": "true",
                  "PYTHONPATH": "/example", "COLLECTIONS_FILTER_CLS": "eoepca_filters:CollectionsFilter",
                  "ITEMS_FILTER_CLS": "eoepca_filters:ItemsFilter"}, mounts=mounts, probe="/_mgmt/ping")
    ready("catalogue-proxy")
    workload("raster", INPUTS["images"]["raster"], ["uvicorn", "raster_access:app", "--host", "0.0.0.0", "--port", "8080"],
             env={"TITILER_STACAPI_STAC_API_URL": "http://catalogue-proxy:8080", "RASTER_PROFILES_FILE": "/config/profiles.json",
                  "TITILER_STACAPI_API_CACHECONTROL": "private, no-store", "PYTHONPATH": "/example",
                  "RASTER_CA_FILE": "/certs/tls.crt", "CURL_CA_BUNDLE": "/certs/tls.crt", "SSL_CERT_FILE": "/certs/tls.crt"}, mounts=mounts, probe="/healthz")
    kube("patch", "deployment/raster", "-n", NAMESPACE, "--type=merge", "-p", json.dumps({"spec": {"template": {"spec": {"hostAliases": aliases}}}}))
    ready("raster")
    workload("titiler-openeo", INPUTS["images"]["titiler-openeo"], ["uvicorn", "titiler_openeo_access:app", "--host", "0.0.0.0", "--port", "8080", "--root-path", "/backend"],
             env={"TITILER_OPENEO_STAC_API_URL": "http://catalogue-proxy:8080", "TITILER_OPENEO_STORE_URL": "/tmp/services.json",
                  "TITILER_OPENEO_AUTH_METHOD": "oidc", "TITILER_OPENEO_AUTH_OIDC_CLIENT_ID": "test-raster-login",
                  "TITILER_OPENEO_AUTH_OIDC_WK_URL": discovery, "TITILER_OPENEO_AUTH_OIDC_NAME_CLAIM": "preferred_username",
                  "TITILER_OPENEO_AUTH_OIDC_REDIRECT_URL": WEB_ORIGIN + "/",
                  "TITILER_OPENEO_AUTH_OIDC_GRANT_TYPES": "authorization_code+pkce refresh_token",
                  "RASTER_WEB_ORIGIN": WEB_ORIGIN,
                  "TITILER_OPENEO_CACHE_DISABLE": "true", "RASTER_PROFILES_FILE": "/config/profiles.json",
                  "PYTHONPATH": "/example", "RASTER_CA_FILE": "/certs/tls.crt",
                  "CURL_CA_BUNDLE": "/certs/tls.crt", "SSL_CERT_FILE": "/certs/tls.crt"}, mounts=mounts)
    kube("patch", "deployment/titiler-openeo", "-n", NAMESPACE, "--type=merge", "-p", json.dumps({"spec": {"template": {"spec": {"hostAliases": aliases}}}}))
    ready("titiler-openeo")
    for service in ("raster", "titiler-openeo"):
        deployment = json.loads(kube("get", "deployment/" + service, "-n", NAMESPACE, "-o", "json", capture=True))
        pod = deployment["spec"]["template"]["spec"]
        assert pod["automountServiceAccountToken"] is False
        assert not any("secret" in volume for volume in pod["volumes"])
        assert not any(container.get("envFrom") or any("secretKeyRef" in value.get("valueFrom", {})
                       for value in container.get("env", [])) for container in pod["containers"])
    RESULTS["raster-credential-isolation"] = "passed"
    print("PASS raster services receive public profiles and CA certificates without backend Secrets or Kubernetes credentials", flush=True)
    check("catalogue")
    check("verify")
    check("titiler-openeo")
    if FIXTURE:
        check("vienna")
    else:
        RESULTS["vienna"] = "skipped: supply --vienna-data to load the common fixture"
        print("SKIPPED Vienna imagery: supply --vienna-data; synthetic access controls still run", flush=True)


def main():
    global FIXTURE
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", action="store_true", help="Create or resume Kind and install the v1 prerequisites")
    parser.add_argument("--resume", action="store_true", help="Reuse an example namespace owned by an earlier run")
    parser.add_argument("--vienna-data", type=Path, help="Path to package-r's prepared vienna-s2l2a-26 fixture")
    args = parser.parse_args()
    if args.prepare:
        prepare_cluster()
    kube("get", "--raw=/readyz", capture=True)
    FIXTURE = vienna_fixture(args.vienna_data)
    mounts = services(args.resume, args.prepare)
    storage(args.vienna_data)
    aliases = datalabs()
    raster(mounts, aliases)
    (ROOT / "build/raster-access").mkdir(parents=True, exist_ok=True)
    output = Path(tempfile.mkdtemp(prefix="run.", dir=ROOT / "build/raster-access"))
    filenames = ["control-tile.png", "control-titiler-openeo.tif"]
    if FIXTURE:
        filenames.extend(["john-tile.png", "john-titiler-openeo.tif"])
    for filename in filenames:
        result = subprocess.run([*BASE, "exec", "deployment/client", "-n", NAMESPACE, "--", "python", "-c",
                                 "import pathlib,sys; sys.stdout.buffer.write(pathlib.Path('/tmp/" + filename + "').read_bytes())"],
                                check=True, capture_output=True)
        (output / filename).write_bytes(result.stdout)
    (output / "results.json").write_text(json.dumps({"apiVersion": "versioneer.at/v1", "checks": RESULTS,
        "data": {"dataset": FIXTURE.get("dataset"), "files": len(FIXTURE.get("files", {})),
                 "scenes": [item["id"] for item in FIXTURE.get("items", [])],
                 "bucket": "test-raster-joe-shared", "prefix": "imagery/vienna-s2l2a-26/"},
        "webeditor": {"origin": WEB_ORIGIN, "backend": WEB_ORIGIN + "/backend", "realm": REALM},
        "credentialDownloadApiTested": False, "storageGrantControllerTested": False}, indent=2) + "\n")
    print("Demo results: " + str(output), flush=True)
    print("PASS S3 access examples. Resources remain in test-raster and the two example Datalabs.", flush=True)


if __name__ == "__main__":
    main()
