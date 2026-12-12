# ADR-002: Provide Managed Database Services

> Written: 10.12.2025. Revised: 25.11.2026.

## Status

Accepted.

## Context

Teams need databases and caches without managing their servers and backup
jobs. The platform operator controls storage, access, maintenance, and recovery.

## Decision

### Offer services through Datalab

Use the [Datalab API](0001-use-the-datalab-crd-as-the-workspace-contract.md)
to request these managed services:

| Capability | Service | Datalab field |
| --- | --- | --- |
| Relational database with SQL and transactions | PostgreSQL | `spec.stores` with `type: postgres` |
| Key-value store and cache | Valkey | `spec.stores` with `type: valkey` |

Crossplane creates the service resources. CloudNativePG manages PostgreSQL;
Kubernetes manages the single-instance Valkey StatefulSet. Services belong to
the Datalab and continue to run when an application stops. `status.connections`
reports connection metadata and credential Secret references.

### Keep user configuration small

Users select a service type, name its instance and logical databases or key
prefixes, and set the data storage size. PostgreSQL, Valkey, and named volumes
use `backups: true` to enable CSI snapshots. Backups default to disabled and
need no backup volume size.

CloudNativePG coordinates cold PostgreSQL snapshots. Valkey pauses writes and
saves its RDB file before snapshot capture. Named volumes use CSI snapshots;
applications must arrange any required flush or write pause. The
[backup guide](../how-to-guides/usage_concepts.md#backups) defines schedules,
retention, and recovery. A data volume alone is not a backup.

Users configure the Datalab resource. Crossplane owns the generated resources
and can replace manual changes during reconciliation.

### Assign service operations to the platform operator

Users own their application data, schemas, queries, and requested capacity.
The platform operator owns service deployment, supported configurations,
upgrades, storage classes, access controls, and operational support. Operator
settings come from the platform's
[EnvironmentConfig](../reference-guides/environmentconfig.md#runtime-and-service-defaults).

For enabled backups, the operator must monitor failures and available space,
test restores, and provide a recovery procedure. Users do not need to manage
backup tools or database operator resources.

### Define the guarantees for each offered service

The operator must define the supported availability, backup retention,
acceptable data loss, recovery time, and data deletion rules. These guarantees
depend on the deployed service, storage, and tested recovery procedure.
Enabling snapshots alone does not establish them.

The service API provides consistent provisioning, persistent storage, and
connection settings. High availability, recovery after loss of the cluster,
and backup retention after Datalab deletion need separate operator provisions.

## Consequences

- Users can request common data services and backups through one resource,
  without a separate database deployment or backup workflow.
- The platform operator has clear responsibility for operations and the
  guarantees offered to users.
- Service data is independent of application state. Its retention still depends
  on Datalab deletion and storage reclaim rules.
- Users select from supported service settings. Other database products or
  configurations need a separate platform decision.
