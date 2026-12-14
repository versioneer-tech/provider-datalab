# ADR-003: Token Exchange for Downscoping

> Written: 04.11.2026. Revised: 12.12.2026.

## Status

Accepted.

The provider implements the selector configuration below.

## Context

Here, downscoping means issuing a token with fewer selected roles for a task.
Selection uses the subject's current assignments; it is not limited to roles
in the input token. A service performing exchange must enforce which profiles
the caller may request through that service.

The simple pattern is to use a service account with `ws_api`. Each Datalab has
a Keycloak client with the same name and its own service account. This is enough
for services that accept `ws_api`. That role does not give access to a virtual
cluster. Some tasks need more permissions, such as writing data in one virtual
namespace. For those tasks, we let a user
delegate part of their access through token exchange. The request selects an
OAuth scope, and the new token keeps the user's identity with only the
selected assigned roles.

Device and standard flows inherit the realm's access-token lifespan. Device
login requests offline access, so the helper can refresh these short-lived
tokens for up to 30 days, subject to the realm's offline-session limits.
Exchanged access tokens have no refresh token in the current setup. From
Keycloak 26.8.2, their lifetime is also limited by the source token unless the
requesting client permits a later expiry. Options for longer delegated access
are discussed in [ADR-004](0004-token-lifetime-for-delegated-access.md).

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
`ws_api` and all four vcluster profiles. Joe, a Datalab administrator, holds
all seven through the users and administrator groups. A regular member holds
all except `ws_admin`. Role grants permit requests; no workspace permission
role appears in an unscoped token.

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

The intended result contains only `vclusters_vc0_namespace-demo`.

Keycloak includes roles that the subject holds under the requesting client,
even when Full Scope Allowed is off. A broad Client Roles mapper then writes
all of those roles into `resource_access.s-joe.roles`. In this example, that
means all seven roles above, including administration of both virtual clusters.
The optional namespace scope does not filter them out.

Joe has not gained a new permission. The service that receives his exchanged
token has received more access than this task needs. It can use his virtual
cluster administrator roles even though the request selected one namespace.
Any unrequested workspace role, including `ws_api`, gives the receiver more
permission than this request needs.

