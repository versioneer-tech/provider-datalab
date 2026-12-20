# Install Provider Datalab

Platform operators install Provider Datalab as a Crossplane Configuration
package on the host cluster.
If the platform already supports Datalabs, [create a workspace](create-workspace.md)
or [connect to a virtual cluster](vcluster-access.md).

## Quick install

Use the quick install when the host cluster meets all the following
requirements. Otherwise, start with [Prepare the platform](#prepare-the-platform).

- A [supported Kubernetes cluster](#prerequisites) with a CNI that enforces
  NetworkPolicy.
- Crossplane with healthy Kubernetes and Keycloak providers and composition
  functions, using the required [runtime settings and RBAC](#2-install-provider-dependencies).
- Namespaced ProviderConfigs, Keycloak credentials, and the
  [prepared identity realm](#2-install-provider-dependencies).
- [EnvironmentConfigs](#4-set-the-shared-environment) for identity, network,
  and storage settings, plus [service routes](#service-addresses) and any
  [controllers](#optional-configuration) required by the services you enable.

Select the host kubeconfig and context for kubectl. Save the following
resource as `configuration.yaml`.

```yaml
apiVersion: pkg.crossplane.io/v1
kind: Configuration
metadata:
  name: datalab
spec:
  package: ghcr.io/versioneer-tech/provider-datalab:<!version!>
  skipDependencyResolution: true
```

In an unversioned source preview, set the package tag to the release you intend
to run. Published release guides supply the matching package tag.

```bash
kubectl apply -f configuration.yaml
kubectl wait --for=condition=Installed --timeout=10m -f configuration.yaml
kubectl wait --for=condition=Healthy --timeout=10m -f configuration.yaml
```

The package installs the Datalab resource definition and composition. Providers,
functions, RBAC, and EnvironmentConfigs remain under platform management.
After installation, supply any required [storage credentials](#6-supply-storage-credentials)
and [create a Datalab](create-workspace.md).

## Prepare the platform

Complete the missing prerequisites and setup steps below. For a shared
installation, manage manifests and Secrets through your platform's GitOps
and Secret tools.

Select the host kubeconfig and context for both kubectl and Helm. These
commands need permission to install cluster resources and create namespaces.

### Prerequisites

Platform setup uses kubectl, Helm, and Python with PyYAML. The release download
also uses curl, tar, and sha256sum. The quick install needs only kubectl.

Use Crossplane 2.4.4 or later in the v2 series, as required by the
[package metadata](https://github.com/versioneer-tech/provider-datalab/blob/main/crossplane.yaml),
and Keycloak 26.8.1 or later. The CNI must enforce Kubernetes NetworkPolicy.

Use Kubernetes `1.36` for the complete Datalab feature set and the supported
CloudNativePG range. CloudNativePG `1.30` also tests Kubernetes `1.37`, but does
not list it as supported. See its [support table](https://cloudnative-pg.io/docs/1.30/supported_releases/).

Install only the prerequisites for the features you offer:

| Feature | Required platform setup |
| --- | --- |
| Data browser | Input storage Secret, reachable S3 endpoint, and [Ingress or Gateway routing](#service-addresses) for browser login. |
| First-workload tutorial | Data browser prerequisites, [Gateway listeners](#service-addresses), HTTPS identity, allowed StorageClasses, and [host admission APIs and RBAC](vcluster.md#host-requirements). No snapshot service is needed. |
| PostgreSQL | [CloudNativePG](#postgresql-controller) and provider RBAC. External access also needs a Gateway serving `TLSRoute` in `gateway.networking.k8s.io/v1` and a client with direct TLS and SNI. |
| Valkey | A StorageClass for its data PVC; no database operator. |
| Named volumes | An allowed StorageClass in [EnvironmentConfig](../reference-guides/environmentconfig.md#storage-and-managed-stores). Bindings also need the [host mutating admission APIs](vcluster.md#host-requirements). |
| Volume or store backups | [Snapshot infrastructure](#volume-snapshots) and a matching snapshot class. PostgreSQL also needs a [retention policy](usage_concepts.md#postgresql-retention-with-kyverno). |
| OCI registry | A bucket named after the Datalab and [storage permissions](#6-supply-storage-credentials). |
| HTTP exports | Data browser routing and [declared export sources](s3-exports.md#configure-an-export). |
| S3 client access | HTTP export prerequisites and [S3 Gateway routing](s3-exports.md#enable-the-endpoint). |

The provider runs vCluster OSS with the Kubernetes image pinned in the
[control-plane template](https://github.com/versioneer-tech/provider-datalab/blob/main/templates/vcluster/statefulset.yaml).

### Get release files

Download the release's `source.tar.gz` asset for the dependency manifests,
Helm values, and helper scripts used below. Use the same release tag as the
Configuration package. If you already have a checkout of that release, skip
the download and run the remaining commands from its root.

```bash
mkdir datalab-install
cd datalab-install
release_url='https://github.com/versioneer-tech/provider-datalab/releases/download/<!version!>'
curl --fail --location --remote-name "${release_url}/source.tar.gz"
curl --fail --location --remote-name "${release_url}/release-checksums.txt"
grep '  source.tar.gz$' release-checksums.txt | sha256sum --check
```

Continue only if the checksum check reports `source.tar.gz: OK`:

```bash
tar -xzf source.tar.gz
```

Run the following file-based commands from this directory. Review the manifests
and scripts before applying them to your platform.

### Dependency baseline

The [provider manifests](https://github.com/versioneer-tech/provider-datalab/blob/main/dependencies/02-providers.yaml)
and [function manifests](https://github.com/versioneer-tech/provider-datalab/blob/main/dependencies/functions.yaml)
contain the package versions and immutable image references. Use those files
when reviewing or changing a dependency.

If Crossplane is not installed, install it with the supplied Helm values:

```bash
chart="$(python3 scripts/components.py crossplane-chart)"
helm install crossplane "${chart}" \
  --namespace crossplane \
  --create-namespace \
  --values deploy/crossplane-values.yaml \
  --post-renderer scripts/crossplane-probes.py
```

Keep the supplied Helm values and `runtimeConfigRef` settings for resource
activation, Pod security, and health checks.

The Kubernetes provider watches resources and redacts Secret data in Object
status. The composition reads source Secrets directly by namespace and name;
the supplied Crossplane role grants the required read access. If Crossplane
runs outside `crossplane`, update the ServiceAccounts and binding subjects in
`dependencies/rbac.yaml`.

When Provider Storage shares the cluster, manage shared packages, runtimes,
and RBAC in one place. Both providers use the same environment function.
Add both providers' selector labels to shared EnvironmentConfigs.

### 1. Choose the claim namespace

This guide uses `workspace` for Datalab resources and their namespaced
ProviderConfigs:

```bash
kubectl create namespace workspace
kubectl create namespace datalab
```

Input storage Secrets live in `datalab`, as set by `storage.secretNamespace`
in the environment examples. The composition creates a separate namespace
named after each Datalab for its runtime and shared services. Choose a Datalab
name that is unique across the host cluster and differs from its claim
namespace and Kubernetes system namespaces. Datalab manifests use
`apiVersion: versioneer.at/v1`.

Each service publishes a [separate connection Secret](connections.md) in the
claim namespace. The data browser and registry use a storage-only Secret in the
service namespace; their OAuth2 proxy credentials remain separate.

### 2. Install provider dependencies

Apply the files in
[`dependencies/`](https://github.com/versioneer-tech/provider-datalab/tree/main/dependencies)
in this order:

| File | Purpose |
| --- | --- |
| `00-mrap.yaml` | Activate the managed resource kinds used by the composition. |
| `01-deploymentRuntimeConfigs.yaml` | Set Pod security and function message limits. |
| `02-providers.yaml` | Install the Kubernetes and Keycloak providers. |
| `functions.yaml` | Install the composition functions. |
| `rbac.yaml` | Grant provider access, admission policy management, and source Secret reads. |
| `03-providerConfigs.yaml` | Configure those providers in the claim namespace. |

Install the packages and RBAC, then wait for the package APIs and runtimes:

```bash
kubectl apply -f dependencies/00-mrap.yaml
kubectl apply -f dependencies/01-deploymentRuntimeConfigs.yaml
kubectl apply -f dependencies/02-providers.yaml
kubectl apply -f dependencies/functions.yaml
kubectl apply -f dependencies/rbac.yaml
kubectl wait --for=condition=Healthy --timeout=10m -f dependencies/02-providers.yaml
kubectl wait --for=condition=Healthy --timeout=10m -f dependencies/functions.yaml
```

Create the Keycloak credential Secret referenced by `03-providerConfigs.yaml`
in `workspace` through your platform's Secret tools. The Keycloak account needs
permission to manage clients, client scopes, service-account roles, groups, memberships, role
mappings, and client policies in the target realm.

The supplied ProviderConfig reads `workspace/keycloak-secret`, key
`credentials`. For service-account authentication, its value is a JSON object
with `url` (the Keycloak server base URL), `realm` (the authentication realm),
`client_id`, and `client_secret`. The authentication realm can differ from
`iam.realm`, which selects the realm to manage. See the provider's
[credential reference](https://crossplane-contrib.github.io/provider-keycloak/docs/using/reference/credentials/)
for other login methods and required client scopes.

Then configure both providers in the claim namespace:

```bash
kubectl apply -n workspace -f dependencies/03-providerConfigs.yaml
```

Use the package pins in the dependency manifests. Wait for the provider and
function revisions to report healthy before installing the configuration
package. The provider-kubernetes RBAC includes access to Pods for readiness
checks, namespaces, quotas, and service PVCs. It also installs the shared
snapshot class read role described under [Volume snapshots](#volume-snapshots).

Keep the supplied 64 MiB function message limits when you manage functions
separately. Desired and observed virtual cluster configuration is included in
pipeline requests.

#### Identity prerequisites

Use Keycloak 26.8.1 or later with Standard Token Exchange V2 and client policies
enabled. Default identity scopes must contain no role grants or role mappers.
Enable the `grant-type`, `client-scopes`, and `reject-request` client-policy
providers and the built-in Role Name and Realm Roles protocol mappers.

The realm must permit the `offline_access` scope and role for CLI device login.
See [Authentication](authentication.md) for generated roles,
scopes, and login flows.

#### Shared S3 export scope

For export tokens through a separate login client, create one platform-owned
`s3_exports` scope per realm. Adapt the realm,
namespace, and provider reference in [the bootstrap manifest](https://github.com/versioneer-tech/provider-datalab/blob/main/examples/s3-export-scope.yaml).
Apply it after the Keycloak provider configuration:

```bash
kubectl apply -f examples/s3-export-scope.yaml
```

Set its resource name in the EnvironmentConfig:

```yaml
data:
  iam:
    realm: acme
    s3ExportsScopeRef:
      name: acme-s3-exports
      namespace: workspace
```

Each Datalab manages its export bindings and claim mapper. The platform owns
the shared scope and audience mapper, outside Datalab compositions. Omit
`s3ExportsScopeRef` to disable these bindings. Its namespace defaults to the
Datalab's claim namespace.

To publish this login client's identity in export STAC metadata, set
`iam.exportLoginClientId` to its registered client ID. This setting does not
create or configure the client. The client must use the shared scope above.

On a separate login client such as `eoapi`, set `fullScopeAllowed=false` and
link `s3_exports` as an approved default or optional scope. Do not link it to
a Datalab client or make it a realm-wide default. Keycloak selects the
requesting client's own held roles, even with Full Scope Allowed off.

Other effective scopes can add roles and audiences. For export-only Datalab
entries, those scopes and client mappings must select no other Datalab roles.
Keep export roles free of composite members and keep Datalab Role Name
selectors off consumer clients. See the [request example](authentication.md#s3-exports-through-another-login-client).

### 3. Install the configuration package

Apply the Configuration from [Quick install](#quick-install) and wait for its
package conditions. Its tag must match the release files used for platform
setup. Then configure the shared environment below before creating a Datalab.

## Configure and use Datalab

### 4. Set the shared environment

EnvironmentConfig values merge from `default`, the composition-specific
config, an explicit `spec.environmentName`, then a config named after the
Datalab. Later values override earlier ones and retain other nested fields.
The last three lookups require matching `datalabs.versioneer.at/name` labels.
See [lookup rules](../reference-guides/environmentconfig.md#lookup-order).

Use `default` for shared cluster values and `datalab` for settings
specific to this Composition. This example supplies identity, storage, network,
and Gateway settings for the data browser and first-workload tutorial.
It uses an existing StorageClass named `workspace-storage` and the
[Gateway below](#service-addresses):

```yaml
apiVersion: apiextensions.crossplane.io/v1beta1
kind: EnvironmentConfig
metadata:
  name: datalab
  labels:
    datalabs.versioneer.at/name: datalab
data:
  iam:
    realm: acme
    issuerURL: https://identity.acme.com/realms/acme
    internalURL: http://keycloak.keycloak:8080/realms/acme
  ingress:
    enabled: false
    domain: lab.acme.com
  httpRoute:
    enabled: true
    parentName: default
    parentNamespace: contour
    sectionName: workspaces-https
    httpSectionName: workspaces-http
  oauth2Proxy:
    upstreamTimeout: 3600s
  storage:
    endpoint: https://s3.acme.com
    provider: Other
    region: eu-central-1
    forcePathStyle: "true"
    secretNamespace: datalab
  volumes:
    storageClasses:
      allowed: [workspace-storage]
      default: workspace-storage
  network:
    externalEgressCIDRs:
    - 0.0.0.0/0
    - ::/0
    serviceCIDR: "10.43.0.0/16"
    podCIDRs:
    - 10.42.0.0/16
    blacklistIPs:
    - 169.254.169.254/32
    - fd00:ec2::254/128
    - 169.254.42.42/32
    - fd00:42::42/128
    excludePolicies: []
```

Replace the network ranges, endpoints, DNS names, and StorageClass with your
platform's values. Configure the Gateway and its DNS records before creating
a workspace.
Save the resource as `datalab-environment.yaml`, then apply it:

```bash
kubectl apply -f datalab-environment.yaml
```

<a id="service-addresses"></a>

### 5. Configure service addresses

Enable either `ingress.enabled` or `httpRoute.enabled` for public service
access. Using both stops reconciliation. On each Datalab's
hostname, `/v2/` serves the registry and other paths serve the data browser.
Each virtual cluster's Kubernetes API uses its instance path, such as `/.vc0`.
With `httpRoute.enableS3`, declared exports also use the read-only S3 service
on the same host. Private S3 reads require signed requests with an access token;
public exports accept
unsigned requests at their bucket paths. Declared [HTTP shares](s3-exports.md)
use the data browser route with either exposure method.

With neither exposure method enabled, use port-forwarding to the `package-r`
Service. The registry is available only inside the cluster.

The EnvironmentConfig in step 4 refers to this Gateway. Save it as
`datalab-gateway.yaml`. Replace `__GATEWAY_CLASS__` with the installed
controller's GatewayClass. Create TLS Secret `contour/wildcard-tls` with a
certificate for `*.lab.acme.com`, and point that wildcard DNS name to the
Gateway address. The `contour` namespace must already exist.

```yaml
apiVersion: gateway.networking.k8s.io/v1
kind: Gateway
metadata:
  name: default
  namespace: contour
spec:
  gatewayClassName: __GATEWAY_CLASS__
  listeners:
  - name: workspaces-http
    hostname: '*.lab.acme.com'
    port: 80
    protocol: HTTP
    allowedRoutes:
      namespaces:
        from: All
      kinds:
      - kind: HTTPRoute
  - name: workspaces-https
    hostname: '*.lab.acme.com'
    port: 443
    protocol: HTTPS
    tls:
      mode: Terminate
      certificateRefs:
      - name: wildcard-tls
    allowedRoutes:
      namespaces:
        from: All
      kinds:
      - kind: HTTPRoute
```

Apply it and check the controller's status:

```bash
kubectl apply -f datalab-gateway.yaml
kubectl -n contour wait gateway/default --for=condition=Programmed --timeout=5m
kubectl -n contour describe gateway default
```

Both listeners must accept HTTPRoutes from Datalab service namespaces. This
example permits routes from all namespaces; use host RBAC to restrict who can
create routes. To expose each virtual cluster's Kubernetes API, the controller
must also support [backend TLS and streaming](vcluster.md#host-requirements).
For the optional read-only S3 endpoint, see [S3 endpoint setup](s3-exports.md#enable-the-endpoint).

For browser and registry access through Ingress instead, replace the routing
settings in step 4 with these values. Use your installed IngressClass and
supply TLS Secret `wildcard-tls` in each Datalab service namespace:

```yaml
data:
  ingress:
    enabled: true
    class: nginx
    domain: lab.acme.com
    secret: wildcard-tls
  httpRoute:
    enabled: false
```

Access to a virtual cluster's Kubernetes API and external S3 requires Gateway
routing; use the Gateway path for those features.

<a id="5-supply-storage-credentials"></a>

### 6. Supply storage credentials

Create the object-storage bucket and credentials through your platform's
storage process or [Provider Storage](https://provider-storage.versioneer.at/1.0.0-rc.2/architecture/credential-strategy/#secret-contract).
Provider Datalab reads an existing input Secret with the same name as the
Datalab.

Place the Secret in `storage.secretNamespace`, or in the Datalab claim namespace
if that setting is absent. It must contain `AWS_ACCESS_KEY_ID` and
`AWS_SECRET_ACCESS_KEY`. The storage identity must permit bucket listing with
`s3:ListAllMyBuckets`. The endpoint must support path-style S3 requests.
For browser downloads, use an object-storage endpoint that recipients can reach.
The data browser returns signed storage URLs for file downloads.

With Provider Storage, create the `Storage` in the configured Secret namespace
and set `spec.principal` to the Datalab name. For example, a `Storage` in
`datalab` with principal `s-joe` publishes the Secret `datalab/s-joe`.
Datalab `workspace/s-joe` reads that Secret directly.

The examples use `s-joe-bucket` for Joe's data. The optional registry instead
needs a bucket named `s-joe`, matching the Datalab name, and permission
to read, write, list, delete, and use multipart uploads. Distribution uses its
standard object layout without an extra prefix or PVC. Disabling the registry
retains its S3 objects. The registry is disabled by default. Set
`registry.enabled: true` only when the platform provides this storage.

S3 exports can select any existing bucket that the source credentials can read.

For a manual setup, create the Secret with your credential values:

```bash
kubectl -n datalab create secret generic s-joe \
  --from-literal=AWS_ACCESS_KEY_ID='<KEY_ID>' \
  --from-literal=AWS_SECRET_ACCESS_KEY='<SECRET>'
```

Use the platform's Secret tools for shared installations. Keep live
credentials out of Git.

<a id="6-create-a-datalab"></a>

### 7. Create a Datalab

Follow [Create a workspace](create-workspace.md) to apply the input storage
Secret when needed, create the Datalab, and check its readiness. If step 6
already supplied the Secret, omit it from that guide's manifest. Return here
to check the provider installation.

<a id="7-check-the-installation"></a>

### 8. Check the installation

Check that provider and function revisions are healthy and that the
Datalab reports `Synced=True` and `Ready=True`:

```bash
kubectl get providers.pkg.crossplane.io
kubectl get providerrevisions.pkg.crossplane.io
kubectl get functions.pkg.crossplane.io
kubectl get functionrevisions.pkg.crossplane.io
kubectl get configurations.pkg.crossplane.io
kubectl get configurationrevisions.pkg.crossplane.io
kubectl get datalabs -n workspace
```

If reconciliation fails, read the Datalab conditions and events. Check that
the required APIs are served. The provider APIs used here are namespaced:

```bash
kubectl api-resources --api-group=kubernetes.m.crossplane.io
kubectl api-resources --api-group=keycloak.m.crossplane.io
kubectl api-resources --api-group=gateway.networking.k8s.io
kubectl api-resources --api-group=postgresql.cnpg.io
```

Before giving users access, [verify service access](usage_concepts.md#verify-service-access)
from the networks that will use the services.

## Optional configuration

Use the following sections for transfer settings, PostgreSQL, and backups.

### Large file transfers

`ingress.annotations` applies to both browser and registry Ingress objects. Set
upload limits and timeouts in the selected controller. The composition does
not add controller-specific annotations.

`httpRoute.timeouts` applies to browser, read-only S3, and registry backend rules.
Both timeouts default to one hour. If only `request` is set, `backendRequest`
uses that value. A nonzero backend timeout must not exceed a nonzero request
timeout. Use `0s` for both to disable these deadlines.

Gateway API has no standard body-size or buffering setting. Configure the
Gateway controller and any upstream load balancer to allow the required body
size, stream transfers, and permit long connections. The controller must
support HTTPRoute timeouts.

`oauth2Proxy.upstreamTimeout` defaults to one hour. It limits the wait for
packageR response headers after the request body is sent. It does not limit
the time to transfer the request or response body. Use `0s` to disable this
wait limit.

packageR permits all browser origins (`*`) for public catalog access.
To restrict origins, configure the Gateway to replace or remove backend CORS
headers and handle preflight requests. Adding a header does not restrict the
wildcard. Cookie-based cross-origin access needs a separate policy.

### EnvironmentConfig values and defaults

The [EnvironmentConfig reference](../reference-guides/environmentconfig.md)
contains lookup rules, named overrides, defaults, and field tables.
Set `datalab.responseTTL` in the environment to change the Python response TTL
without rebuilding a package.

<a id="named-environment-override"></a>
<a id="runtime-and-service-defaults"></a>
<a id="service-images"></a>
<a id="resource-quotas-and-container-defaults"></a>
<a id="identity-and-endpoints"></a>
<a id="storage-and-managed-stores"></a>
<a id="network-rules"></a>
<a id="secret-exports"></a>
<a id="network-access"></a>

### PostgreSQL controller

Install CloudNativePG before requesting a PostgreSQL store. Skip this step if
the platform will not offer PostgreSQL. Install the pinned
controller in `cnpg-system`, or set
`EnvironmentConfig.data.database.operatorNamespace` to its namespace. The
supplied provider RBAC must permit the `postgresql.cnpg.io` resources.
Use the intended platform kubeconfig and context in the install command.
Run it from the [release files](#get-release-files) directory.

```bash
chart="$(python3 scripts/components.py cnpg-chart)"
helm upgrade --install cnpg "${chart}" \
  --kubeconfig /path/to/platform.kubeconfig --kube-context platform \
  --namespace cnpg-system --create-namespace \
  --post-renderer scripts/components.py \
  --set fullnameOverride=cnpg --wait
```

### Volume snapshots

Volume backups run on the host and need a snapshot-capable CSI driver, its
snapshotter sidecar, the common snapshot controller, and the v1
`VolumeSnapshot`, `VolumeSnapshotContent`, and `VolumeSnapshotClass` CRDs. Create a matching `VolumeSnapshotClass` with `deletionPolicy: Delete`
so retention can remove old snapshots. The host must also serve
`ValidatingAdmissionPolicy` for the source PVC guards.

Configure the backup policy in EnvironmentConfig:

```yaml
data:
  volumes:
    storage: 1Gi
    storageClasses:
      allowed: [workspace-storage]
      default: workspace-storage
    snapshotClassName: workspace-snapshots
    schedule: '0 1 * * *'
    maxSnapshots: 2
```

The PVC's StorageClass and the VolumeSnapshotClass must use the same CSI driver.
No second PVC or StorageClass is needed for backups. The policy applies to named
volumes with `backups: true`. See [Backup policy](volumes.md#backup-policy)
for limits and failure handling.

See [Volume backup access in SECURITY.md](https://github.com/versioneer-tech/provider-datalab/blob/main/SECURITY.md#volume-backup-access)
for the required roles, API network access, and backup identity.

Test restore with the deployed CSI driver before relying on it. See
[Volumes](volumes.md) for status, recovery, and deletion.

If the platform runs Provider Datalab inside a virtual cluster, that cluster
must expose these APIs and classes and permit snapshot and restore operations.
For shared-node vCluster, enable `sync.toHost.volumeSnapshots`,
`sync.toHost.volumeSnapshotContents`, and `sync.fromHost.volumeSnapshotClasses`,
with the required syncer RBAC. CRDs and classes alone do not forward snapshot
requests. See [vCluster volume snapshots](https://www.vcluster.com/docs/vcluster/configure/sync/to-host/storage/volume-snapshots).

This is separate from the virtual clusters declared in `spec.vclusters`.
Named Datalab volume backups run on their host; the generated virtual clusters
do not enable snapshot synchronization.
