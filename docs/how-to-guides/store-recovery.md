# Restore a managed store

Use the host API to restore into a separate service, then check its data before
directing applications to it. Check that the host has the required
[snapshot infrastructure](installation.md#volume-snapshots).
This procedure changes store resources directly in the Datalab service namespace;
it needs host permissions beyond updating the Datalab resource.

## PostgreSQL

PostgreSQL recovery uses the completed CNPG Backup and its snapshots.
Keep the required Kubernetes metadata and credentials in a separate backup.

The following example restores `postgres-pg0` in `s-joe` into a separate
cluster, `postgres-recovered`. It assumes the source cluster and its cold
snapshot still exist. Keep the source Backup and prevent its retention policy
from deleting it during recovery.

List the backups and inspect the one you want to restore:

```bash
kubectl -n s-joe get backups.postgresql.cnpg.io -l cnpg.io/cluster=postgres-pg0
backup=your-completed-backup
kubectl -n s-joe get backup.postgresql.cnpg.io "$backup" -o yaml
```

Check `status.phase: completed`, `spec.method: volumeSnapshot`, and
`spec.online: false`. Under `status.snapshotBackupStatus.elements`, use the
snapshot whose `type` is `PG_DATA`. Set its name below:

```bash
snapshot=your-pg-data-snapshot
kubectl -n s-joe wait volumesnapshot/"$snapshot" \
  --for=jsonpath='{.status.readyToUse}'=true --timeout=5m
kubectl -n s-joe get volumesnapshot "$snapshot" \
  -o jsonpath='{.status.restoreSize}{"\n"}'
kubectl -n s-joe get cluster.postgresql.cnpg.io postgres-pg0 \
  -o jsonpath='{.spec.imageName}{"\n"}{.spec.storage}{"\n"}{.spec.bootstrap.initdb}{"\n"}'
```

Save this as `postgres-recovered.yaml`. Use the source image and StorageClass,
the selected snapshot, and a size at least as large as `restoreSize`.
Keep the size in quotes, including when `restoreSize` is a byte count.
Keep the original bootstrap database and owner; the
[managed-service example](usage_concepts.md#postgresql) uses `dev` and `datalab`.
The snapshot restores the whole instance, including its other databases.

```yaml
apiVersion: postgresql.cnpg.io/v1
kind: Cluster
metadata:
  name: postgres-recovered
  namespace: s-joe
spec:
  instances: 1
  imageName: __SOURCE_POSTGRES_IMAGE__
  enableSuperuserAccess: true
  storage:
    size: "__RESTORE_SIZE__"
    storageClass: __SOURCE_STORAGE_CLASS__
  bootstrap:
    recovery:
      database: dev
      owner: datalab
      volumeSnapshots:
        storage:
          name: __PG_DATA_SNAPSHOT__
          kind: VolumeSnapshot
          apiGroup: snapshot.storage.k8s.io
```

Copy the source cluster's network policy for the recovery cluster so that
CloudNativePG can manage it. This command needs `jq`:

```bash
kubectl -n s-joe get networkpolicy postgres-pg0 -o json | \
  jq '{apiVersion, kind,
       metadata: {name: "postgres-recovered", namespace: .metadata.namespace}, spec}
      | .spec.podSelector = {matchLabels: {"cnpg.io/cluster": "postgres-recovered"}}' | \
  kubectl apply -f -
kubectl apply -f postgres-recovered.yaml
kubectl -n s-joe wait cluster.postgresql.cnpg.io/postgres-recovered \
  --for=condition=Ready --timeout=15m
kubectl -n s-joe exec postgres-recovered-1 -c postgres -- psql -d dev -c '\dt'
```

Check known records from before the backup, not only readiness or table names.
Write a test record in the recovered database and confirm that the source is
unchanged. This cold snapshot restores the capture point; it supplies no WAL
archive for recovery to a later time.

The recovered cluster is managed directly by the operator. It does not replace
`spec.stores.pg0` or change the Datalab's published connection. CloudNativePG
creates separate connection Secrets for it. Configure application credentials,
backups, and any [custom connection binding](connections.md#custom-connections)
before directing workloads to the recovered service. See
[CloudNativePG recovery](https://cloudnative-pg.io/docs/1.30/recovery/) for other
recovery layouts.

## Valkey

Select a ready snapshot with label
`datalabs.versioneer.at/valkey-snapshot-verified: "true"`. The Job sets this label
after checking that the server stayed unchanged and writes stayed paused.
An interrupted capture without this label is removed by the next run.
Inspect the snapshot in the Datalab service namespace:

```bash
kubectl -n s-joe get volumesnapshots \
  -l datalabs.versioneer.at/valkey-snapshot-verified=true
kubectl -n s-joe get volumesnapshot your-valkey-snapshot -o yaml
```

Check `status.readyToUse`, `status.restoreSize`, and `spec.source.persistentVolumeClaimName`
to confirm the recovery point belongs to the intended store. Create a new PVC
in the same namespace, with the source StorageClass and sufficient capacity.
Set its `spec.dataSource` to that `VolumeSnapshot` in API group
`snapshot.storage.k8s.io`. Store entries have no `restoreFrom` field; this is
an operator-managed recovery PVC.

Validate `/data/dump.rdb` with `valkey-check-rdb` from the source Valkey image.
Start an isolated Valkey process, bound to loopback, with that PVC mounted at
`/data`, `--dir /data`, and `--appendonly no` to load the saved RDB. Valkey normally
prefers AOF files, which can represent a different recovery boundary. On the
restored PVC, remove the old `appendonlydir`, then use `CONFIG SET appendonly yes`
to build a new AOF. In `INFO persistence`, wait for `aof_rewrite_in_progress:0`
and `aof_last_bgrewrite_status:ok`. Check known keys, then restart with AOF
enabled and read those keys again. Keep the recovered PVC after the check;
removing a diagnostic Pod need not remove its data. Never change the source PVC
during recovery. See
[Valkey persistence](https://valkey.io/topics/persistence/).

## Named volumes

See [volume recovery](volumes.md#restore-into-a-new-volume).