This behavior comes from Keycloak's
[role selection](https://github.com/keycloak/keycloak/blob/26.8.2/services/src/main/java/org/keycloak/protocol/oidc/TokenManager.java#L532).

## Decision

### Select the emitted roles explicitly

The Datalab client uses `basic`, `profile`, and `email` as identity-only
default scopes. Every workspace permission role has its own optional scope,
including `ws_api`, the human roles, each vcluster profile, and each S3 export.
The caller must request each permission explicitly.

Each profile scope uses Keycloak's built-in Role Name mapper to select its one
role, but only when the subject holds that role. The optional `ws_api` scope
uses the same selector rule. These mappers put the selected roles into a
temporary role set for the current request. A built-in Realm Roles mapper writes
that set into `resource_access.<datalab>.roles`. This creates no stored realm
roles or new user assignments. It needs no script or custom Keycloak plugin.

A client Role Name mapper keeps the realm's `offline_access` role out of that
temporary set. Offline login and refresh must not add it to workspace roles.

The role definitions, assignments, and exchange credentials stay under the
existing `s-joe` client.

### Provider-managed Keycloak configuration

The [Keycloak composition step](https://github.com/versioneer-tech/provider-datalab/blob/main/composition/steps/update-keycloak-objects.py)
creates these resources for the namespace example:

| Resource | Configuration |
| --- | --- |
| `Client` | Client ID `s-joe`; `fullScopeAllowed: false`. |
| `ClientDefaultScopes` | Identity-only `basic`, `profile`, and `email`. |
| `ClientOptionalScopes` | `offline_access` and each workspace permission scope, including built-in cluster-admin. |
| `Role` | Role value `vclusters_vc0_namespace-demo`, owned by client `s-joe`. |
| `Roles` | Assign the profile role to both human groups; `ClientServiceAccountRole` grants it to the service account. |
| `ClientScope` | Scope name `s-joe:vclusters_vc0_namespace-demo`. |
| `RoleMapper` | Map that scope to the profile role by resource reference. |
| `ProtocolMapper` on the profile scope | Select the held profile role with the Role Name mapper. |
| `ProtocolMapper` on the client | Write the selected temporary roles with the Realm Roles mapper. |
| Offline Role Name mapper on the client | Keep `offline_access` out of the workspace role claim. |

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

A selector on optional scope `s-joe:ws_api` selects held `ws_api`. It uses
`role: s-joe.ws_api` and `new.role.name: ws_api`. Its role-scope mapping also
belongs to that optional scope. Neither mapping runs automatically on the
client. The final claim mapper stays on the client and has these fields:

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
    - vclusters_vc0_namespace-demo
```

The token cannot carry Joe's administrator roles or the other namespace profile
unless the selected scopes permit them. A user without the requested profile
role receives no such role; the service must check the result before using it.
A hardcoded claim would not make that check against the user's assignments.

The same selectors handle S3 exports. For example, scope `s-joe:s3_project-a`
selects held role `s3_project-a`, so the token contains only that permission
role. The [real Keycloak test](https://github.com/versioneer-tech/provider-datalab/blob/main/tests/keycloak_policy.py) checks the
exact role sets for vCluster and S3 exchanges, the user's identity, refresh,
and rejection of human workspace scopes during exchange.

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

### Separate human workspace roles from profile access

Optional `s-joe:ws_access` and `s-joe:ws_admin` scopes select the human
workspace roles for direct login. A client policy rejects either scope during
token exchange, including mixed requests. Built-in cluster-admin has a separate
profile scope and is permitted during exchange when its role is assigned.
The service account receives no human workspace grants.

### Select from current assignments

Keycloak selects requested roles from the subject's current assignments.
A cluster-admin-only input token can exchange for a namespace profile when its
subject also holds that namespace role. The reverse can select cluster-admin
when the subject holds that grant. The provider does not add a strict
input-token role or scope subset policy or infer a permission hierarchy.
Services that request exchange must retain their own caller authorization
checks. Consumers must reject missing requested roles and unexpected roles.
Client credentials always use the service account's grants and identity.

### Enable exchange only after its controls are ready

Each Datalab client enables exchange automatically after its scopes, mappers,
and policy are ready. There is no platform opt-in setting.

Keycloak 26.8.1 or later is required. Default identity scopes must contain no
role grants or role mappers.

<a id="use-the-virtual-api-for-workload-access"></a>

### Use the virtual cluster's Kubernetes API for workload access

Workload clients authenticate to the virtual cluster's Kubernetes API with the
existing Keycloak token and configured vcluster role. Kubernetes RBAC authorizes
resource operations, Pod discovery, and `pods/portforward`. A namespace-profile
token can forward ports where its role permits; it does not need `ws_access`.
A `ws_api`-only service account cannot access the virtual cluster.

Application owners install their controllers and define their runtime access.
Keep application credentials separate from the data browser and S3 proxy Secrets.
Port forwarding authenticates the API connection; direct Pod traffic needs the
application's own controls when required. The shared network boundary is
described in [ADR-001](0001-use-the-datalab-crd-as-the-workspace-contract.md#use-datalab-for-team-resources).

## Consequences

- A service can receive a token for one configured profile while the user keeps
  their wider Datalab permissions. The user's identity stays in the token.
- The platform must provide identity-only default scopes. A service account
  with `ws_api` alone cannot access a virtual cluster.
- Render tests check configuration. Live tests must inspect issued user tokens
  and use them against the virtual cluster's Kubernetes API. Namespace access
  must work, cluster access must fail, unassigned roles must stay absent, and
  exchange with the `ws_access` or `ws_admin` scope must fail.
