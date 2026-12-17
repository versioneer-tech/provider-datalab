# Managed services

Add managed services to an existing Datalab by updating its `spec` through
the host API. PostgreSQL, Valkey, named volumes, and virtual clusters are
requested separately. A database or cache needs no virtual cluster.

The data browser and optional registry use the Datalab's object storage.
Their availability comes from the platform's EnvironmentConfig settings.
You can use:

- [PostgreSQL](#postgresql) databases.
- [Valkey](#valkey) for key-value storage and caching.
- [Persistent volumes](volumes.md) for application data.
- [Data and sharing](#data-and-sharing) through a file browser.
- [An OCI registry](#oci-registry) for container images.

The platform automatically backs up PostgreSQL, Valkey, and named volumes
when you set `backups: true` on each entry. See [Backups](#backups) for the
schedule, retention, and recovery limits.

[Create a workspace](create-workspace.md) first. Merge the `spec` blocks below
into its manifest and apply it again. Keep the entries for existing services.

## Service namespace and storage

The provider creates a namespace with the Datalab name. The data browser,
registry, managed stores, and virtual cluster control planes run there. Quotas and
network policies come from EnvironmentConfig. A host ResourceQuota bounds the
team's CPU, memory, and storage; one LimitRange supplies missing container
requests and limits. These controls also apply to virtual cluster workloads.
Connection Secrets are published in the Datalab claim namespace. The data browser and
registry use a separate storage-only Secret in the service namespace.

## Volumes

Use `spec.volumes` for named PVCs with optional CSI snapshots in the Datalab
service namespace. They remain when a virtual cluster stops or is removed.
Add `volumeBindings` to a virtual cluster to expose a named volume as a PVC in
one virtual namespace. Application Pods mount that PVC. See
[Volumes](volumes.md) for bindings, status, restore, and deletion.

Workloads can create their own PVCs through the virtual cluster's Kubernetes
API. Arrange backups for those PVCs separately. Managed databases use the
backup settings below.

## PostgreSQL

Use `spec.stores` with `type: postgres` to request a PostgreSQL instance and its logical databases:

```yaml
spec:
  stores:
    pg0:
      type: postgres
      names:
      - dev
      - prod
      storage: 1Gi
      backups: true
```

This creates the `postgres-pg0` cluster with `dev` and `prod` databases. The
CloudNativePG controller manages the database Pods, credentials, and configured backups.
Stopping an application does not stop the database.
Find the ready `postgres` connection named `pg0` in `status.connections`.
Its referenced Secret supplies `host`, `port`, `user`, `password`, `dbname`,
`uri`, and JSON `names`. Select `dev` or `prod` explicitly in your client;
`dbname` and `uri` can select the administrative `postgres` database.

The additional `<datalab>-postgres-pg0` Secret in the claim namespace supplies
`dev_url` and `prod_url`. When the platform enables an external TLSRoute,
it also supplies `dev_url_external` and `prod_url_external`.
URL keys use lowercase database names with punctuation replaced by underscores.
Names in one instance must produce distinct keys; `Sales Data` and `sales-data`
cannot be declared together. With an external TLSRoute, the combined
`<store>-<datalab>` hostname label must fit in 63 characters, and the complete
hostname must fit in 253 characters. Shorten either name or the platform domain
if provisioning reports an invalid hostname.
External connections require a client that supports direct TLS with SNI.

### Connect from a workload

First wait for the `pg0` connection to report `ready: true` in
`status.connections`. Then add a [Secret binding](connections.md#bind-a-connection)
to deliver its credentials into the application's virtual namespace. The
connection uses the administrative `postgres` account. Create an application
account and suitable grants for a persistent workload. See
[credential access](https://github.com/versioneer-tech/provider-datalab/blob/main/SECURITY.md#credential-access)
before giving applications database credentials.

See [Additional services](additional_services.md#postgresql-with-psql) for a
psql example.

## Valkey

Use the same `stores` map for Valkey:

```yaml
spec:
  stores:
    cache:
      type: valkey
      names: [sessions, jobs]
      storage: 1Gi
      backups: true
```

Each outer name identifies one service instance and its status connection.
Use separate entries for independent Valkey instances; adding `names` only
adds prefixes within the same instance.
The service type cannot change for an existing instance.
The `type` field uses the same value as `status.connections[].type`.
`names` defaults to `[default]`. PostgreSQL uses database names.
Valkey uses key prefixes with a final colon: `sessions:` and `jobs:` in this
example. Clients must add the selected prefix to each key. The names share
instance credentials; prefixes do not restrict access.

Valkey runs as one StatefulSet with persistent storage. Its `maxmemory` is
256 MiB within a 512 MiB container limit. The `noeviction` policy rejects new
writes at that limit. This leaves memory for persistence work. The AOF log is
flushed every second. A crash can lose recent writes that have not reached durable storage.
The data PVC is managed separately from the StatefulSet. Increase `storage`
when its StorageClass supports volume expansion. Shrinking a PVC is not supported.
Valkey needs no separate database operator. Read `url` from
`<datalab>-valkey-cache` in the claim namespace;
its `redis://` scheme works with Redis-compatible clients.
The `valkey` connection named `cache` in `status.connections` references a
Secret with `user`, `password`, JSON `names`, and JSON `prefixes`. For its
host, port, and URL, use the additional Secret above.

Clients must reload connection values after credentials change. See
[connections and Secret bindings](connections.md) for discovery and selected
credential delivery into virtual namespaces.

## Backups

Set `backups: true` on a `spec.stores` or `spec.volumes` entry to enable CSI
snapshots. The default is `false`. No backup PVC or backup size is required.
Before enabling backups, check that the host
[snapshot setup](installation.md#volume-snapshots) is complete.

| Resource | Capture | Default retention |
| --- | --- | --- |
| PostgreSQL | Native CloudNativePG cold snapshot. The single instance stops reads and writes during capture. | Platform cleanup policy; seven days is the recommended example. |
| Valkey | Pause writes, wait for `BGSAVE`, then snapshot the data PVC. Writes pause for at most 11 minutes, including time to save and capture. | Four completed snapshots per data PVC UID. |
| Named volume | Snapshot the bound PVC. The application must flush or pause writes when needed. | Two completed snapshots per PVC UID. |

The default schedule is daily at 01:00 UTC. EnvironmentConfig sets each
schedule and snapshot class. PostgreSQL uses a native `ScheduledBackup`;
the platform manages retention. Valkey and named volumes use a retention count
and remove older points only after a new capture is ready and passes its
consistency checks. These backups have no continuous WAL
archive or point-in-time recovery. A stalled CSI request can keep PostgreSQL
paused until the storage fault is resolved. Back up Kubernetes metadata and
credentials separately.

Set `backups: false` to remove the schedule and keep completed recovery points.
Platform retention still applies to PostgreSQL backups.
Enabling or disabling Valkey backups restarts its Pod to change the backup ACL.
Namespace deletion can remove snapshots and their stored data. As the platform
operator, monitor failed backups and snapshot readiness through the host API,
test restores, and arrange an independent recovery copy.

### PostgreSQL snapshot access

Install the [snapshot prerequisites](installation.md#volume-snapshots)
before enabling backups. CloudNativePG manages native `ScheduledBackup`
resources. The provider checks the selected snapshot class and its `Delete`
policy. `database.schedule` uses six-field CNPG cron, including seconds;
see [CNPG backups](https://cloudnative-pg.io/docs/1.30/backup/).

The Cluster owns each Backup, which owns its VolumeSnapshots. Deleting a
Backup removes its snapshots. Disabling backups removes the schedule;
platform retention still applies to completed snapshots. Namespace deletion
removes these resources. Storage outside that namespace needs a separate
platform backup policy.

#### PostgreSQL retention with Kyverno

CloudNativePG does not prune volume snapshots. Configure platform retention
before use. The [retention example](https://github.com/versioneer-tech/provider-datalab/blob/main/examples/postgres-retention.yaml) uses Kyverno's
[NamespacedDeletingPolicy](https://kyverno.io/docs/policy-types/deleting-policy/)
to remove completed cold Backups older than seven days. Kubernetes then removes
their owned snapshots. It checks once an hour and does not target other stores.

Use a Kyverno installation that serves `policies.kyverno.io/v1`
`NamespacedDeletingPolicy`. Replace `s-jim`, `postgres-pg0`, and
`postgres-snapshot-pg0` with the Datalab namespace, native cluster name, and
schedule name. Replace the RoleBinding subject with the installed cleanup
controller's ServiceAccount and namespace. This grants additional Backup access
only in the selected namespace. Provider Datalab does not install Kyverno or
this policy.

This policy uses age, not a count or the time of the last successful backup.
Long backup failures can leave no recovery point after seven days. Monitor
failed backups and disable cleanup during recovery. Test the policy with the
platform's Kyverno version before enabling deletion.

### Store removal

Removing a store entry removes its managed resources. For Valkey, this also
deletes the data PVC. Removing only a PostgreSQL database name removes its
managed declaration; it does not delete
the SQL database or its tables. Valkey prefixes are client settings, so removing
a prefix does not delete matching keys. Check that applications no longer use
an entry before removing it.

### Restore a managed store

Restore into a separate instance and check its data before directing
applications to it. Recovery needs host API access and depends on the store
type. Follow [managed-store recovery](store-recovery.md) for PostgreSQL and
Valkey, or [volume recovery](volumes.md#restore-into-a-new-volume).

## Data and sharing

The data browser, packageR, provides access to the Datalab's object storage.
Configure a permanent authenticated browser address through
[Service addresses](installation.md#service-addresses). Without one,
the browser accepts trusted callers inside the service namespace.

Find the browser address in `status.data.url` and check `status.data.ready`.
The address is published during provisioning and is absent when the browser or
permanent HTTP routing is disabled. Internal access can be ready without a URL.
`status.data.enabled` reports service availability, and `status.data.readOnly`
reports the configured browser mode. Storage IAM can further restrict access.
Readiness checks current resources; it does not verify public DNS, TLS, login,
or access to each storage object.

The workspace file browser requires sign-in. Share individual files through
temporary download URLs, or declare read-only [S3 exports](s3-exports.md)
for selected buckets and prefixes. Private shares require the export role;
public shares permit anonymous reads. Recipients need no workspace membership.

Set service availability and read-only permissions through
[EnvironmentConfig](../reference-guides/environmentconfig.md#runtime-and-service-defaults). Storage
IAM limits every request. For read-only access with AWS tools, see
[S3 client access](s3-exports.md#read-an-export).

### Sharing data with the world

Declare an export named `public` with `public: true` and a source that selects
the shared bucket and prefix. Follow [S3 exports](s3-exports.md)
to declare it, find its address, and check anonymous access.
For `s-joe`, browser path `/s-joe-bucket/public/results.csv`
means bucket `s-joe-bucket` and object key `public/results.csv`:
`s3://s-joe-bucket/public/results.csv`. Select bucket `s-joe-bucket` and prefix
`public/` in the export. A folder name alone does not make data public.

Upload files through the data browser when write access is allowed, or use
your storage tools. The backend bucket can remain private.

## OCI registry

Enable the registry and its public route through
[EnvironmentConfig](../reference-guides/environmentconfig.md#runtime-and-service-defaults). For Datalab
`s-joe` with domain `lab.acme.com`, its address is
`https://s-joe.lab.acme.com/v2/`. Use the ready `registry` connection named
`primary` in `status.connections` to find its endpoint and Secret. Enter that
Secret's `user` and `password` at the Docker login prompt:

```bash
docker login s-joe.lab.acme.com
docker tag example:latest s-joe.lab.acme.com/team/example:latest
docker push s-joe.lab.acme.com/team/example:latest
```

Replace the hostname with your published endpoint and `example:latest` with
an image that exists locally.
Docker login and image references use the hostname without `/v2/`.
Images use bucket `s-joe`, whose name must match the Datalab. This is separate
from the examples' data bucket, `s-joe-bucket`. Images remain when the registry
is disabled.
Disable the registry through EnvironmentConfig when it is no longer needed.

## Examples

The named users must exist in Keycloak and their storage Secrets must exist
before you apply these manifests in your claim namespace.

| Manifest | Environment | Use |
| --- | --- | --- |
| [Joe](https://github.com/versioneer-tech/provider-datalab/blob/main/examples/base/001-lab.yaml) | `datalab` | S3 exports, a virtual cluster, a bound host volume, and PostgreSQL. |
| [Jim, John, and Jane](https://github.com/versioneer-tech/provider-datalab/blob/main/examples/base/002-lab.yaml) | `datalab` | Shared PostgreSQL and Valkey stores; John has the Datalab admin role. |
| [Jane](https://github.com/versioneer-tech/provider-datalab/blob/main/examples/base/003-lab.yaml) | `datalab-custom` | A private export, a virtual cluster with service Secret bindings, a bound host volume, PostgreSQL, and the shared registry. |
| [John](https://github.com/versioneer-tech/provider-datalab/blob/main/examples/base/004-lab.yaml) | `datalab-custom` | A public export, read-only data browser, custom connections, and namespace policy. |

The [environment examples](https://github.com/versioneer-tech/provider-datalab/blob/main/tests/environmentconfig.yaml)
show the two configurations. `datalab-custom` demonstrates a read-only data browser,
custom quotas and StorageClasses, Pod security, named virtual clusters,
Gateway routing for explicit S3 exports, and
internal network rules. Adapt these settings to your platform's access policy.
Use `spec.environmentName` for a named override. See
[environment setup](installation.md#4-set-the-shared-environment).

## Check provisioning

Check the Datalab conditions after applying a resource:

```bash
kubectl get datalabs -n workspace
kubectl describe datalab s-joe -n workspace
```

`Synced=True` means the composition reconciled. `Ready=True` means its
resources report ready. Read the conditions and events if either is false.
PVC references, phases, and backup counts are in `status.volumes`.
Service connections and public virtual cluster profiles are in
`status.connections`.
Read each connection through its `secretRef`.
Export visibility, addresses, and protocol readiness are in `status.exports`.
Browser availability, mode, address, and readiness are in `status.data`.

For connection fields and readiness, see the
[API reference](../reference-guides/api.md#datalabstatusconnectionsindex).
[OAuth2 discovery](authentication.md#oauth2-discovery) lists the Datalab client
separately in `status.oauth2`.

| Symptom | Check next |
| --- | --- |
| `Synced=False` | Read the condition message for missing EnvironmentConfig fields, provider permissions, or APIs. Check provider and function health in [installation checks](installation.md#8-check-the-installation). |
| `Ready=False` after `Synced=True` | Inspect Pods and events in host namespace `s-joe`. Check scheduling, image pulls, storage, and the affected service's [health checks](../reference-guides/health-checks.md). |
| A PVC stays Pending | Check its StorageClass and events. `WaitForFirstConsumer` needs a workload mount; a quota or provisioning error needs operator action. |
| Browser login fails | Check the issuer, callback URL, DNS, TLS, and the selected Ingress or Gateway route. See [service addresses](installation.md#service-addresses). |
| Virtual cluster's Kubernetes API denies a request | Check the selected token role, audience, and Kubernetes RBAC in [virtual cluster access](vcluster-access.md#roles-and-profiles). |
| A bound connection Secret is absent | Check source readiness in `status.connections` and target delivery in [Secret bindings](connections.md#bind-a-connection). |
| An export is ready but a read fails | Check the recipient's export role, source bucket permissions, and catalog path in [S3 exports](s3-exports.md). |

### Verify service access

After the Datalab is ready, use the published connection and run a client
request from the network that will use each service. For virtual clusters,
follow [Run your first workload](../tutorials/first-workload.md) to check login,
workload deployment, and volume persistence.

To check the data browser's S3 backend, configure an AWS CLI profile named
`s-joe` with the [input storage Secret](installation.md#6-supply-storage-credentials),
the storage region, and path-style addressing. From a network that can reach
the storage endpoint, replace the example URL and list buckets:

```bash
aws --profile s-joe --endpoint-url https://s3.acme.com s3api list-buckets --query 'Buckets[].Name'
```

Confirm that the workspace bucket, `s-joe-bucket` in this guide, appears. If the
request fails, check DNS, TLS, the endpoint, the credentials, and permission to
list buckets.
