# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check S3 export publication, OAuth scopes, and stable Pod configuration."""

from copy import deepcopy

from render import arguments, environment, load, manifest, render


def ready_resources(resources):
    observed = []
    for resource in resources.values():
        if resource.get("kind") == "Datalab":
            continue
        ready = deepcopy(resource)
        ready["status"] = {"conditions": [{"type": kind, "status": "True"} for kind in ("Ready", "Synced")]}
        if resource["kind"] == "Object":
            ready["status"]["atProvider"] = {"manifest": deepcopy(resource["spec"]["forProvider"]["manifest"])}
        observed.append(ready)
    return observed


def check_publication(args, source):
    first = render(args, environment(), source=source, include_composite=True)
    profiles = manifest(first, "data-s3-profiles-s-joe")["data"]
    assert "s-joe.s3.all.json" in profiles
    assert "s-joe.s3.vienna.json" in profiles
    assert "s3_vienna" in profiles["authorization.conf"]
    assert "ws_api" not in profiles["authorization.conf"]
    proxy = next(container for container in manifest(first, "data-s3-deployment-s-joe")["spec"]["template"]["spec"]["containers"]
                 if container["name"] == "oauth2-proxy")
    assert not any(arg.startswith(("--allowed-role=", "--allowed-group=")) for arg in proxy["args"])
    roles = {entry["spec"]["forProvider"]["name"] for entry in first.values() if entry["kind"] == "Role"}
    assert {"s3_all", "s3_vienna"} <= roles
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
    published = first["composite"]["status"]["s3"]
    assert published["endpoint"] == "https://s-joe.lab.acme.com"
    assert published["ready"] is False
    assert next(profile for profile in published["profiles"] if profile["name"] == "vienna") == {
        "name": "vienna", "role": "s3_vienna", "scope": "s-joe:s3_vienna",
        "accessKeyId": "s-joe.s3.vienna", "bucket": "vienna", "ready": False,
    }
    observed = ready_resources(first)
    reconciled = render(args, environment(), source=source, observed=observed, include_composite=True)
    profiles = reconciled["composite"]["status"]["s3"]["profiles"]
    assert {profile["name"]: profile["ready"] for profile in profiles} == {"all": True, "vienna": True}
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
    print("PASS adding exports keeps the Pod template; removing the all profile keeps the other export", flush=True)


def check_removal(args, source, observed, reconciled, export_roles):
    for omitted in (False, True):
        empty = deepcopy(source)
        empty["status"] = deepcopy(reconciled["composite"]["status"])
        if omitted:
            del empty["spec"]["s3"]
        else:
            empty["spec"]["s3"]["exports"] = {}
        removed = render(args, environment(), source=empty, observed=observed, include_composite=True)
        assert not any(key.startswith("data-s3-") for key in removed)
        # Live tests wait for Usage protection to release the removed roles.
        unconfigured = render(args, environment(), source=empty, observed=[])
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
        published = removed["composite"]["status"]["s3"]
        assert published["ready"] is False and published["profiles"] == [], published
    print("PASS all requires an explicit source; empty or omitted exports remove S3 and preserve the browser")


def main():
    args = arguments()
    source = load("examples/base/001-lab.yaml")
    first, observed, reconciled, export_roles = check_publication(args, source)
    check_profile_changes(args, source, first)
    check_removal(args, source, observed, reconciled, export_roles)


if __name__ == "__main__":
    main()
