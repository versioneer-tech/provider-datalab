# How a Datalab fits together

In [Joe's first workload](tutorials/first-workload.md), a Pod saves a satellite
image of Vienna to `/data/imagery/vienna-rgb.tif`. Joe deploys the Pod through
the Kubernetes API of his virtual cluster `vc0`. He can do this without access
to the host cluster.

The workspace owner requests the volume and `vc0` through the host Kubernetes
API. Crossplane uses the operator's EnvironmentConfig to create both in the
`s-joe` namespace. A binding lets the Pod mount the workspace volume through
a persistent volume claim (PVC) in `vc0`.

```text
Host cluster                 Virtual cluster vc0
  workspace namespace          demo namespace
    Datalab s-joe                Pod volume-demo
  s-joe namespace                  |
    PVC volume-demo <----------- PVC demo
```

A [minimal workspace](how-to-guides/create-workspace.md) has no virtual
cluster. [Add a cluster](how-to-guides/vcluster.md) when the team needs its
own Kubernetes API to deploy applications or install controllers and
custom resource definitions (CRDs).

## Where resources live

| Term | Example | API | Contents |
| --- | --- | --- | --- |
| Claim namespace | `workspace` | Host | The `s-joe` Datalab and published connection Secrets. |
| Service namespace | `s-joe` | Host | Shared services, virtual control planes, synced workload Pods, and named host volumes. Also called the runtime namespace in configuration. |
| Virtual namespace | `demo` in `vc0` | Virtual cluster | Application resources managed through that cluster's Kubernetes API. |
| Input storage Secret namespace | `datalab` | Host | Existing storage credentials, selected by `storage.secretNamespace`. |

These names are examples. The operator chooses the claim namespace. The service
namespace uses the Datalab's name. Application namespaces are created inside a
virtual cluster. Storage source Secrets, published connection Secrets, and
service copies can be in different host namespaces.

## Who owns each part

Self-service means workspace owners can create or change their Datalab through
host API access or a GitOps workflow authorized by the platform. A platform
operator can also do this on their behalf. One person can have both roles and
also be the application owner.

| Owner | Responsibilities |
| --- | --- |
| Platform operator | Provider installation, shared settings, host security, identity, storage classes, service operations, and recovery arrangements. |
| Workspace owner | Declare membership, virtual clusters, stores, named volumes, and bindings through the Datalab resource. |
| Application owner | Application images, deployment configuration, controllers, schemas, accounts, and application lifecycle. |

Workspace membership and virtual cluster roles do not automatically grant host API or
Keycloak administration permissions. The platform grants those separately;
see the [deployment boundary](https://github.com/versioneer-tech/provider-datalab/blob/main/SECURITY.md#deployment-boundary).

Crossplane reconciles the resources generated from the Datalab declaration.
Change that declaration or its platform settings to change managed resources.
Reconciliation can replace manual edits to generated resources.

## Storage and connections

A named volume belongs to the Datalab. A volume binding makes it available as a
PVC in one virtual namespace without allocating a second storage volume. The
host volume remains while its Datalab volume entry remains, even if its virtual
cluster is removed. Workloads can also create their own PVCs through that
cluster's Kubernetes API; those have their own lifecycle and need separate
backup arrangements.

To share the image with John, Joe uploads `vienna-rgb.tif` to object storage.
His read-only [S3 export](how-to-guides/s3-exports.md) selects the bucket and
prefix that contain the image. Each export provides an HTTP share and optional
S3 access, with addresses in `status.exports`.
Private exports require the export's role; public exports permit anonymous
reads. Members receive private-export roles automatically; other recipients
need a role grant. API tokens must select the export role.

Managed services publish metadata in `status.connections`. Credentials stay in
the referenced Secrets. A Secret binding copies a selected connection Secret
into a virtual namespace for an application. Applications must reload credentials
when they change.

## Membership and access

A Datalab is a team trust boundary. Its virtual clusters provide separate
Kubernetes APIs, but their workloads share the service namespace and host
network boundary. Separate virtual namespaces do not create separate host networks.

Members receive every configured virtual cluster profile, including each
instance's built-in cluster administrator profile. Additional namespace profiles
select narrower tokens or delegated access; they do not divide members into
separate trust groups.

Use the [access guide](how-to-guides/vcluster-access.md#roles-and-profiles) to
select a profile and token. The
[security policy](https://github.com/versioneer-tech/provider-datalab/blob/main/SECURITY.md#deployment-boundary)
defines the platform controls and their limits.

## Resource lifecycle

| Action | What remains | What stops or is removed |
| --- | --- | --- |
| Replace an application Pod | Its PVCs and stored files. | Files in the Pod's writable layer; `emptyDir` data when the Pod is replaced. |
| Hibernate a virtual cluster | Control-plane and workload PVCs, named volumes, managed stores, and backup schedules. | The virtual cluster's Kubernetes API and synced Pods. Controllers recreate their Pods after resume; standalone Pods need recreation. |
| Remove a volume binding | The named host PVC and its backups, while declared in `spec.volumes`. | The virtual PV and PVC records, after consumers release them. |
| Remove a virtual cluster | Other instances, managed stores, and declared named volumes with their backups. | Its control plane and control-plane PVC. Application-created PVC retention depends on the application's configuration and host reclaim policy. |
| Remove a store | Other stores and named volumes. | That store's managed resources; Valkey also deletes its data PVC. PostgreSQL storage follows CloudNativePG and host reclaim settings. |
| Remove a named volume | Completed snapshots in the Datalab namespace. | Its host PVC, backup schedule, and backup permissions. Automatic retention stops. |
| Delete a Datalab | External source buckets are outside the Datalab's ownership. | Its host service namespace and managed resources. PVC and snapshot deletion can remove data; take an independent backup first. |

See [volume deletion and recovery](how-to-guides/volumes.md#remove-storage),
[store removal](how-to-guides/usage_concepts.md#store-removal), and
[virtual cluster removal](how-to-guides/vcluster.md#removal) before deleting resources.

Continue with [Create a workspace](how-to-guides/create-workspace.md),
[Configure virtual clusters](how-to-guides/vcluster.md),
[Managed services](how-to-guides/usage_concepts.md), [Volumes](how-to-guides/volumes.md),
or [Connections](how-to-guides/connections.md).
