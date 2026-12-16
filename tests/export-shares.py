# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check generated export shares, access services, and observed discovery."""

import json

from render import arguments, environment, load, manifest, ready_resources, render, requirements


def main():
    args = arguments()
    source = load("examples/base/001-lab.yaml")
    source["spec"] = {"users": ["joe"], "s3": {"exports": {
        "public": {"public": True, "catalogName": "catalog.parquet", "source": {"bucket": "test-data", "prefix": "public/"}},
        "rgb": {"catalogName": "catalogs/imagery.parquet", "source": {"bucket": "test-data", "prefix": "nested/rgb/"}},
        "alias": {"catalogName": "", "source": {"bucket": "test-data", "prefix": "nested/rgb/"}},
        "whole": {"source": {"bucket": "test-whole", "prefix": ""}},
    }}}
    env = environment()
    env["data"]["storage"]["region"] = "eu-central-1"
    first = render(args, env, source=source, include_composite=True)
    deployment = manifest(first, "data-deployment-s-joe")
    metrics_addresses = [arg.split("=", 1)[1] for container in deployment["spec"]["template"]["spec"]["containers"]
                         for arg in container.get("args", []) if arg.startswith("--metrics-address=")]
    assert len(metrics_addresses) == len(set(metrics_addresses)) == 2
    verifier = next(container for container in deployment["spec"]["template"]["spec"]["containers"]
                    if container["name"] == "export-auth")
    assert "--allowed-group=s-joe" not in verifier["args"]
    assert "--scope=openid email profile s-joe:s3_alias s-joe:s3_rgb s-joe:s3_whole" in verifier["args"]
    assert "--cookie-name=__Host-s-joe-exports" in verifier["args"]
    assert "--session-cookie-minimal=true" in verifier["args"]
    assert "--cookie-expire=5m" in verifier["args"]
    client = first["keycloak-client-s-joe"]["spec"]["forProvider"]
    assert "https://s-joe.lab.acme.com/oauth2/exports/callback" in client["validRedirectUris"]
    initializers = deployment["spec"]["template"]["spec"]["initContainers"]
    shares = {container["args"][3]: container["args"] for container in initializers if container["args"][:2] == ["shares", "add"]}
    assert set(shares) == {"public", "rgb", "alias", "whole"}
    assert shares["rgb"][4] == shares["alias"][4] == "/test-data/nested/rgb"
    assert shares["whole"][4] == "/test-whole"
    assert "--catalog-name=catalog.parquet" in shares["public"]
    assert "--catalog-name=catalogs/imagery.parquet" in shares["rgb"]
    assert not any(arg.startswith(("--catalog-name", "--stac-metadata"))
                   for name in ("alias", "whole") for arg in shares[name])
    assert next(index for index, value in enumerate(initializers) if value["name"] == "prepare-default-user") < next(
        index for index, value in enumerate(initializers) if value["args"][:2] == ["shares", "add"])
    public = json.loads(next(arg.split("=", 1)[1] for arg in shares["public"] if arg.startswith("--stac-metadata=")))
    private = json.loads(next(arg.split("=", 1)[1] for arg in shares["rgb"] if arg.startswith("--stac-metadata=")))
    assert "httpAuth" not in public and "auth" not in public["s3"]
    assert private["httpAuth"]["requiredRoles"] == ["s3_rgb"]
    assert private["s3"]["bucket"] == "rgb" and private["s3"]["auth"]["requiredRoles"] == private["httpAuth"]["requiredRoles"]
    assert private["identities"]["datalab-identity"]["tokenRequest"] == {"client_id": "s-joe", "scope": "openid s-joe:s3_rgb"}
    assert not any(key.startswith("keycloak-s3-role-s-joe.s3.public") for key in first)
    entries = {entry["name"]: entry for entry in first["composite"]["status"]["exports"]}
    assert "s3" not in first["composite"]["status"]
    assert all(not entry["ready"] for entry in entries.values())
    assert all(set(entry) == {"name", "public", "ready", "http", "s3"} for entry in entries.values())
    for name, entry in entries.items():
        assert set(entry["http"]) == {"ready", "shareUrl"} | ({"catalogUrl"} if name in ("public", "rgb") else set())
    assert entries["rgb"]["http"]["catalogUrl"] == "https://s-joe.lab.acme.com/api/public/catalog/rgb"
    assert set(entries["public"]["s3"]) == {"ready", "endpointUrl", "bucket", "region"}
    assert set(entries["rgb"]["s3"]) == {"ready", "endpointUrl", "bucket", "region", "signingId"}
    assert entries["rgb"]["s3"]["signingId"] == "s-joe.s3.rgb"
    native_inputs = requirements(env, "tests/observed/001-lab.yaml", source)
    observed = ready_resources(first)
    for _ in range(3):
        native = requirements(native_inputs, observed, source)
        current = render(args, env, source=source, observed=observed, include_composite=True,
                         required_resources=native)
        assert {"data-deployment-s-joe", "data-s3-deployment-s-joe", "data-route-s-joe",
                "data-export-config-s-joe", "data-s3-profiles-s-joe"} <= current.keys()
        if all(entry["ready"] for entry in current["composite"]["status"]["exports"]):
            break
        observed = ready_resources(current)
    assert all(entry["ready"] for entry in current["composite"]["status"]["exports"]), current["composite"]["status"]["exports"]
    source["spec"]["s3"]["exports"]["rgb"].pop("catalogName")
    source["status"] = current["composite"]["status"]
    without_catalog = render(args, env, source=source, observed=ready_resources(current), include_composite=True,
                             required_resources=native)
    rgb = next(entry for entry in without_catalog["composite"]["status"]["exports"] if entry["name"] == "rgb")
    assert "catalogUrl" not in rgb["http"]
    rgb_share = next(item for item in manifest(without_catalog, "data-deployment-s-joe")["spec"]["template"]["spec"]["initContainers"]
                     if item["args"][:4] == ["shares", "add", "default", "rgb"])
    assert not any(arg.startswith(("--catalog-name", "--stac-metadata")) for arg in rgb_share["args"])
    source.pop("status")
    source["spec"]["s3"]["exports"]["rgb"]["catalogName"] = "catalogs/imagery.parquet"
    stale = ready_resources(current)
    without_runtime = [item for item in native if not (item.get("kind") == "Secret"
                       and item["metadata"].get("name") == "s-joe-storage")]
    missing = render(args, env, source=source, observed=stale, include_composite=True,
                     required_resources=without_runtime)
    assert not {"data-deployment-s-joe", "data-s3-deployment-s-joe"} & missing.keys()
    assert not any(entry["ready"] or entry["http"]["ready"] or entry["s3"]["ready"]
                   for entry in missing["composite"]["status"]["exports"])
    for observed_resource in observed:
        if observed_resource["metadata"].get("annotations", {}).get("crossplane.io/composition-resource-name", "").startswith("keycloak-"):
            observed_resource["status"]["conditions"] = []
    pending = render(args, env, source=source, observed=observed, include_composite=True,
                     required_resources=native)
    entries = {entry["name"]: entry for entry in pending["composite"]["status"]["exports"]}
    assert entries["public"]["ready"] and not entries["rgb"]["ready"]
    print("PASS distinct shares and aliases publish only observed access readiness")

    env["data"]["httpRoute"]["enableS3"] = False
    http_only = render(args, env, source=source, include_composite=True)
    assert not any(key.startswith("data-s3-") for key in http_only)
    assert "data-export-config-s-joe" in http_only
    assert all("s3" not in entry for entry in http_only["composite"]["status"]["exports"])
    assert len([item for item in manifest(http_only, "data-deployment-s-joe")["spec"]["template"]["spec"]["initContainers"]
                if item["args"][:2] == ["shares", "add"]]) == 4
    env["data"].setdefault("packageR", {})["enabled"] = False
    disabled = render(args, env, source=source, include_composite=True)
    assert all(set(entry) == {"name", "public", "ready"} and not entry["ready"]
               for entry in disabled["composite"]["status"]["exports"])
    env["data"]["packageR"]["enabled"] = True
    source["spec"]["s3"]["exports"] = {"public": source["spec"]["s3"]["exports"]["public"]}
    env["data"]["httpRoute"]["enableS3"] = True
    public_only = render(args, env, source=source)
    containers = manifest(public_only, "data-s3-deployment-s-joe")["spec"]["template"]["spec"]["containers"]
    assert {item["name"] for item in containers} == {"s3-public", "gateway"}
    source["spec"]["s3"]["exports"] = {}
    removed = render(args, env, source=source, include_composite=True)
    assert removed["composite"]["status"]["exports"] == []
    assert not any(key.startswith(("data-s3-", "data-export-config-")) for key in removed)
    assert not any(item["args"][:2] == ["shares", "add"] for item in manifest(removed, "data-deployment-s-joe")["spec"]["template"]["spec"]["initContainers"])
    print("PASS HTTP shares survive disabled S3; public-only and empty exports remove unused services")


if __name__ == "__main__":
    main()
