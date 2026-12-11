# Managed services

A `Datalab` resource defines the users, persistent volumes, and services for a team.
The operator supplies the shared storage, identity, and network settings.

In addition to a [virtual cluster](vcluster.md), you can request:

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
host namespace. They remain when a virtual cluster stops or is removed.
Add `volumeBindings` to a virtual cluster to expose a named volume as a PVC in
one virtual namespace. Applications use the virtual API to mount it. See
[Volumes](volumes.md) for bindings, status, restore, and deletion.

Workloads can create their own PVCs through the virtual API. Arrange backups
for those PVCs separately. Managed databases use the backup settings below.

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

This creates the `postgres-pg0` cluster with `dev` and `prod` databases. The PostgreSQL
operator manages the database Pods, credentials, and configured backups.
Stopping an application does not stop the database.
Find the ready `postgres` connection named `pg0` in `status.connections`.
Its referenced Secret supplies `host`, `port`, `user`, `password`, `dbname`,
`uri`, and JSON `names`. Select `dev` or `prod` explicitly in your client;
`dbname` and `uri` can select the administrative `postgres` database.

The additional `<datalab>-postgres-pg0` Secret in the claim namespace supplies
`dev_url` and `prod_url`. When the platform enables an external TLSRoute,
it also supplies `dev_url_external` and `prod_url_external`.
External connections require a client that supports direct TLS with SNI.

### Connect from a workload

Use a [Secret binding](connections.md#bind-a-connection) to make the PostgreSQL
connection available in a virtual namespace. See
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
The platform must meet the [snapshot prerequisites](installation.md#volume-snapshots).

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
Namespace deletion can remove snapshots and their stored data. The platform
must monitor failed backups and snapshot readiness, test restores, and arrange an
independent recovery copy.

### Store removal

Removing a store entry removes its managed resources. For Valkey, this also
deletes the data PVC. Removing only a PostgreSQL database name removes its
managed declaration; it does not delete
the SQL database or its tables. Valkey prefixes are client settings, so removing
a prefix does not delete matching keys. Check that applications no longer use
an entry before removing it.

### Restore a managed store

Restore into a separate service and check its data
before use. PostgreSQL recovery uses the completed CNPG Backup and its snapshots.
Keep the required Kubernetes metadata and credentials in a separate backup.

For Valkey, select a ready snapshot with label
`datalabs.versioneer.at/valkey-snapshot-verified: "true"`. The Job sets this label
after checking that the server stayed unchanged and writes stayed paused.
An interrupted capture without this label is removed by the next run.
Create a new PVC from that snapshot. Validate `/data/dump.rdb`
with `valkey-check-rdb`. Start an isolated Valkey process with that PVC mounted at
`/data`, `--dir /data`, and `--appendonly no` to load the saved RDB. Valkey normally
prefers AOF files, which can represent a different recovery boundary. On the
restored PVC, remove the old `appendonlydir`, then use `CONFIG SET appendonly yes`
to build a new AOF. Wait for the rewrite to finish and verify a restart with
AOF enabled. Never change the source PVC during recovery. See
[Valkey persistence](https://valkey.io/topics/persistence/).

For named volumes, see [volume recovery](volumes.md#restore-into-a-new-volume).

## Data and sharing

The data browser, packageR, provides access to the Datalab's object storage.
Configure a permanent authenticated browser address through
[Service addresses](installation.md#service-addresses). Without one,
the browser accepts trusted callers inside the service namespace.

The file browser requires sign-in. Share individual files through temporary
download URLs, or folders through public share links. Recipients do not need
a Datalab account.

Set service availability and read-only permissions through
[EnvironmentConfig](installation.md#runtime-and-service-defaults). Storage
IAM limits every request. For read-only access with AWS tools, see
[S3 client access](s3-access.md).

### Sharing data with the world

Put files under `public/` in the bucket named after your Datalab, then send
the public share link. For `s-joe`, browser path `/s-joe/public/results.csv`
means bucket `s-joe` and object key `public/results.csv`:
`s3://s-joe/public/results.csv`. A folder named `public` elsewhere is not
shared automatically.

Public sharing needs a permanent data browser address. Download URLs also use the
object-storage endpoint, which recipients must be able to reach. Upload files
through the data browser when write access is allowed, or use your storage tools.
Anyone with the link can browse and download those files without signing in.

## OCI registry

Enable the registry and its public route through
[EnvironmentConfig](installation.md#runtime-and-service-defaults). For Datalab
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
Images use the Datalab's S3 bucket and remain in storage when the registry is disabled.
Disable the registry through EnvironmentConfig when it is no longer needed.

## Examples

The named users must exist in Keycloak and their storage Secrets must exist
before you apply these manifests in your claim namespace.

| Manifest | Environment | Use |
| --- | --- | --- |
| [Joe](https://github.com/versioneer-tech/provider-datalab/blob/main/examples/base/001-lab.yaml) | `datalab` | S3 exports, a virtual cluster, a bound host volume, and PostgreSQL. |
| [Jim, John, and Jane](https://github.com/versioneer-tech/provider-datalab/blob/main/examples/base/002-lab.yaml) | `datalab` | Shared PostgreSQL and Valkey stores; John has the Datalab admin role. |
| [Jane](https://github.com/versioneer-tech/provider-datalab/blob/main/examples/base/003-lab.yaml) | `datalab-custom` | A virtual cluster with service Secret bindings, a bound host volume, PostgreSQL, and the shared registry. |
| [John](https://github.com/versioneer-tech/provider-datalab/blob/main/examples/base/004-lab.yaml) | `datalab-custom` | Read-only data browser, custom connections, and namespace policy. |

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
Service connections and public virtual API profiles are in `status.connections`.
Read each connection through its `secretRef`.

For connection fields and readiness, see the
[API reference](../reference-guides/api.md#datalabstatusconnectionsindex).
[OAuth2 discovery](authentication.md#oauth2-discovery) lists the Datalab client
separately in `status.oauth2`.
