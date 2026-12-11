# ADR-006: Explicit S3 Exports

> Written: 04.11.2026. Revised: 29.11.2026.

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

For Datalab `s-joe`, export `project-a` uses these names:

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
Export `all` follows the same rule: role `s3_all` and scope `s-joe:s3_all`.

Role definitions belong to the existing Datalab client, `s-joe`.
[ADR-003](0003-token-exchange-for-downscoping.md) defines how exchange checks
assignments and emits only the requested roles. A token for `project-a` must
not authorize export `all` or another export.

### Keep source credentials inside the workload

The S3 endpoint accepts read-only signed requests with a Keycloak access token
as the session token. The public signing identifier selects the export. It
does not grant access without the export's role in a valid token.

OAuth2 Proxy checks the token and role. rclone's auth proxy selects a virtual
filesystem restricted to the declared bucket and prefix. Clients see virtual
object keys without the backend prefix. Writes and presigned URLs are denied.
The S3 endpoint does not return backend storage credentials.

An export's source cannot change in place. Another source needs another
export name. Added or removed exports update projected configuration without
restarting the S3 Pod. Removing the last export removes the S3 workload.

### Publish only configured profiles

`status.s3` publishes the endpoint and declared profiles with their role,
scope, signing identifier, virtual bucket, and readiness. It contains no
tokens or backend credentials. A profile is ready only with current profile
configuration, ready routing and workload resources, and ready Keycloak
permissions.

## Consequences

- The XR is the list of exposed S3 sources. Platform routing alone exposes no
  bucket.
- Every export has the same permission and request-scope rules, including
  `all`.
- Validation must check empty exports, whole-bucket and prefix reads, denied
  writes, unassigned and cross-profile access, and profile removal.
- Active transfers can continue during profile configuration updates within
  the endpoint's normal request timeouts.

The [S3 guide](../how-to-guides/s3-access.md) describes client configuration.
