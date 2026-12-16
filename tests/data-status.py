# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check browser discovery without exports and readiness during configuration changes."""

from copy import deepcopy
import base64

from render import arguments, environment, load, ready_resources, render, requirements


def main():
    args = arguments()
    source = load("examples/base/002-lab.yaml")
    env = environment()
    native = requirements(env, "tests/observed/002-lab.yaml", source)
    native.append({"apiVersion": "v1", "kind": "Secret", "type": "Opaque",
                   "metadata": {"name": "s-jim-oauth-client", "namespace": "default"},
                   "data": {"clientSecret": base64.b64encode(b"test-oauth-client-secret").decode()}})
    first = render(args, env, source, "tests/observed/002-lab.yaml", include_composite=True,
                   required_resources=native)
    expected = {"enabled": True, "ready": False, "readOnly": False,
                "url": "https://s-jim.lab.acme.com/"}
    assert first["composite"]["status"]["data"] == expected
    assert first["composite"]["status"]["exports"] == []
    observed = ready_resources(first)
    for _ in range(4):
        native = requirements(native, observed, source)
        current = render(args, env, source, observed, include_composite=True, required_resources=native)
        if current["composite"]["status"]["data"]["ready"]:
            break
        observed = ready_resources(current)
    assert current["composite"]["status"]["data"] == {**expected, "ready": True}
    observed = ready_resources(current)
    # Explicit required resources supply the environment used by each render.
    native[0] = env
    print("PASS browser discovery and observed readiness without exports", flush=True)

    for key in ("data-deployment-s-jim", "data-service-s-jim", "data-route-s-jim",
                "runtime-storage-secret-s-jim", "keycloak-mapper-s-jim"):
        pending = deepcopy(observed)
        next(item for item in pending if item["metadata"]["annotations"][
            "crossplane.io/composition-resource-name"] == key)["status"]["conditions"] = []
        result = render(args, env, source, pending, include_composite=True, required_resources=native)
        assert not result["composite"]["status"]["data"]["ready"], key
    missing = [item for item in native if not (item.get("kind") == "Secret"
               and item["metadata"].get("name") == "s-jim-storage")]
    result = render(args, env, source, observed, include_composite=True, required_resources=missing)
    assert result["composite"]["status"]["data"] == expected
    print("PASS missing browser dependencies and storage cannot retain readiness", flush=True)

    env["data"]["packageR"] = {"readOnlyMount": True}
    result = render(args, env, source, observed, include_composite=True, required_resources=native)
    assert result["composite"]["status"]["data"] == {**expected, "readOnly": True}
    env["data"]["ingress"]["domain"] = "browser.example.test"
    result = render(args, env, source, observed, include_composite=True, required_resources=native)
    assert result["composite"]["status"]["data"] == {
        **expected, "readOnly": True, "url": "https://s-jim.browser.example.test/"}
    print("PASS changed browser mode and address invalidate previous readiness", flush=True)

    env["data"]["httpRoute"].update(enabled=False, enableS3=False)
    env["data"]["ingress"].update(enabled=True, **{"class": "test-ingress", "secret": "wildcard-tls"})
    result = render(args, env, source, observed, include_composite=True, required_resources=native)
    assert result["composite"]["status"]["data"]["url"] == "https://s-jim.browser.example.test/"
    env["data"]["ingress"]["enabled"] = False
    result = render(args, env, source, observed, include_composite=True, required_resources=native)
    internal = {"enabled": True, "ready": False, "readOnly": True}
    assert result["composite"]["status"]["data"] == internal
    result = render(args, env, source, ready_resources(result), include_composite=True, required_resources=native)
    assert result["composite"]["status"]["data"] == {**internal, "ready": True}
    env["data"]["packageR"]["enabled"] = False
    result = render(args, env, source, observed, include_composite=True, required_resources=native)
    assert result["composite"]["status"]["data"] == {**internal, "enabled": False}
    print("PASS Ingress discovery, internal readiness, and disabled browser status", flush=True)


if __name__ == "__main__":
    main()
