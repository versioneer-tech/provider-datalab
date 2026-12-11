# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check the managed boundaries for user-token exchange."""

from copy import deepcopy
import json

from render import arguments, environment, render
from keycloak_policy import verify_keycloak_policy


def main():
    args, env = arguments(), environment()
    env["data"].update({"packageR": {"enabled": False}, "registry": {"enabled": False}})
    env["data"]["volumes"] = {"storageClasses": {"allowed": ["standard"]}}
    source = {
        "apiVersion": "versioneer.at/v1", "kind": "Datalab",
        "metadata": {"name": "s-joe", "namespace": "workspace"},
        "spec": {"users": ["joe", "jane", "john"], "userOverrides": {"john": {"role": "admin"}},
                 "vclusters": {"vc0": {"groups": [{"name": "namespace-demo", "namespace": "demo", "role": "edit"}]},
                               "vc1": {}}},
    }
    initial = render(args, env, source, [])

    def params(resources, kind):
        return [body["spec"]["forProvider"] for body in resources.values() if body.get("kind") == kind]

    policy = params(initial, "ClientPolicyProfilePolicy")[0]
    scopes = next(item["configuration"]["scopes"] for item in policy["condition"]
                  if item["name"] == "client-scopes")
    assert scopes == '["s-joe:ws_access","s-joe:ws_admin"]'
    assert json.loads(scopes) == ["s-joe:ws_access", "s-joe:ws_admin"]
    print("PASS policy scopes use compact JSON and preserve human role restrictions")

    roles = {body["metadata"]["name"]: body["spec"]["forProvider"]["name"]
             for body in initial.values() if body.get("kind") == "Role"}

    def grants(resources, group):
        binding = next(item for item in params(resources, "Roles") if item["groupIdRef"]["name"] == group)
        assert binding["exhaustive"]
        return {roles[ref["name"]] for ref in binding["roleIdsRefs"]}

    profile_roles = {"vclusters_vc0_namespace-demo", "vclusters_vc0_cluster-admin", "vclusters_vc1_cluster-admin"}
    assert grants(initial, "s-joe") == {"ws_access", "ws_api", *profile_roles}
    assert grants(initial, "s-joe-admin") == {
        "ws_admin", "ws_api", "vclusters_vc0_namespace-demo",
        "vclusters_vc0_cluster-admin", "vclusters_vc1_cluster-admin",
    }
    memberships = {item["groupIdRef"]["name"]: item["members"] for item in params(initial, "Memberships")}
    assert memberships == {"s-joe": ["joe", "jane", "john"], "s-joe-admin": ["joe", "john"]}
    assert not params(initial, "Client")[0]["standardTokenExchangeEnabled"]
    def account_grants(resources):
        return {roles[item["roleRef"]["name"]] for item in params(resources, "ClientServiceAccountRole")}

    assert account_grants(initial) == {"ws_api", *profile_roles}
    assert not any("clientIdRef" in item for item in params(initial, "RoleMapper"))
    optional_scopes = set(params(initial, "ClientOptionalScopes")[0]["optionalScopes"])
    assert optional_scopes == {"offline_access", *["s-joe:" + role for role in {"ws_access", "ws_admin", "ws_api", *profile_roles}]}
    print("PASS members, administrators, and the service account have separate grants")

    configured_env = deepcopy(env)
    configured_env["data"]["iam"]["extraAudiences"] = ["test-service"]
    configured = render(args, configured_env, source, [])
    assert {item["config"]["included.client.audience"] for item in params(configured, "ProtocolMapper")
            if item["protocolMapper"] == "oidc-audience-mapper"} == {"s-joe", "test-service"}
    assert len(params(configured, "Client")) == 1
    added_mappers = set(configured) - set(initial)
    audience_removed = render(args, env, source, list(configured.values()))
    assert added_mappers and added_mappers.isdisjoint(audience_removed)
    assert {item["config"]["included.client.audience"] for item in params(audience_removed, "ProtocolMapper")
            if item["protocolMapper"] == "oidc-audience-mapper"} == {"s-joe"}
    print("PASS extra audiences can be added and removed")

    observed = deepcopy(list(initial.values()))
    for body in observed:
        body["status"] = {"conditions": [{"type": name, "status": "True"} for name in ("Ready", "Synced")]}
    reconciled = render(args, env, source, observed)
    assert params(reconciled, "Client")[0]["standardTokenExchangeEnabled"]
    other_usage = deepcopy(next(body for body in observed if body["kind"] == "Usage"))
    other_usage["metadata"]["name"] = "s-joe-vcluster-control-plane-usage"
    other_usage["metadata"]["annotations"]["crossplane.io/composition-resource-name"] = "vcluster-usage-vc0-control-plane"
    assert params(render(args, env, source, [*observed, other_usage]), "Client")[0]["standardTokenExchangeEnabled"]
    native_usage = deepcopy(observed)
    for body in native_usage:
        if body.get("kind") == "Usage":
            body["status"]["conditions"] = [{"type": "Ready", "status": "True"}]
    assert params(render(args, env, source, native_usage), "Client")[0]["standardTokenExchangeEnabled"]
    stale = deepcopy(next(body for body in observed if body["kind"] == "RoleMapper"))
    stale["spec"]["forProvider"].pop("clientScopeIdRef")
    stale["spec"]["forProvider"]["clientIdRef"] = {"name": "s-joe"}
    stale["metadata"]["annotations"]["crossplane.io/composition-resource-name"] = "keycloak-role-mapper-user-s-joe-ws-access"
    assert not params(render(args, env, source, [*observed, stale]), "Client")[0]["standardTokenExchangeEnabled"]
    old_mapper = deepcopy(next(body for body in observed if body.get("kind") == "ProtocolMapper"))
    old_mapper["metadata"]["annotations"]["crossplane.io/composition-resource-name"] = "keycloak-client-roles-s-joe"
    old_mapper["spec"]["forProvider"]["protocolMapper"] = "oidc-usermodel-client-role-mapper"
    assert not params(render(args, env, source, [*observed, old_mapper]), "Client")[0]["standardTokenExchangeEnabled"]
    pending = deepcopy(observed)
    next(body for body in pending if body["kind"] == "ClientPolicyProfilePolicy")["status"]["conditions"][0]["status"] = "False"
    assert not params(render(args, env, source, pending), "Client")[0]["standardTokenExchangeEnabled"]
    pending_usage = deepcopy(observed)
    next(body for body in pending_usage if body["kind"] == "Usage"
         and body["spec"]["by"]["kind"] == "ClientPolicyProfilePolicy")["status"]["conditions"][0]["status"] = "False"
    assert not params(render(args, env, source, pending_usage), "Client")[0]["standardTokenExchangeEnabled"]
    print("PASS exchange waits for reconciled restrictions and removal of old broad mappings")

    renamed = deepcopy(source)
    renamed["spec"]["vclusters"]["vc0"]["groups"][0]["name"] = "renamed"
    changed = render(args, env, renamed, observed)
    old_keys = {key for key, body in initial.items() if body["kind"] in {"ClientScope", "RoleMapper", "ProtocolMapper"}
                and "namespace-demo" in json.dumps(body)}
    assert old_keys and old_keys.isdisjoint(changed)
    common_scopes = {"s-joe:ws_access", "s-joe:ws_admin", "s-joe:ws_api", "offline_access"}
    assert set(params(changed, "ClientOptionalScopes")[0]["optionalScopes"]) == {
        *common_scopes, "s-joe:vclusters_vc0_renamed", "s-joe:vclusters_vc0_cluster-admin", "s-joe:vclusters_vc1_cluster-admin"}
    assert not params(changed, "Client")[0]["standardTokenExchangeEnabled"]
    empty = deepcopy(source)
    empty["spec"]["vclusters"] = {"vc1": {"groups": [{"name": "cluster-admin", "namespace": "*", "role": "cluster-admin"}]}}
    removed = render(args, env, empty, observed)
    assert set(params(removed, "ClientOptionalScopes")[0]["optionalScopes"]) == {*common_scopes, "s-joe:vclusters_vc1_cluster-admin"}
    assert old_keys.isdisjoint(removed)
    assert grants(removed, "s-joe") == {"ws_access", "ws_api", "vclusters_vc1_cluster-admin"}
    assert grants(removed, "s-joe-admin") == {"ws_admin", "ws_api", "vclusters_vc1_cluster-admin"}
    assert account_grants(removed) == {"ws_api", "vclusters_vc1_cluster-admin"}
    assert not any("namespace-demo" in json.dumps(item) for item in params(removed, "ClientServiceAccountRole"))
    print("PASS profile changes remove obsolete scopes and grants")
    scoped_env = deepcopy(env)
    scoped_env["data"]["packageR"]["enabled"] = True
    scoped_source = deepcopy(source)
    scoped_source["spec"]["s3"] = {"exports": {
        "project-a": {"source": {"bucket": "s-joe-bucket", "prefix": "project-a/"}},
    }}
    from keycloak_s3 import export_resources
    verify_keycloak_policy(render(args, scoped_env, scoped_source, []), export_resources=export_resources(args))


if __name__ == "__main__":
    main()
