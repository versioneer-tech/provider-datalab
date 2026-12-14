# Restore a managed store

Use the host API to restore into a separate service, then check its data before
directing applications to it. Check that the host has the required
[snapshot infrastructure](installation.md#volume-snapshots).
This procedure changes store resources directly in the Datalab service namespace;
it needs host permissions beyond updating the Datalab resource.
Use Bash, kubectl, and jq with the selected host context.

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
to confirm the recovery point belongs to the intended store. Read its source
PVC's StorageClass and the source StatefulSet's image:

```bash
snapshot=your-valkey-snapshot
source_pvc="$(kubectl -n s-joe get volumesnapshot "$snapshot" \
  -o jsonpath='{.spec.source.persistentVolumeClaimName}')"
kubectl -n s-joe get pvc "$source_pvc" \
  -o jsonpath='{.spec.storageClassName}{"\n"}'
kubectl -n s-joe get statefulset valkey-cache \
  -o jsonpath='{.spec.template.spec.containers[0].image}{"\n"}'
```

For store `cache`, save the following as `valkey-recovered.yaml`. Set the
snapshot name, source image and StorageClass, and a size at least as large as
`status.restoreSize`. Use new resource names if these already exist.
Store entries have no `restoreFrom` field; this PVC is managed by the operator.

```yaml
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: valkey-recovered
  namespace: s-joe
spec:
  accessModes: [ReadWriteOnce]
  storageClassName: __SOURCE_STORAGE_CLASS__
  resources:
    requests:
      storage: "__RESTORE_SIZE__"
  dataSource:
    apiGroup: snapshot.storage.k8s.io
    kind: VolumeSnapshot
    name: __VALKEY_SNAPSHOT__
---
apiVersion: v1
kind: Pod
metadata:
  name: valkey-recovered
  namespace: s-joe
spec:
  restartPolicy: Never
  automountServiceAccountToken: false
  securityContext:
    runAsNonRoot: true
    runAsUser: 1000
    runAsGroup: 1000
    fsGroup: 1000
    seccompProfile:
      type: RuntimeDefault
  containers:
  - name: valkey
    image: __SOURCE_VALKEY_IMAGE__
    command: [sh, -ec, "sleep 3600"]
    securityContext:
      allowPrivilegeEscalation: false
      capabilities:
        drop: [ALL]
    resources:
      requests: {cpu: 100m, memory: 128Mi}
      limits: {cpu: '1', memory: 512Mi}
    volumeMounts:
    - name: data
      mountPath: /data
  volumes:
  - name: data
    persistentVolumeClaim:
      claimName: valkey-recovered
```

Apply the resources and wait for the recovery Pod:

```bash
kubectl apply -f valkey-recovered.yaml
kubectl -n s-joe wait pod/valkey-recovered --for=condition=Ready --timeout=10m
```

Use a key and expected value known to exist before the snapshot. Replace
`__KNOWN_KEY__` and `__EXPECTED_VALUE__` below. This check uses only the new
PVC. It loads the RDB first because old AOF files can contain a different
recovery point, then builds a new AOF and tests a restart:

```bash
kubectl -n s-joe exec -i valkey-recovered -- sh -e <<'EOF'
valkey-check-rdb /data/dump.rdb
rm -rf /data/appendonlydir
start_valkey() {
  valkey-server --bind 127.0.0.1 --dir /data --appendonly "$1" --save '' \
    --daemonize yes --logfile /tmp/valkey.log --pidfile /tmp/valkey.pid
  for attempt in $(seq 1 30); do
    if valkey-cli ping >/dev/null 2>&1; then break; fi
    sleep 1
  done
  test "$(valkey-cli ping)" = PONG
}
trap 'valkey-cli shutdown nosave' EXIT
start_valkey no
test "$(valkey-cli --raw GET '__KNOWN_KEY__')" = '__EXPECTED_VALUE__'
valkey-cli SET recovery-check:marker restored
valkey-cli CONFIG SET appendonly yes
for attempt in $(seq 1 120); do
  info="$(valkey-cli INFO persistence | tr -d '\r')"
  if printf '%s\n' "$info" | grep -qx 'aof_rewrite_in_progress:0' &&
     printf '%s\n' "$info" | grep -qx 'aof_rewrite_scheduled:0' &&
     printf '%s\n' "$info" | grep -qx 'aof_last_bgrewrite_status:ok'; then break; fi
  sleep 1
done
printf '%s\n' "$info" | grep -qx 'aof_rewrite_in_progress:0'
printf '%s\n' "$info" | grep -qx 'aof_rewrite_scheduled:0'
printf '%s\n' "$info" | grep -qx 'aof_last_bgrewrite_status:ok'
valkey-cli shutdown
start_valkey yes
test "$(valkey-cli --raw GET '__KNOWN_KEY__')" = '__EXPECTED_VALUE__'
test "$(valkey-cli --raw GET recovery-check:marker)" = restored
printf 'Recovery and AOF restart passed\n'
EOF
```

After the check passes, remove the diagnostic Pod and keep the recovered PVC:

```bash
kubectl -n s-joe delete pod valkey-recovered
```

This does not replace `spec.stores.cache` or its published connection. Before
using the recovered data, configure a service with authentication, connection
credentials, and backups. Never change the source PVC during recovery. See
[Valkey persistence](https://valkey.io/topics/persistence/).

## Named volumes

See [volume recovery](volumes.md#restore-into-a-new-volume).
