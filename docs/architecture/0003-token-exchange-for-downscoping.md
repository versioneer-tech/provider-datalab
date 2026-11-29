# ADR-003: Token Exchange for Downscoping

> Written: 04.11.2026. Revised: 29.11.2026.

## Status

Accepted.

The provider implements the selector configuration below.

## Context

The simple pattern is to use a service account with `ws_api`. Each Datalab has
a Keycloak client with the same name and its own service account. This is enough
for services that accept `ws_api`. That role does not give access to a virtual
cluster. Some tasks need more permissions, such as writing data in one virtual
namespace. For those tasks, we let a user
delegate part of their access through token exchange. The request selects an
OAuth scope, and the new token keeps the user's identity with fewer roles.

Device and standard flows inherit the realm's access-token lifespan. Device
login requests offline access, so the helper can refresh these short-lived
tokens for up to 30 days, subject to the realm's offline-session limits.
Exchanged access tokens inherit the same realm lifespan and have no refresh
token in the current setup. Options for longer delegated access are discussed
in [ADR-004](0004-token-lifetime-for-delegated-access.md).

A broad client-role mapper can emit user-held roles that the request did not
select, even with Full Scope Allowed off. The provider must select the roles
written to the token.

### Separate role definitions from role assignments

Consider a Datalab named `s-joe`, with two virtual clusters and these roles defined
under its Keycloak client:

```text
s-joe
  ws_api
  ws_access
  ws_admin
  vclusters_vc0_cluster-admin
  vclusters_vc0_namespace-demo
  vclusters_vc1_cluster-admin
  vclusters_vc1_namespace-other
```

This list defines the roles that belong to the client. Role assignments say
who holds them. In this example, with no S3 exports, the service account holds
only `ws_api`. Joe, a Datalab administrator, holds all seven through the users and administrator
groups. A regular member holds `ws_access`, `ws_api`, and the two additional
namespace roles, without the built-in administrator roles.

In a client-credentials request, the service account is the token's subject.
In a user-token exchange, Joe is the subject. The Datalab client authenticates
the exchange request, but its service account's role list does not limit Joe's
roles.

### The broad role mapper breaks downscoping

Suppose Joe asks a service to write data in namespace `demo` of `vc0`. The
service exchanges his access token with these parameters and the existing
Datalab client credentials:

```text
grant_type=urn:ietf:params:oauth:grant-type:token-exchange
subject_token=<Joe's access token>
scope=s-joe:vclusters_vc0_namespace-demo
audience=s-joe
```

The intended result contains `ws_api` and `vclusters_vc0_namespace-demo`.

Keycloak includes roles that the subject holds under the requesting client,
even when Full Scope Allowed is off. A broad Client Roles mapper then writes
all of those roles into `resource_access.s-joe.roles`. In this example, that
means all seven roles above, including administration of both virtual clusters.
The optional namespace scope does not filter them out.

Joe has not gained a new permission. The service that receives his exchanged
token has received more access than this task needs. It can use his virtual
cluster administrator roles even though the request selected one namespace.
Keeping `ws_api` is expected; keeping those unrequested roles defeats the
purpose of the exchange.

