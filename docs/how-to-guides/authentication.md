# Authentication

Each Datalab has one confidential Keycloak client with the same name. For
example, the Datalab `s-joe` has a client named `s-joe` and its own service account.
Use that client for browser login, CLI device login, machine access, and
user-token exchange. A user login represents the person who signs in.
Client credentials represent the Datalab service account. Token exchange
keeps the user's identity and selects from that user's assigned roles.

Configure the
[identity prerequisites](https://github.com/versioneer-tech/provider-datalab/blob/main/SECURITY.md#identity-prerequisites).

Choose the flow for your task:

| Task | Instructions |
| --- | --- |
| Sign in to the data browser | Open the published data browser address and follow its sign-in page. |
| Use kubectl as yourself | [Virtual cluster device login](vcluster-access.md#human-access) |
| Give another caller a limited user token | [User-token exchange](#user-token-exchange), then [delegated access](vcluster-access.md#delegated-access) |
| Connect an automated workload | [Machine access](vcluster-access.md#machine-access) |
| Read a protected HTTP share or catalog | [HTTP export shares](s3-exports.md#read-a-protected-share) |
| Read an S3 export | [S3 client access](s3-exports.md#read-an-export) |

## Groups and roles

Users in `spec.users` must exist in the configured realm. The first user and
users with `userOverrides.<user>.role: admin` belong to the administrator group.
All listed users belong to the Datalab users group.

`ws_access` identifies workspace membership; `ws_admin` identifies workspace
administration. `ws_api` permits service credential access through the
[Workspace API in workspace-r](https://github.com/versioneer-tech/workspace-r/).
That API is a separate platform component; Provider Datalab does not install it.
Configure its audience only when integrating it into your platform.

Virtual API and private export access use their own profile roles. `ws_admin` alone does
not authorize a virtual API. Ordinary Datalab members also hold its configured
virtual cluster profiles. `ws_api` grants neither virtual API nor private export access.

| Managed group or account | Assigned Datalab client roles |
| --- | --- |
| `<datalab>` | `ws_access`, `ws_api`, every vcluster profile including built-in cluster-admin, and private exports |
| `<datalab>-admin` | `ws_admin`, `ws_api`, every vcluster profile including built-in cluster-admin, and private exports |
| Datalab service account | `ws_api`, every vcluster profile including built-in cluster-admin, and private exports; no human workspace roles |

Administrators also inherit the users group's grants. The provider replaces
managed group grants on each reconciliation. Profile removal or rename removes
its managed group and service-account grants. Direct user assignments are unchanged.

`spec.vclusters.<instance>.groups` defines additional vcluster profiles. Each
instance also has a built-in `cluster-admin` profile, including when `groups`
is empty. Virtual cluster roles use `vclusters_<instance>_<group>`.
Private exports use `s3_<export>` for both HTTP and S3 reads. Public exports
need no role or permission scope.

## OAuth scopes and direct login

A role assignment says which permission an identity may request. An optional
OAuth scope selects which assigned permission appears in a token. Requesting
a scope does not grant a role the identity does not hold. A request without
permission scopes produces no workspace permission roles.
The `aud` claim identifies the intended services.
The provider writes the selected roles under
`resource_access.<datalab>.roles`. Default identity
scopes are `basic`, `profile`, and `email`; see the
[identity requirements](https://github.com/versioneer-tech/provider-datalab/blob/main/SECURITY.md#identity-prerequisites).
For the mapper design and an example, see
[Token exchange for downscoping](../architecture/0003-token-exchange-for-downscoping.md).

| Optional OAuth scope | Permitted roles |
| --- | --- |
| `<datalab>:ws_access` | `ws_access`; direct human login only |
| `<datalab>:ws_admin` | `ws_admin`; direct human login only |
| `<datalab>:ws_api` | `ws_api` |
| `<datalab>:vclusters_<instance>_<group>` | Exactly `vclusters_<instance>_<group>`, including built-in cluster-admin |
| `<datalab>:s3_<export>` | Exactly `s3_<export>` for a configured private export, including `all` |

Scopes permit only roles that the subject holds. They are never realm-default
scopes. Each profile scope uses its permission role as the suffix after
`<datalab>:`. Bare role names are not generated OAuth scopes.

Roles in tokens use underscores. Dotted Kubernetes object names identify the
resources that manage those roles; see the
[field-by-field naming example](../architecture/0003-token-exchange-for-downscoping.md#use-underscores-in-roles-and-scope-suffixes).

Request the private export's scope for the selected HTTP or S3 view;
`ws_api` is not needed. See [S3 exports](s3-exports.md).

A direct authorization-code request to `s-joe` can use these parameters:

```text
client_id=s-joe
response_type=code
redirect_uri=http://localhost:8080/callback
scope=openid profile email s-joe:ws_access s-joe:vclusters_vc0_namespace-demo
```

Add `http://localhost:8080/callback` to `EnvironmentConfig.data.iam.redirectURIs`
for this example. Set `iam.webOrigins` only for additional browser origins.
The data browser's callback is included by default.

For a namespace-only direct login, request only the namespace permission
scope and the required identity scopes. Follow the
[login client requirements](https://github.com/versioneer-tech/provider-datalab/blob/main/SECURITY.md#login-clients)
when implementing the flow.

You can also use a separate login client in the same realm. Its scope mappings
control the roles in its tokens. Configure the Datalab audience on that client
before exchanging its tokens. Exchange selects from the subject's current
assignments; the selected role need not appear in the input token.

### S3 exports through another login client

With a separate login client such as `eoapi`, request `s3_exports` to include
your private export roles across configured Datalabs. The same token can
authorize HTTP and S3 reads:

```text
client_id=eoapi
scope=openid s3_exports
```

The provider maps only declared private export roles. You must already hold each
role, directly or through groups or composites. The token keeps roles under
their Datalab client and adds the matching audiences:

```json
{
  "aud": ["s-joe", "s-jim"],
  "resource_access": {
    "s-joe": {"roles": ["s3_shared"]},
    "s-jim": {"roles": ["s3_imagery"]}
  }
}
```

This scope supplies its own role and audience mappers; requesting `roles`
is unnecessary. Other effective scopes can add roles and audiences. See
[setup and client requirements](https://github.com/versioneer-tech/provider-datalab/blob/main/SECURITY.md#shared-s3-export-scope).

### CLI device login

The provider enables Device Authorization Grant on the existing confidential
client. The built-in `cluster-admin` kubeconfig helper uses this flow with
`openid offline_access <datalab>:vclusters_<instance>_cluster-admin`. No localhost callback is needed.

The resulting access token represents the user who signs in. Only that user's
assigned roles can appear. The helper does not use `grant_type=client_credentials`. That separate grant
represents the service account, which holds every configured vcluster profile.
Anyone who holds the client secret can request those service-account roles.

See [human access](vcluster-access.md#human-access) for login commands, credential
files, and token cache behavior. Additional profiles use a caller-supplied
access token and do not start login.

### Login lifetime

Keycloak sets these lifetimes; the helper uses the issued expiry values.

| Lifetime | Setting |
| --- | --- |
| Time to approve a device code | Realm `oauth2DeviceCodeLifespan` |
| Access token validity | Inherited realm Access Token Lifespan |
| CLI offline session validity | Offline Session Idle/Max and Client Offline Session Idle/Max |

The device helper can refresh tokens for up to 30 days, subject to realm
limits. See [human login lifetime](vcluster-access.md#human-login-lifetime) for cache
and revocation details. Exchanged tokens have no refresh token. From Keycloak
26.8.2, their expiry is also capped at the source token's expiry unless the
requesting client permits a longer lifetime. See
[ADR-004](../architecture/0004-token-lifetime-for-delegated-access.md).

## User-token exchange

Each Datalab client enables exchange automatically after its scopes, mappers,
and policy are ready. No extra setting is required.

Token exchange uses the Datalab client credentials and the caller's access
token. The result is limited by the caller's roles. Exchange rejects the
`<datalab>:ws_access` and `<datalab>:ws_admin` scopes, including requests that
combine either with profile scopes. Direct human login can still use them.

Exchange selects roles from the subject's current assignments. It does not
require those roles in the input token. A service performing exchange must
check which profiles the caller may request through that service, then check
the returned token for the requested roles and absence of unexpected permissions.

Read `token_endpoint` from `<issuerURL>/.well-known/openid-configuration`.
Post this URL-encoded form to that endpoint, using the client secret supplied
by the platform. For the example issuer, the endpoint is
`https://identity.acme.com/realms/acme/protocol/openid-connect/token`:

```text
client_id=s-joe
client_secret=<Datalab client secret>
grant_type=urn:ietf:params:oauth:grant-type:token-exchange
subject_token=<caller access token>
subject_token_type=urn:ietf:params:oauth:token-type:access_token
requested_token_type=urn:ietf:params:oauth:token-type:access_token
scope=s-joe:vclusters_vc0_namespace-demo
audience=s-joe
```

The caller token must contain `s-joe` in `aud`, unless it was issued to
`s-joe` itself. Keycloak uses this check to confirm that the token was intended
for the Datalab client. The Datalab audience is always available in tokens
issued by that client. The `audience` parameter filters available audiences;
it does not add missing mappings.

For an eligible caller, the required authorization claims are:

```yaml
iss: https://identity.acme.com/realms/acme
sub: <same user subject as the caller token>
aud: [s-joe]
resource_access:
  s-joe:
    roles: [vclusters_vc0_namespace-demo]
```

This applies to both members and administrators selecting the profile. The
result must omit `ws_access`, `ws_admin`, built-in cluster-admin, unrequested
profiles, and roles for other Datalabs. Identity claims can remain.

To use tokens issued by the Datalab client with another service, add that service's
required audience to `EnvironmentConfig.data.iam.extraAudiences`. For
[workspace-r](https://github.com/versioneer-tech/workspace-r/), use its configured
`AUTH_AUDIENCE`, which defaults to `workspace-api`:

```yaml
iam:
  extraAudiences:
  - workspace-api
```

To use the exchanged token with both the Datalab and workspace-r, retain both
audiences.
If the exchange request filters audiences, include both `audience=s-joe` and
`audience=workspace-api`. Use the configured API audience if it differs from
the default. Removing the setting removes its managed audience mapper. For
tokens issued by a separate login client, configure the Datalab audience on
that client.

Keycloak checks the user's role grants before applying an optional profile
scope. A user without the role can receive a successful response with that
scope and role omitted. Consumers must reject a result missing a requested
role. See
[Keycloak scope permissions](https://www.keycloak.org/docs/latest/server_admin/index.html#client-scopes-permissions).

Reconciliation removes a deleted or renamed profile's optional association,
role scope mapping, Client Scope, and managed group grants. Instance deletion
removes its profiles too. Already-issued JWTs can retain their claims until
expiry. Downloading a kubeconfig profile neither grants permissions nor
reduces a supplied token's permissions. For delegated access, exchange the
token first, then give the recipient the profile and returned access token.
The additional profile helper reads that token from a file and needs no client
secret. The virtual API still checks the realm issuer, Datalab audience,
signature, validity, and configured Datalab roles.
Its username is `sub`; groups are `datalab:<datalab>:<role>`. Virtual
RoleBinding and ClusterRoleBinding rules apply.

### Role selection scenarios

Administrators and regular members hold the same profile grants. Their human
workspace roles differ: administrators also hold `ws_admin`. The service
account holds profile and API grants, with neither human workspace role.

| Identity and flow | Permission scopes requested | Workspace roles in the result |
| --- | --- | --- |
| Administrator or member, token exchange | `<datalab>:vclusters_vc0_namespace-demo` | `vclusters_vc0_namespace-demo` |
| Administrator or member, token exchange | `<datalab>:s3_project-a` | `s3_project-a` |
| Any assigned identity, direct request or exchange | `<datalab>:ws_api` | `ws_api` |
| Service account, client credentials | `<datalab>:vclusters_vc0_cluster-admin` | `vclusters_vc0_cluster-admin` |
| Service account, client credentials | Namespace and export scopes | Only the two selected profile roles |
| Any identity, request without permission scopes | None | None |
| Regular member or service account, direct request | `<datalab>:ws_admin` | None |
| Administrator, direct human login | `<datalab>:ws_admin` | `ws_admin` |
| Any identity, token exchange | Either human workspace scope | Request rejected |
| Identity without the selected profile grant | That profile's scope | No selected profile role; the consumer must reject missing permission |

Keycloak checks current assignments when it selects roles. A cluster-admin-only
input token can exchange for a namespace profile if its subject holds that
profile grant. The namespace role need not already appear in the input token.
The reverse is also possible when cluster-admin is assigned. Exchange does not
enforce a role or scope subset of its input token. A service that requests
exchange must still apply its own caller authorization checks.
Client credentials select from the service account's grants and do not
preserve a human identity. A kubeconfig or token file does not reduce a token's
permissions. To delegate fewer roles, request a new token with fewer scopes.

## Credential Secrets and machine access

Workload clients use the [virtual API and Kubernetes RBAC](vcluster-access.md#api-access).
They do not need the runtime OAuth Secret below. See
[Workload access](https://github.com/versioneer-tech/provider-datalab/blob/main/SECURITY.md#workload-access) for the network boundary.

| Secret | Namespace | Use |
| --- | --- | --- |
| `<datalab>-oauth-client` | Claim namespace | Source credentials for the existing Datalab client |
| `<datalab>-oauth2-client` | Service namespace | Created only for public data browser/S3 OAuth2 proxies; contains `client_id`, `client_secret`, and `cookie_secret` |

The runtime copy is needed only when the data browser is enabled and exposed through an
Ingress or HTTPRoute. It uses the Datalab service namespace and is removed
when that proxy is disabled. Token exchange and virtual-cluster access do not
need this copy. Storage and database Secrets do not contain OAuth credentials.

Anyone with the client secret can request a service-account token. Grant read
access only to authorized callers. With `grant_type=client_credentials` and no
permission scopes, the Datalab service account receives no workspace permission
roles. Request each required profile or API scope explicitly. This flow always
uses the service account, regardless of which human supplied the client secret.

Virtual API profile Secrets contain public settings and no credentials. See
[virtual API access](vcluster-access.md#api-access) for credential files. Permission to
download a profile is separate from permission to read service credentials.

Before integrating exchange into a service, apply the
[caller checks](https://github.com/versioneer-tech/provider-datalab/blob/main/SECURITY.md#token-exchange-callers).

## OAuth2 discovery

The provider publishes the existing client in `status.oauth2`, separately from
service connections:

```yaml
status:
  oauth2:
  - name: s-joe
    type: client
    issuerUrl: https://identity.acme.com/realms/acme
    secretRef:
      name: s-joe-oauth-client
      namespace: workspace
    ready: true
```

`name` is the actual OAuth2 client ID, not Keycloak's internal UUID. Names are
unique and `type` is always `client`. Entries contain only metadata and Secret
references; credentials stay in the referenced Secret.

Readiness requires the observed client and credential Secret to be ready, with
matching client credentials. Removed sources clear stale entries. Discovery
does not grant permission to read a Secret or authorize a service request.
