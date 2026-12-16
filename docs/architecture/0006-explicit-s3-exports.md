# ADR-006: Explicit S3 Exports

> Written: 04.11.2026. Revised: 13.12.2026.

## Status

Accepted.

## Context

An S3 client can need one bucket or prefix without access to the storage
backend's other data. An implicit full-backend profile exposes more than the
Datalab's declared exports. Starting an S3 server without exports also creates
an unused workload and endpoint.

## Decision

### Export only declared sources

```yaml
spec:
  s3:
    exports:
      all:
        source:
          bucket: s-joe-bucket
          prefix: ""
      project-a:
        source:
          bucket: s-joe-bucket
          prefix: projects/project-a/
```

Each name declares one virtual bucket backed by one source bucket and prefix.
With a permanent data browser address, it also declares an HTTP share.
An empty prefix selects the whole source bucket. A non-empty prefix is a
relative path ending in `/`. A leading `/` is invalid.

`all` is an ordinary export name. The example's `all` export contains only
`s-joe-bucket`; it does not select other backend buckets. There is no
implicit backend-wide export or permission bypass through workspace roles.
The role identifies the named export, not its physical bucket and prefix.

With an omitted or empty export map, the provider creates no S3 server,
Service, route rule, profile configuration, or profile roles and scopes.
The platform's S3 routing setting remains a prerequisite, but cannot start
the workload without declared exports. The data browser has its own setting.

### Match roles and scope suffixes

For Datalab `s-joe`, private export `project-a` uses these names:

| Field or use | Value |
| --- | --- |
| Keycloak role: `Role.spec.forProvider.name` | `s3_project-a` |
| OAuth scope: `ClientScope.spec.forProvider.name` | `s-joe:s3_project-a` |
| Kubernetes `Role.metadata.name` | `s-joe.s3.project-a` |
| Kubernetes `ClientScope.metadata.name` | `s-joe.s3.project-a.scope` |
| Public signing identifier | `s-joe.s3.project-a` |
| Virtual bucket | `project-a` |

The permission role and scope use the same profile identifier. The scope adds
the Datalab name because client-scope names are shared within a Keycloak realm.
The dotted values identify Kubernetes objects and the public signing value.
The permission role in Keycloak and tokens uses underscores. See the
[naming example in ADR-003](0003-token-exchange-for-downscoping.md#use-underscores-in-roles-and-scope-suffixes).
Private export `all` follows the same rule: role `s3_all` and scope `s-joe:s3_all`.

Role definitions belong to the existing Datalab client, `s-joe`.
[ADR-003](0003-token-exchange-for-downscoping.md) defines how exchange checks
assignments and emits only the requested roles. A token for `project-a` must
not authorize export `all` or another export.

### Apply visibility to both protocols

Exports are private by default. HTTP reads require a bearer token with the
Datalab audience and the export's role, or an export browser session with that
role. Private S3 reads use the bearer token as the session token. Workspace
roles alone grant no export access.

`public: true` permits anonymous HTTP and unsigned S3 reads for that export.
Public exports have no export role, scope, or signing identifier. The backend
bucket can remain private. Different names can select the same source, but
each name has its own visibility. A public alias makes that source available
without the private alias's role.

HTTP shares use packageR through an authorization gateway. Private S3 reads
use the token verifier and rclone auth proxy; public reads use a separate
read-only rclone listener. External S3 needs Gateway routing. HTTP shares
also support Ingress and remain available when external S3 is disabled.

### Keep source credentials inside the workload

The private S3 endpoint accepts read-only signed requests with a Keycloak access token
as the session token. The public signing identifier selects the export. It
does not grant access without the export's role in a valid token.

OAuth2 Proxy checks the token and role. rclone's auth proxy selects a virtual
filesystem restricted to the declared bucket and prefix. Clients see virtual
object keys without the backend prefix. Writes and presigned URLs are denied.
The S3 endpoint does not return backend storage credentials.

An export's source cannot change in place. Another source needs another
export name. Private S3 profile changes update projected configuration and
gracefully reload NGINX. HTTP share changes restart the data browser workload;
public export changes also restart the S3 workload. Removing the last export
removes the S3 workload.

HTTP assets redirect to temporary object-storage URLs after authorization.
Those URLs can remain usable for up to seven days, subject to backend
credential expiry. Role or visibility changes do not revoke URLs already issued.

### Publish only configured profiles

`status.exports` publishes each declared export's visibility and readiness.
Its `http` field contains the share URL when HTTP exposure is enabled, plus a
catalog URL when the export sets a non-empty `catalogName`.
Its `s3` field contains the endpoint, virtual bucket, optional region, readiness,
and a signing identifier for private exports when external S3 is enabled.
Status contains no auth policy, tokens, or backend credentials.

An export is ready only when HTTP and all enabled protocols have current
configuration, ready routing and workload resources, and the required identity
resources. Readiness does not check catalog contents, source data, or caller
permissions. Private STAC metadata describes the bearer policy and configured
OIDC token sources. It does not configure login clients or grant roles.

## Consequences

- The XR is the list of exposed S3 sources. Platform routing alone exposes no
  bucket.
- Every private export has the same permission and request-scope rules,
  including `all`. Public visibility applies to both protocols.
- Validation must check empty exports, whole-bucket and prefix reads, denied
  writes, unassigned and cross-profile access, public reads, HTTP authorization,
  and profile removal.
- Active transfers can continue during profile configuration updates within
  the endpoint's normal request timeouts.

The [S3 exports guide](../how-to-guides/s3-exports.md) describes HTTP and S3
client configuration.