This behavior comes from Keycloak's
[role selection](https://github.com/keycloak/keycloak/blob/26.8.2/services/src/main/java/org/keycloak/protocol/oidc/TokenManager.java#L532).

## Decision

### Select the emitted roles explicitly

The Datalab client uses `basic`, `profile`, and `email` as identity-only
default scopes. Each additional vcluster profile has an optional scope, so the
caller must request it explicitly.

Each profile scope uses Keycloak's built-in Role Name mapper to select its one
role, but only when the user holds that role. A dedicated mapper selects
`ws_api` under the same rule. These mappers put the selected roles into a
temporary role set for the current request. A built-in Realm Roles mapper writes
that set into `resource_access.<datalab>.roles`. This creates no stored realm
roles or new user assignments. It needs no script or custom Keycloak plugin.

The role definitions, assignments, and exchange credentials stay under the
existing `s-joe` client.

### Provider-managed Keycloak configuration

The [Keycloak composition step](https://github.com/versioneer-tech/provider-datalab/blob/main/composition/steps/update-keycloak-objects.py)
creates these resources for the namespace example:

| Resource | Configuration |
| --- | --- |
| `Client` | Client ID `s-joe`; `fullScopeAllowed: false`. |
| `ClientDefaultScopes` | Identity-only `basic`, `profile`, and `email`. |
| `ClientOptionalScopes` | `offline_access`, `s-joe:interactive`, and each configured profile scope. |
| `Role` | Role value `vclusters_vc0_namespace-demo`, owned by client `s-joe`. |
| `Roles` | Assign the profile role to the Datalab member and administrator groups. |
| `ClientScope` | Scope name `s-joe:vclusters_vc0_namespace-demo`. |
| `RoleMapper` | Map that scope to the profile role by resource reference. |
| `ProtocolMapper` on the profile scope | Select the held profile role with the Role Name mapper. |
| `ProtocolMapper` on the client | Write the selected temporary roles with the Realm Roles mapper. |

The profile selector has these `spec.forProvider` fields:

```yaml
clientScopeIdRef:
  name: s-joe.vclusters.vc0.namespace-demo.scope
protocol: openid-connect
protocolMapper: oidc-role-name-mapper
name: selected-vclusters_vc0_namespace-demo
config:
  role: s-joe.vclusters_vc0_namespace-demo
  new.role.name: vclusters_vc0_namespace-demo
```

The `config.role` value uses `<client-id>.<permission-role>`: the single dot
separates client `s-joe` from role `vclusters_vc0_namespace-demo`.
The `clientScopeIdRef.name` value refers to a Kubernetes object's name.
The mapper checks the current user's resolved roles. If the user holds the role, it moves
it into the temporary realm-role set. The scope controls whether this mapper
runs. Other client roles stay outside the final claim.

A separate selector on the client selects held `ws_api`. It uses
`role: s-joe.ws_api` and `new.role.name: ws_api`. A client role-scope mapping
also includes `ws_api`. The final mapper on the client has these fields:

```yaml
clientIdRef:
  name: s-joe
protocol: openid-connect
protocolMapper: oidc-usermodel-realm-role-mapper
name: workspace-selected-roles
config:
  claim.name: resource_access.s-joe.roles
  jsonType.label: String
  multivalued: 'true'
  access.token.claim: 'true'
  id.token.claim: 'false'
  introspection.token.claim: 'true'
  userinfo.token.claim: 'false'
```

There is no broad Client Roles mapper on the Datalab client. Adding one would
emit the other assigned client roles and defeat this selection.

Joe's namespace request then produces:

```yaml
sub: <Joe's user ID>
aud: [s-joe]
resource_access:
  s-joe:
    roles:
    - ws_api
    - vclusters_vc0_namespace-demo
```

The token cannot carry Joe's administrator roles or the other namespace profile
unless the selected scopes permit them. A user without the requested profile
role receives no such role; the service must check the result before using it.
A hardcoded claim would not make that check against the user's assignments.

The same selectors handle S3 exports. For example, scope `s-joe:s3_project-a`
selects held role `s3_project-a`, so the token contains only that role and
`ws_api`. The [real Keycloak test](https://github.com/versioneer-tech/provider-datalab/blob/main/tests/keycloak_policy.py) checks the
exact role sets for vCluster and S3 exchanges, the user's identity, refresh,
and rejection of interactive and mixed exchange scopes.

### Use underscores in roles and scope suffixes

A profile's permission role and request-scope suffix are identical. The scope
adds the Datalab name because client-scope names are shared within the realm.
The Kubernetes objects that manage those roles have separate names:

| Profile | Keycloak permission role | OAuth request scope | Kubernetes `Role.metadata.name` |
| --- | --- | --- | --- |
| vCluster namespace | `vclusters_vc0_namespace-demo` | `s-joe:vclusters_vc0_namespace-demo` | `s-joe.vclusters.vc0.namespace-demo` |
| S3 export | `s3_project-a` | `s-joe:s3_project-a` | `s-joe.s3.project-a` |

For example, this fragment of the S3 Role resource shows both names:

```yaml
kind: Role
metadata:
  name: s-joe.s3.project-a
spec:
  forProvider:
    name: s3_project-a
    clientIdRef:
      name: s-joe
```

`spec.forProvider.name` is the role created in Keycloak and emitted in tokens.
`metadata.name` identifies the Kubernetes object used to manage it.

The [vCluster profile](0005-vcluster-access-profiles.md) and
[explicit S3 export](0006-explicit-s3-exports.md) decisions define their sources
and connection names. An S3 role identifies the export name; its bucket and
prefix stay in `spec.s3.exports`.

Keycloak permits dotted client-role names, but the Role Name mapper calls
[`parseRole`](https://github.com/keycloak/keycloak/blob/26.8.2/server-spi-private/src/main/java/org/keycloak/models/utils/KeycloakModelUtils.java#L1092)
for both its source and destination. That function splits at the last dot.
It parses `s-joe.vclusters.vc0.namespace-demo` as client
`s-joe.vclusters.vc0` and role `namespace-demo`. It does not select the dotted
role under `s-joe`. Dots in the destination also change the target role set.

Underscore role values preserve these stock selectors and one Datalab client.
Scopes use the same suffix for a direct relation to the permission role.
Dots in Kubernetes object names do not affect role selection.

### Keep interactive roles out of exchanged tokens

The separate optional `s-joe:interactive` scope supplies Datalab and built-in
administrator roles for direct browser login. A client policy rejects this
scope during token exchange, including requests that mix it with a namespace
scope. Otherwise, a caller could request it and defeat the restriction.

### Enable exchange only after its controls are ready

Each Datalab client enables exchange automatically after its scopes, mappers,
and policy are ready. There is no platform opt-in setting.

Keycloak 26.8.1 or later is required. Default identity scopes must contain no
role grants or role mappers.

### Use the virtual API for workload access

Workload clients authenticate to the virtual Kubernetes API with the existing
Keycloak token and configured vcluster role. Kubernetes RBAC authorizes
resource operations, Pod discovery, and `pods/portforward`. A namespace-profile
token can forward ports where its role permits; it does not need `ws_access`.
A `ws_api`-only service account cannot access the virtual cluster.

Application owners install their controllers and define their runtime access.
Keep application credentials separate from the Data and S3 proxy Secrets.
Port forwarding authenticates the API connection; direct Pod traffic needs the
application's own controls when required. The shared network boundary is
described in [ADR-001](0001-use-the-datalab-crd-as-the-workspace-contract.md#use-datalab-for-team-resources).

## Consequences

- A service can receive a token for one configured profile while the user keeps
  their wider Datalab permissions. The user's identity stays in the token.
- The platform must provide identity-only default scopes. A service account
  with `ws_api` alone cannot access a virtual cluster.
- Render tests check configuration. Live tests must inspect issued user tokens
  and use them against the virtual API. Namespace access must work, cluster
  access must fail, unassigned roles must stay absent, and exchange with the
  interactive scope must fail.
- Selecting a kubeconfig profile alone does not reduce a token's permissions.
