# Restore a managed store

This is an operator procedure using the host API. Restore into a separate
service and check its data before directing applications to it. The platform
must provide [snapshot infrastructure](installation.md#volume-snapshots).

## PostgreSQL

PostgreSQL recovery uses the completed CNPG Backup and its snapshots.
Keep the required Kubernetes metadata and credentials in a separate backup.

## Valkey

Select a ready snapshot with label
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

## Named volumes

See [volume recovery](volumes.md#restore-into-a-new-volume).
