# ADR-005: vCluster Access Profiles

> Written: 04.11.2026. Revised: 01.12.2026.

## Status

Accepted.

## Context

A Datalab can contain several virtual Kubernetes clusters. A user can need
access to one namespace without administration of that cluster or another
instance. A connection profile must identify the instance and default namespace.
The caller supplies a token with the required role.

## Decision

### Declare namespace profiles in the Datalab

```yaml
spec:
  vclusters:
    vc0:
      groups:
      - name: namespace-demo
        namespace: demo
        role: edit
```

The `role` field selects a Kubernetes ClusterRole such as `view`, `edit`, or
`admin`. It is separate from the generated Keycloak permission role. The
provider creates the namespace and RBAC binding and grants the profile to
Datalab members, administrators, and the workspace service account. Each also
receives the built-in `cluster-admin` profile for each instance. Every profile
has a separate optional scope; no profile role appears by default.

A separately named profile with `namespace: "*"` and `role: cluster-admin`
grants cluster administration to members as well as administrators. The
namespace example above uses `edit` to limit access to `demo`.

### Match roles and scope suffixes

For Datalab `s-joe`, the example uses these names:

| Field or use | Value |
| --- | --- |
| Keycloak role: `Role.spec.forProvider.name` | `vclusters_vc0_namespace-demo` |
| OAuth scope: `ClientScope.spec.forProvider.name` | `s-joe:vclusters_vc0_namespace-demo` |
| Kubernetes `Role.metadata.name` | `s-joe.vclusters.vc0.namespace-demo` |
| Kubernetes `ClientScope.metadata.name` | `s-joe.vclusters.vc0.namespace-demo.scope` |
| Connection profile | `vclusters.vc0.namespace-demo` |
| Connection Secret | `s-joe.vclusters.vc0.namespace-demo.connection` |

The permission role and scope use the same profile identifier. The scope adds
the Datalab name because client-scope names are shared within a Keycloak realm.
The dotted values identify Kubernetes objects and connections. The permission
role in Keycloak and tokens uses underscores. See the
[naming example in ADR-003](0003-token-exchange-for-downscoping.md#use-underscores-in-roles-and-scope-suffixes).
Long Kubernetes and connection names are shortened with a hash.

The role definition belongs to the existing Datalab client, `s-joe`.
[ADR-003](0003-token-exchange-for-downscoping.md) defines how exchange selects
the requested roles while preserving the user's identity and checking their
assignments. A scope request alone must not emit other assigned profile roles.
Exchange must reject the human `ws_access` and `ws_admin` scopes, including
requests that mix either with a profile scope. Explicit cluster-admin profile
scopes are permitted when the subject holds their roles.

### Report when a connection is ready

The connection reports the target instance, namespace, Kubernetes role,
and readiness. Its Secret contains a kubeconfig without a stored
user access token. The caller supplies a token with the selected role.

The virtual cluster's Kubernetes API validates the token and maps only that
instance's profile roles into Kubernetes groups. RBAC permits operations in
the configured namespace. Removing a profile removes its managed grants and binding. A
hibernated or resuming cluster does not report a ready connection.

## Consequences

- Profile permissions and request-scope suffixes match. Kubernetes objects and
  connections use dots between the same components.
- A namespace token must work in its namespace and fail for cluster-wide
  operations and other profiles.
- Validation must inspect issued tokens and test the virtual cluster's
  Kubernetes API. Rendered mapper configuration alone does not prove restricted
  access.

The [configuration guide](../how-to-guides/vcluster.md) describes workspace setup;
the [access guide](../how-to-guides/vcluster-access.md) describes client use.
