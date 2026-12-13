# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check S3 export publication, OAuth scopes, and stable Pod configuration."""

from copy import deepcopy

from render import arguments, environment, load, manifest, ready_resources, render, requirements


def check_publication(args, source, required):
    first = render(args, required, source=source, include_composite=True)
    profiles = manifest(first, "data-s3-profiles-s-joe")["data"]
    assert "s-joe.s3.all.json" in profiles
    assert "s-joe.s3.vienna.json" in profiles
    assert "s-joe.s3.public.json" not in profiles
    assert "public=upstream:s-joe-bucket/public/" in profiles["public.conf"]
    assert "s3_vienna" in profiles["authorization.conf"]
    assert "ws_api" not in profiles["authorization.conf"]
    proxy = next(container for container in manifest(first, "data-s3-deployment-s-joe")["spec"]["template"]["spec"]["containers"]
                 if container["name"] == "oauth2-proxy")
    assert not any(arg.startswith(("--allowed-role=", "--allowed-group=")) for arg in proxy["args"])
    roles = {entry["spec"]["forProvider"]["name"] for entry in first.values() if entry["kind"] == "Role"}
    assert {"s3_all", "s3_vienna"} <= roles
    assert "s3_public" not in roles
    export_roles = {entry["metadata"]["name"] for entry in first.values()
                    if entry["kind"] == "Role" and entry["spec"]["forProvider"]["name"].startswith("s3_")}
    account_roles = {entry["spec"]["forProvider"]["roleRef"]["name"] for entry in first.values()
                     if entry["kind"] == "ClientServiceAccountRole"}
    assert export_roles <= account_roles
    grants = [entry for entry in first.values() if entry["kind"] == "Roles"]
    assert grants, "Datalab users and administrators must receive export roles"
    for entry in grants:
        assert export_roles <= {ref["name"] for ref in entry["spec"]["forProvider"]["roleIdsRefs"]}
    scopes = {entry["spec"]["forProvider"]["name"] for entry in first.values() if entry["kind"] == "ClientScope"}
    assert {"s-joe:s3_all", "s-joe:s3_vienna"} <= scopes
    published = first["composite"]["status"]["exports"]
    assert next(profile for profile in published if profile["name"] == "vienna")["s3"] == {
        "endpointUrl": "https://s-joe.lab.acme.com", "region": "eu-central-1",
        "signingId": "s-joe.s3.vienna", "bucket": "vienna", "ready": False,
    }
    observed = ready_resources(first)
    for _ in range(3):
        reconciled = render(args, required, source=source, observed=observed, include_composite=True)
        if all(profile["s3"]["ready"] for profile in reconciled["composite"]["status"]["exports"]):
            break
        observed = ready_resources(reconciled)
    profiles = reconciled["composite"]["status"]["exports"]
    assert {profile["name"]: profile["s3"]["ready"] for profile in profiles} == {"all": True, "public": True, "vienna": True}
    print("PASS S3 exports publish ready profiles, optional scopes, and user and service-account grants", flush=True)
    return first, observed, reconciled, export_roles


def check_profile_changes(args, source, first):
    changed = deepcopy(source)
    changed["spec"]["s3"]["exports"]["project-b"] = {"source": {"bucket": "s-joe-bucket", "prefix": "project-b/"}}
    second = render(args, environment(), source=changed)
    assert manifest(first, "data-s3-deployment-s-joe")["spec"]["template"] == manifest(
        second, "data-s3-deployment-s-joe")["spec"]["template"]
    assert "s-joe.s3.project-b.json" in manifest(second, "data-s3-profiles-s-joe")["data"]
    prefix_only = deepcopy(source)
    del prefix_only["spec"]["s3"]["exports"]["all"]
    selected = render(args, environment(), source=prefix_only)
    profiles = manifest(selected, "data-s3-profiles-s-joe")["data"]
    assert {name for name in profiles if name.endswith(".json")} == {"s-joe.s3.vienna.json"}
    assert not any(entry["kind"] == "Role" and entry["spec"]["forProvider"]["name"] == "s3_all"
                   for entry in selected.values())
    print("PASS adding exports keeps the S3 Pod template; removing the all profile keeps the other export", flush=True)


def check_removal(args, source, observed, reconciled, export_roles, required):
    for omitted in (False, True):
        empty = deepcopy(source)
        empty["status"] = deepcopy(reconciled["composite"]["status"])
        if omitted:
            del empty["spec"]["s3"]
        else:
            empty["spec"]["s3"]["exports"] = {}
        removed = render(args, required, source=empty, observed=observed, include_composite=True)
        assert not any(key.startswith("data-s3-") for key in removed)
        # Live tests wait for Usage protection to release the removed roles.
        unconfigured = render(args, required, source=empty, observed=[])
        assert not any(entry["kind"] == "Role" and entry["spec"]["forProvider"]["name"].startswith("s3_")
                       for entry in unconfigured.values())
        assert not any(entry["kind"] == "ClientScope" and ":s3_" in entry["spec"]["forProvider"]["name"]
                       for entry in removed.values())
        assert not any(entry["kind"] == "ClientServiceAccountRole"
                       and entry["spec"]["forProvider"]["roleRef"]["name"] in export_roles
                       for entry in removed.values())
        for entry in removed.values():
            if entry["kind"] == "Roles":
                assert export_roles.isdisjoint(ref["name"] for ref in entry["spec"]["forProvider"]["roleIdsRefs"])
        route = manifest(removed, "data-route-s-joe")
        assert all(backend["name"] != "data-s3" for rule in route["spec"]["rules"]
                   for backend in rule.get("backendRefs", []))
        assert manifest(removed, "data-deployment-s-joe")["metadata"]["name"] == "package-r"
        assert removed["composite"]["status"]["exports"] == []
        assert "s3" not in removed["composite"]["status"]
    print("PASS all requires an explicit source; empty or omitted exports remove S3 and preserve the browser")


def main():
    args = arguments()
    source = load("examples/base/001-lab.yaml")
    # Native Secrets stay available while composed readiness changes.
    required = requirements(environment(), "tests/observed/001-lab.yaml", source)
    first, observed, reconciled, export_roles = check_publication(args, source, required)
    check_profile_changes(args, source, first)
    check_removal(args, source, observed, reconciled, export_roles, required)


if __name__ == "__main__":
    main()
