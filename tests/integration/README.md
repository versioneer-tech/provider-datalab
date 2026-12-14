# Integration tests

Run the [unit suite](../../CONTRIBUTING.md#checks) first. Then use the dedicated
`provider-datalab-it` Kind cluster or an existing test cluster. Every Kubernetes
and Helm call uses an explicit kubeconfig and context.

Setup installs Crossplane and dependencies, applies the current XRD and
Composition, and waits for the Datalab schema. Disposable MinIO supplies object
storage. See the [Helm values](../../deploy/crossplane-values.yaml) and
[dependency versions](../../docs/how-to-guides/installation.md#dependency-baseline).

## Select a cluster

Kind setup installs NetworkPolicy enforcement, a snapshot-capable CSI driver,
its snapshotter sidecar, a snapshot controller, and the three snapshot CRDs.
The [Kind config](manifests/kind.yaml) pins the Kubernetes image.
These capabilities are required in Kind, both locally and in GitHub Actions.
An unsuccessful Kind capability check fails the run.

On existing targets, capability probes determine which checks can run. Missing
capabilities produce a `SKIPPED` result with a reason. Other checks continue.

Snapshot checks require a matching StorageClass and VolumeSnapshotClass with
`Delete` policy, the snapshot APIs, and snapshot management permissions. The
probe checks access for the test identity, Crossplane, and the Kubernetes
provider. Supply `--snapshot-class` to enable it. Without that option, snapshot
checks are skipped on existing targets; the volume profile is skipped in full.
Valkey still checks service access and connection publication. With that option, failed snapshot
prerequisites stop the run.
After setup, volume tests check the generated backup ServiceAccount's access.
Other PVCs, Secrets, snapshot contents, class changes, and snapshots in another
namespace must be denied. A failure after a successful probe fails the test.

For an existing cluster, supply its kubeconfig, context, StorageClass, Service
CIDR, and comma-separated Pod CIDRs. Use values from the selected cluster:

```bash
uv run --locked bash tests/integration/run.bash all \
  --kubeconfig /tmp/datalab-test.kubeconfig --context datalab-test \
  --storage-class standard-rwo \
  --snapshot-class workspace-snapshots \
  --service-cidr 10.20.0.0/16 --pod-cidrs 10.30.0.0/16 \
  --image-registry registry.acme.com/team/integration
```

Add `--check` to check access and settings without installing resources. An
existing cluster needs permission for CRDs, admission policies, and service
account impersonation. The suite installs Crossplane and CloudNativePG. Valkey uses a native StatefulSet.
Existing prerequisite namespaces must have the label
`datalabs.versioneer.at/integration=true`; otherwise setup stops before it
changes them. Use namespaces and cluster-wide resources reserved for tests.

The NetworkPolicy probe checks a connection before a deny policy, checks that
the policy blocks it, then checks that traffic returns after policy removal.
It uses a temporary namespace and removes it after the probe. Traffic checks
run only when this probe succeeds. Resource-default and quota checks always run.
A vCluster without policy enforcement skips traffic checks.
For a virtual target known to lack enforcement, set
`PROVIDER_DATALAB_SKIP_NETWORK_POLICY=1` to skip the capability traffic probe as
well. Kind still requires its policy checks. Resource-default and quota checks
continue on the virtual target.

The registry must accept pushes and be reachable from cluster nodes. The
runner uses an empty Docker config unless you supply `--docker-config <directory>`
with a config prepared for the test. To use published images,
omit `--image-registry` and set `S3_CLIENT_IMAGE`, `VCLUSTER_CLIENT_IMAGE`, and
`VCLUSTER_PROBE_IMAGE`. Build them from the matching Dockerfiles in this
checkout. For private images, create a pull Secret in `workspace` and pass its
name with `--image-pull-secret`. The suite copies it to the S3 client namespace
and binds it into the virtual probe namespace.

Standalone profile scripts use `PROVIDER_DATALAB_CLUSTER=existing`,
`PROVIDER_DATALAB_KUBECONFIG`, and `PROVIDER_DATALAB_CONTEXT` for the target.
Set `PROVIDER_DATALAB_STORAGE_CLASS`, `PROVIDER_DATALAB_SERVICE_CIDR`, and
`PROVIDER_DATALAB_POD_CIDRS` to the same values used by the runner. Set
`PROVIDER_DATALAB_IMAGE_REGISTRY` when the profile builds remote images.
Set `PROVIDER_DATALAB_SNAPSHOT_CLASS` for snapshot checks on existing targets.
Kind uses its setup defaults. A virtual target must expose the snapshot APIs
and matching classes through its platform configuration. The runner uses only
the selected API and does not change host RBAC or vCluster sync settings.
The virtual cluster profile needs stable mutating admission policies on its
selected target (Kubernetes 1.36 or later).
Use `PROVIDER_DATALAB_CONTROL_PLANE_STORAGE_CLASS` when control-plane PVCs need
a different class from workload and snapshot-test PVCs.

## Run profiles

Run all profiles with one platform setup, or select one profile:

```bash
uv run --locked bash tests/integration/run.bash all --kind
uv run --locked bash tests/integration/run.bash verify-s3
```

Kind is the default. Its context is `kind-provider-datalab-it`; the kubeconfig
is `/tmp/provider-datalab-it.kubeconfig`. The
[`cluster setup`](create-cluster.bash) prepares NetworkPolicy enforcement,
NFS CSI storage, and snapshots on new and reused clusters. It installs the
[Kubernetes network policy controller](https://kube-network-policies.sigs.k8s.io/docs/quick-start/)
without replacing Kind's network plugin. The default classes are `datalab-nfs` and
`datalab-nfs-snapshots`. Use `--storage-class` and `--snapshot-class` to select
other matching classes.

Kind control-plane PVCs use the local `standard` class for SQLite.
Workload PVCs and named volumes use `datalab-nfs` for CSI snapshot checks.
The generated allowlist includes both classes; `datalab-nfs` remains the default.

[`kind-storage.bash`](kind-storage.bash) installs NFS CSI, snapshot
CRDs and controllers, and an NFS-Ganesha server in `test-volume-snapshots`.
Kind nodes need NFS client support. Health probes call NFSv4 over RPC. A container
restart keeps the `emptyDir` test data; replacing its Pod discards it. This setup
is for the dedicated test cluster.

The runner reapplies the checked charts and image pins before the tests.
Successful service profiles attempt to remove their test resources; failed
profiles keep them for diagnosis. Data browser and registry cleanup timeouts
currently print a warning without failing the profile. Check that their
Datalabs and namespaces are gone before rerunning. To keep a successful service
profile, set its variable to `1`:

| Profile | Variable |
| --- | --- |
| Network | `KEEP_NETWORK_RESOURCES` |
| Data browser | `KEEP_DATA_RESOURCES` |
| S3 | `KEEP_S3_RESOURCES` |
| Registry | `KEEP_REGISTRY_RESOURCES` |
| PostgreSQL | `KEEP_POSTGRES_RESOURCES` |
| Valkey | `KEEP_VALKEY_RESOURCES` |
| Volumes | `KEEP_VOLUME_RESOURCES` |
| Virtual clusters | `KEEP_VCLUSTER_RESOURCES` |

## Datalab manifests by profile

| Profile | Fixture | Checks |
| --- | --- | --- |
| `verify-network` | [Two Datalabs](manifests/network/datalabs.yaml) | Resource defaults and quota rejection. Kind also checks namespace isolation, external egress, and MinIO access. |
| `verify-registry` | [Registry](manifests/registry/datalab.yaml) | Authenticate with the published Secret, then write and read a blob in S3-backed storage. |
| `verify-data` | [Data browser](manifests/data/datalabs.yaml) | File write/read, credential rotation with restart, and read-only write rejection. |
| `verify-s3` | [S3](manifests/s3/datalab.yaml) | TLS, virtual export reads, write and cross-export rejection, profile changes during a download, and browser access after export removal or S3 disable. |
| `verify-postgres` | [PostgreSQL](manifests/postgres/datalab.yaml) | SQL over TLS, named-user login, password rotation, logical-name retention, store type admission, PostGIS, native cold snapshot scheduling and recovery, Backup-owned snapshot cleanup, and backup disable. `pg1` has no backups. |
| `verify-valkey` | [Valkey](manifests/valkey/datalab.yaml) | Published key prefixes; data PVC expansion when its StorageClass allows it; CSI capture, failed backup preservation, retention, RDB recovery in a new PVC, AOF restart, and disable without loss of recovery points. |
| `verify-volumes` | [Volumes](manifests/volumes/datalab.yaml) | Host PVCs, snapshot Jobs, restore contents, retention, backup status, and storage removal without a virtual cluster. |
| `verify-vcluster` | [Virtual clusters](manifests/vcluster/datalab.yaml) | Access, HTTP and PostgreSQL probes, routing, lifecycle, and application PVC persistence. See below. |

Fixtures use profile-named Secrets and enable the services they test. Deployed
providers, functions, and service containers must have readiness and liveness
probes and become ready before their service checks run. Profiles apply or
patch shared EnvironmentConfigs. Cleanup does not restore all prior values.
S3 and vCluster also set Gateway and identity settings; use
a dedicated test cluster without unrelated workspaces.

## Network and service checks

Network probes use controlled HTTP targets and wait for policy convergence.
A blocked connection must fail with a connection error or timeout; HTTP, DNS,
and command errors fail the test. The external target is `https://www.iana.org/`.
A peer outside the team namespaces checks denied ingress. Server-side dry runs
check host LimitRange defaults and all four CPU and memory quota fields.

Data browser probes use the runtime Service and check writable and read-only access
after credential and configuration changes.

S3 installs Contour and Keycloak. Its boto3 client uses `s3-credentials.py` as
`credential_process`. The test pauses the Keycloak client, changes its source
Secret, and checks credential propagation, sanitized observer status, and
workload restart. It restores the Secret, resumes the client, and repeats the S3 checks. The Keycloak credential itself
is unchanged.
For export-only iteration, see [Focused S3 checks](../README.md#focused-s3-checks).

Database probes run in `workspace`, where connection Secrets are published.
The test policies allow labeled service probes on PostgreSQL and Valkey
ports and block other outside clients. Operators and CRDs use the documented versions. PostgreSQL uses the
[snapshot prerequisites](../../docs/how-to-guides/installation.md#volume-snapshots), including its
snapshot controller, CSI driver, matching classes, and access permissions. Valkey
and named volume snapshots need the same infrastructure.

## Volume checks

`verify-volumes` prepares the shared Keycloak test realm, then declares a
Datalab with named host storage and no virtual cluster. The Datalab must become
ready after the first PVC mount. Each volume with `backups: true` gets a backup schedule. The profile
runs Jobs from the generated CronJob. The default retention must leave exactly
two ready snapshots.

The checks recover files into a separate PVC, preserve unrelated recovery
points, and verify retention after failed backups or PVC replacement. They
also check backup permissions, published status, independent schedules, and
recovery after source-volume removal. See [verify-volumes.py](verify-volumes.py)
for the scenarios.

These host resources use the selected test API. On a virtual target, the
runner does not install them through the physical host API.

## Virtual cluster checks

The profile installs CloudNativePG, Keycloak, and Contour and creates a fresh
certificate for `*.lab.acme.com`.

The `test-login` client uses generated passwords to obtain user tokens.
Checks cover members, administrators, unauthorized profiles, exact roles and
audiences, and rejection of human workspace scopes during token exchange.
Deleting the Datalab's Keycloak client must trigger recreation of its
credentials, scopes, and role grants with a new client UUID.

The workspace service account holds every configured vcluster profile and
`ws_api`, without human workspace roles. Unscoped tokens contain no permission
roles. The test temporarily selects individual grants, restores the composed
grants after each check, and requests exact profile scopes. It checks
namespace access, denied escalation, role downgrade, and revocation of tokens
that have not expired. Downloaded helpers must return the caller token unchanged.

Storage checks create an application PVC through the virtual cluster's
Kubernetes API and mount it in ordinary Pods. Workload replacement, vCluster
hibernation, and control-plane restart must keep the
same claim and files. Oversized virtual Pods must report host CPU and memory
quota rejection. Controller installation uses only the virtual cluster's
Kubernetes API.

Named-volume checks mount a Datalab host PVC through an explicit binding.
Virtual claim replacement and binding removal must keep file contents, the host
PVC UID, the backup schedule, and a ready snapshot. Host admission must preserve
read-only mounts and other Pod volumes. Removing `vc0` with a running bound Pod
must finish and keep the host volume and its backups. When snapshot checks are
unavailable, named-volume checks are skipped under the
[capability rules](#select-a-cluster). The profile still checks ordinary
application PVCs, authentication, routing, and lifecycle.

Other checks cover OAuth2 discovery, source Secret deletion and recovery,
and separate custom Secrets for Datalabs. A small HTTP workload uses the bound
PostgreSQL connection to write a random marker. Reads must return that marker
after workload replacement, both instances hibernate and resume, and a
control-plane restart. Recovery checks never write the marker again.
Hibernation must remove their synced Pods, keep the same PVCs, and leave PostgreSQL
ready. Removing one virtual cluster must leave the
other cluster and PostgreSQL available.

## Test resource budget

A full run shares one selected cluster. PostgreSQL checks start CloudNativePG
and wait for its readiness. After successful cleanup, the suite scales it to
zero if no PostgreSQL clusters remain. Failed profiles keep their resources.
Valkey needs no operator installation or controller Pod.
Crossplane, providers, storage, and identity services stay available.

The runner reports durations and CPU requests. Use
`tests/integration/resource-budget.bash` to inspect scheduled and pending
requests. Probe and backup execution timeouts start after scheduling.
Failures report events and the resource budget.

Integration uses a separate Composition with `1m` TTLs for Python, environment
selection, and auto-ready. See [build settings](../../templates/README.md) for
override precedence.
