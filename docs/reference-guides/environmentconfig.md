# EnvironmentConfig reference

Platform operators set these values through the host API. Use
[Installation](../how-to-guides/installation.md#4-set-the-shared-environment)
for the initial resource. Datalab fields are described in the
[API reference](api.md).

## Lookup order

The `environmentConfigs` pipeline step uses `function-environment-configs`.
It merges the data from these EnvironmentConfigs in this order:

1. `default`, fetched directly by name. It needs no label.
2. The name in `spec.crossplane.compositionRef.name`.
3. `spec.environmentName`, when set.
4. The Datalab's `metadata.name`.

Later values override earlier values. Nested maps retain fields that later
configs do not set. Missing configs and an omitted `spec.environmentName`
are skipped.

Each config selected by the last three lookups must have the label
`datalabs.versioneer.at/name` equal to its own `metadata.name`. Add the
Provider Storage label separately when a config serves both providers.
Keep names and labels unique. Each lookup uses at most one match. If several
configs match, the function sorts by `metadata.name` and uses the first.

## Named environment override

For a named override, set the optional `spec.environmentName`. It has no
default and accepts lowercase DNS names of 1–63 characters: letters, digits,
hyphens, and dot-separated labels, with a letter or digit at each label end.
For example:

```yaml
apiVersion: apiextensions.crossplane.io/v1beta1
kind: EnvironmentConfig
metadata:
  name: team-datalab
  labels:
    datalabs.versioneer.at/name: team-datalab
data:
  datalab:
    responseTTL: 5m
  overallQuota:
    storage: 50Gi
---
apiVersion: versioneer.at/v1
kind: Datalab
metadata:
  name: s-jane
  namespace: workspace
spec:
  environmentName: team-datalab
  users: []
```

This override retains the other shared quota settings. A labeled config named
`s-jane` takes precedence.

## EnvironmentConfig values and defaults

All paths below are relative to `EnvironmentConfig.data`. Defaults apply
when a setting is omitted; example values such as cluster CIDRs, endpoints,
and StorageClass names are not built-in defaults.

Set runtime options in EnvironmentConfig. Extra fields in the Datalab spec do
not override these settings.

## Runtime and service defaults

| Setting | Default | Use |
| --- | --- | --- |
| `registry.enabled` | `false` | Shared OCI registry backed by the Datalab S3 bucket. |
| `packageR.enabled` | `true` | Shared packageR service and its configured endpoint. |
| `packageR.readOnlyMount` | `false` | Read-only application permissions when enabled; storage IAM still applies. |
| `overallQuota.storage` | `100Gi` | Aggregate PVC request limit in the Datalab service namespace. |
| `overallQuota.hard.requests.cpu` | `4` | Aggregate CPU requests in the host service namespace. |
| `overallQuota.hard.requests.memory` | `8Gi` | Aggregate memory requests in the host service namespace. |
| `overallQuota.hard.limits.cpu` | `16` | Aggregate CPU limits in the host service namespace. |
| `overallQuota.hard.limits.memory` | `32Gi` | Aggregate memory limits in the host service namespace. |
| `security.policy` | `baseline` | Pod security level: `restricted`, `baseline`, or `privileged`. |
| `security.externalEgress` | `true` | Broad egress to the configured external CIDRs. |

## Service images

Set image overrides under `data.images` in the EnvironmentConfig. Use a full
image reference with a version tag and digest. Omitted settings use the
[source defaults](https://github.com/versioneer-tech/provider-datalab/tree/main/composition/steps).

| Setting | Use |
| --- | --- |
| `images.packageR` | Data browser server and its init containers. |
| `images.registry` | OCI registry. |
| `images.rclone` | Read-only S3 service. |
| `images.postgres` | CloudNativePG-compatible PostgreSQL image with PostGIS. |
| `images.valkey` | Valkey server. |
| `images.oauth2Proxy` | OAuth2 Proxy for the data browser and S3. |
| `images.volumeSnapshot` | Host CSI snapshot Job. |
| `images.vclusterCleanup` | Host Pod cleanup during hibernation. |

## Resource quotas and container defaults

The composition creates one ResourceQuota and one LimitRange in each Datalab's
host service namespace. All its services, virtual control planes, and synced
workload Pods share this quota, across all virtual namespaces and clusters.
Host admission rejects new Pods that exceed it. Quotas do not reserve capacity;
size them for the host cluster and the number of teams. Include control planes,
service sidecars, and temporary Pod overlap during rolling updates.

Override individual quota entries under `overallQuota.hard`. Unset
entries keep their defaults. Additional native ResourceQuota entries are also
accepted. `overallQuota.storage` sets the PVC request limit; an explicit
`hard.requests.storage` takes priority.

Use `limitRange.default` for missing container limits and
`limitRange.defaultRequest` for missing requests. Default limits are
CPU `1`, memory `512Mi`, and ephemeral storage `8Gi`. Default requests are
CPU `100m`, memory `128Mi`, and ephemeral storage `3Gi`. These defaults apply
to containers without the corresponding resource settings.

## Identity and endpoints

| Setting | Default | Use |
| --- | --- | --- |
| `iam.realm` | `default` | Keycloak realm; users must already exist here. |
| `iam.s3ExportsScopeRef` | Not set | Shared `s3_exports` scope: resource `name` and optional `namespace`. |
| `iam.exportLoginClientId` | Not set | Existing separate login client for [export STAC identity metadata](../how-to-guides/s3-exports.md#use-stac-access-metadata). Requires `iam.s3ExportsScopeRef` and a client configured for that scope; does not create the client. |
| `iam.namespace` | `keycloak` | Namespace selected by IAM egress rules. |
| `iam.issuerURL` | Not set | Public OIDC issuer; required for permanent browser exposure and virtual clusters. |
| `iam.internalURL` | Not set | Token and signing-key URL; required for permanent browser exposure. |
| `iam.redirectURIs` | `[]` | Additional OAuth redirect URIs. The browser's `/oauth2/callback` URI is always included. Add a localhost callback only when needed. |
| `iam.webOrigins` | `[]` | Additional browser origins. The Datalab HTTPS origin is always included. |
| `iam.extraAudiences` | `[]` | Additional audiences for tokens issued by the Datalab client. The Datalab audience is always included. |
| `ingress.enabled` | `false` | Public browser and registry Ingress. |
| `ingress.class` | Empty | Required when Ingress exposure is enabled. |
| `ingress.domain` | Not set | Required host suffix for public services and virtual APIs, with either routing method. |
| `ingress.secret` | Empty | TLS Secret; required when Ingress exposure is enabled. |
| `ingress.annotations` | `{}` | Annotations on service Ingress objects. |
| `httpRoute.enabled` | `false` | Public browser and registry Gateway routes. |
| `httpRoute.enableS3` | `false` | Permit the read-only S3 endpoint; requires `httpRoute.enabled`, the data browser, and explicit `spec.s3.exports`. |
| `httpRoute.parentName` | Not set | Gateway name; required when Gateway exposure is enabled. |
| `httpRoute.parentNamespace` | Not set | Gateway namespace; required when Gateway exposure is enabled. |
| `httpRoute.sectionName` | Not set | HTTPS listener; required when Gateway exposure is enabled. |
| `httpRoute.httpSectionName` | Not set | HTTP redirect listener; required when the browser uses Gateway exposure. |
| `httpRoute.timeouts.request` | `3600s` | Request deadline for browser, S3, and registry routes; `0s` disables it. |
| `httpRoute.timeouts.backendRequest` | Request timeout | Deadline for each backend request, including its response body. |
| `oauth2Proxy.upstreamTimeout` | `3600s` | Wait for packageR response headers after sending the request body. |

## Storage and managed stores

| Setting | Default | Use |
| --- | --- | --- |
| `storage.endpoint` | Empty | Endpoint reachable by runtime Pods; the input Secret's `AWS_ENDPOINT_URL` takes priority. |
| `storage.region` | Empty | Object-store region; the input Secret's `AWS_REGION` takes priority. |
| `storage.provider` | `Other` | Object-store provider for the S3 proxy. |
| `storage.forcePathStyle` | `true` | Path-style S3 requests. |
| `storage.secretNamespace` | Datalab claim namespace, or `default` | Input storage Secret namespace. |
| `vcluster.resources.requests` | CPU `200m`, memory `1Gi`, ephemeral storage `1Gi` | Control-plane requests; supplied fields override these defaults. |
| `vcluster.resources.limits` | CPU `4`, memory `4Gi`, ephemeral storage `10Gi` | Control-plane limits; supplied fields override these defaults. |
| `vcluster.scheduling` | `{}` | Control-plane and workload selectors and tolerations; see [placement and hibernation](../how-to-guides/vcluster.md#placement-and-hibernation). |
| `vcluster.backingStore.database.embedded` | `enabled: false`, `extraArgs: []` | Native embedded database options, including `enabled`, `dataSource`, and `extraArgs`. |
| `volumes.storage` | `1Gi` | Default size of named host PVCs. |
| `volumes.snapshotClassName` | Required for volume backups or recovery | Snapshot class for volume backups. Must use deletion policy `Delete`. |
| `volumes.schedule` | `0 1 * * *` | Backup schedule in UTC. |
| `volumes.maxSnapshots` | `2` | Completed snapshots retained per PVC UID, from 1 to 100. |
| `vcluster.storage` | `5Gi` | Default control-plane PVC size for named virtual clusters. |
| `volumes.storageClasses.allowed` | Required for volumes or virtual clusters | Allowed classes for named host volumes and virtual workloads. |
| `volumes.storageClasses.default` | First allowed class | Default class for named host volumes and virtual workloads. |
| `vcluster.storageClassName` | `volumes.storageClasses.default` | Control-plane StorageClass; must be allowed. |
| `vcluster.issuerCA` | System trust | PEM CA for the HTTPS issuer. |
| `vcluster.discoveryURL` | Issuer discovery | Optional HTTPS discovery address. |
| `vcluster.backendTLS.apiVersion` | `gateway.networking.k8s.io/v1` | BackendTLSPolicy API served by the Gateway. |
| `ingress.certificateAuthority` | System trust | PEM Gateway CA embedded in profile kubeconfigs. |
| `database.storageClassName` | Cluster default | PostgreSQL data StorageClass. |
| `database.snapshotClassName` | `volumes.snapshotClassName` | PostgreSQL snapshot class. Requires the [snapshot prerequisites](../how-to-guides/installation.md#volume-snapshots). |
| `database.schedule` | `0 0 1 * * *` | Native CNPG cold snapshot schedule. Includes seconds before minutes. |
| `database.operatorNamespace` | `cnpg-system` | CloudNativePG controller namespace for service access. |
| `database.tlsRoute.parentName` | Not set | PostgreSQL Gateway name. |
| `database.tlsRoute.parentNamespace` | Not set | PostgreSQL Gateway namespace. |
| `database.tlsRoute.sectionName` | Not set | PostgreSQL TLS listener. |
| `cacheStore.storageClassName` | Cluster default | Valkey data StorageClass. |
| `cacheStore.snapshotClassName` | `volumes.snapshotClassName` | Valkey CSI snapshot class with deletion policy `Delete`. |
| `cacheStore.schedule` | `0 1 * * *` | Valkey backup schedule in UTC. |
| `cacheStore.maxSnapshots` | `4` | Completed snapshots per data PVC UID, from 1 to 100. |

PostgreSQL TLSRoutes are created only when all three
`database.tlsRoute` settings are present.

## Network rules

| Setting | Default | Use |
| --- | --- | --- |
| `network.externalEgressCIDRs` | `[]` | External destination ranges; empty means no broad external allow rule. |
| `network.blacklistIPs` | `[]` | CIDRs excluded from external egress. |
| `network.podCIDRs` | `[]` | Host Pod ranges excluded from external egress. |
| `network.serviceCIDR` | Not set | Host Service range excluded from external egress. |
| `network.excludePolicies` | `[]` | Generated policies to omit. |
| `network.internalEgress` | `[]` | Explicit cross-namespace destinations. |
| `network.internalIngress` | `[]` | Explicit cross-namespace sources. |
| `network.internalEgress[].namespace`, `network.internalIngress[].namespace` | Required for each entry | Peer namespace. |
| `network.internalEgress[].podSelector`, `network.internalIngress[].podSelector` | `{}` | Peer Pod selector; omitted means all Pods in the peer namespace. |
| `network.internalEgress[].ports`, `network.internalIngress[].ports` | `[]` | Ports; omitted means all ports. |
| `network.internalEgress[].ports[].port`, `network.internalIngress[].ports[].port` | Required for each port entry | Named or numbered port. |
| `network.internalEgress[].ports[].protocol`, `network.internalIngress[].ports[].protocol` | Kubernetes default (`TCP`) | Port protocol. |
| `network.internalEgress[].ports[].endPort`, `network.internalIngress[].ports[].endPort` | Not set | End of a numeric port range. |
| `network.internalIngress[].targetPodSelector` | `{}` | Service namespace Pods selected by the ingress policy; omitted means all service namespace Pods. |

## Secret exports

`customSecrets` lists optional sources for native virtual Secret bindings.
See [connection bindings](../how-to-guides/connections.md#bind-a-connection).

## Network access

See [Network access in SECURITY.md](https://github.com/versioneer-tech/provider-datalab/blob/main/SECURITY.md#network-access)
for host network ranges, cross-namespace rules, and policy checks.
