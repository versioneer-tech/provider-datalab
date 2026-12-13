# How a Datalab fits together

A Datalab represents a team's workspace. The team can use it for applications,
persistent files, databases, and shared data access.

Declare a workspace with a `Datalab` resource in the host Kubernetes
cluster. Its `spec` lists members and requests virtual clusters, named volumes,
and managed stores. Shared settings come from operator-managed EnvironmentConfigs.
These capabilities are optional; a minimal Datalab requests no virtual cluster.

Application owners use a virtual cluster's Kubernetes API to install software.
With suitable permissions, they can install controllers and CRDs. Those tasks
need no host Kubernetes credentials.

## Where resources live

| Term | Example | API | Contents |
| --- | --- | --- | --- |
| Claim namespace | `workspace` | Host | The `s-joe` Datalab and published connection Secrets. |
| Service namespace | `s-joe` | Host | Shared services, virtual control planes, synced workload Pods, and named host volumes. Also called the runtime namespace in configuration. |
| Virtual namespace | `demo` in `vc0` | Virtual | Application resources managed through the virtual API. |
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
cluster is removed. Workloads can also create their own PVCs through the virtual
API; those have their own lifecycle and need separate backup arrangements.

Declared read-only [S3 exports](how-to-guides/s3-exports.md) select a storage
bucket and prefix. They provide HTTP shares and optional S3 access, with
addresses in `status.exports`.
Private exports require an export-role token; public exports permit anonymous
reads. Workspace membership alone does not grant export access.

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

A profile contains connection settings. The caller's token and Kubernetes RBAC
determine its permissions. Selecting a namespace profile does not reduce
permissions already present in a broader token. The
[security policy](https://github.com/versioneer-tech/provider-datalab/blob/main/SECURITY.md#deployment-boundary)
defines the platform controls and their limits.

Continue with [Create a workspace](how-to-guides/create-workspace.md),
[Configure virtual clusters](how-to-guides/vcluster.md),
[Managed services](how-to-guides/usage_concepts.md), [Volumes](how-to-guides/volumes.md),
or [Connections](how-to-guides/connections.md).
