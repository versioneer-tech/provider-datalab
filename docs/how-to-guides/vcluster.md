# Configure virtual clusters

<a id="use-a-datalab-virtual-cluster"></a>

Add a virtual cluster by updating an existing [workspace](create-workspace.md)
through the host API. You can do this as its owner with permission to update
the Datalab, or as the platform operator. Check that the host's
[platform settings](#platform-settings), including Gateway and storage, are
configured. The examples use Datalab `s-joe`, instance `vc0`, and domain
`lab.acme.com`; replace them with your platform's values. A working data
browser route alone does not establish virtual API access.

Declare each virtual Kubernetes cluster under `spec.vclusters`. Merge this
request into the existing Datalab manifest and apply it through the host API:

```yaml
apiVersion: versioneer.at/v1
kind: Datalab
metadata:
  name: s-joe
  namespace: workspace
spec:
  users: [joe]
  vclusters:
    vc0:
      storage: 5Gi
      groups:
      - name: namespace-demo
        namespace: demo
        role: edit
```

Every Datalab member receives the built-in cluster administrator profile and
all additional profiles. `namespace-demo` selects a narrower role for a token
or delegated task; it does not remove other assigned profile grants.

Each entry creates one control plane in the Datalab-named service namespace. Add
`vc1` alongside `vc0` to create another cluster. An empty map creates none.

Use one Datalab per team and add virtual clusters as needed. Configure
explicit service Secret bindings for application namespaces. See
[connection bindings](connections.md#bind-a-connection).

Application owners install controllers and CRDs through the virtual API with
virtual cluster administration credentials. See [Volumes](volumes.md)
to bind Datalab-owned host storage into a virtual namespace.

## API access

Use [Access a virtual cluster](vcluster-access.md) to choose human device
login, delegated access, or machine access. Application commands use that
virtual API; Datalab changes use the host API.

<a id="roles-and-profiles"></a>
<a id="download-a-profile"></a>
<a id="human-access"></a>
<a id="delegated-access"></a>
<a id="machine-access"></a>
<a id="human-login-lifetime"></a>
<a id="5-reuse-the-login"></a>
<a id="1-download-the-profile-with-device-login"></a>
<a id="1-obtain-a-token-for-the-selected-profile"></a>
<a id="2-download-the-oauth-client-secret"></a>
<a id="2-download-the-selected-profile"></a>
<a id="3-set-the-token-file-and-run-kubectl"></a>
<a id="3-start-kubectl-and-approve-the-device-login"></a>
<a id="4-select-another-assigned-user-role"></a>
<a id="delegated-token-lifetime"></a>

The [access guide](vcluster-access.md#download-a-profile) explains profile
downloads and caller credentials. See its
[login reference](vcluster-access.md#login-lifetime-and-local-credential-storage)
for cache and lifetime settings.

## Secret bindings

Use [connection bindings](connections.md#bind-a-connection) to copy selected
service or custom credentials into a virtual namespace.

## Volume bindings

Use `spec.vclusters.<instance>.volumeBindings` to mount a named Datalab volume
from a virtual workload. The provider creates the target virtual namespace and
PVC; applications mount that PVC through the virtual API. See
[Bind to a virtual cluster](volumes.md#bind-to-a-virtual-cluster) for the XR and Pod example.

The host PVC and its backups remain when the virtual PVC, binding, or cluster
is removed, while its `spec.volumes` entry remains. Application-owned PVCs created
directly through the virtual API keep their own lifecycle and backup requirements.

## Platform settings

Merge these values into the Datalab's EnvironmentConfig.
Disable `ingress.enabled` if it is already enabled; public services use one
exposure method at a time:

```yaml
data:
  iam:
    issuerURL: https://identity.acme.com/realms/acme
  ingress:
    domain: lab.acme.com
  httpRoute:
    enabled: true
    parentName: default
    parentNamespace: contour
    sectionName: workspaces-https
    httpSectionName: workspaces-http
  vcluster:
    storage: 5Gi
  volumes:
    storageClasses:
      allowed: [sbs-default]
      default: sbs-default
```

For a private issuer CA, set `vcluster.issuerCA`. An optional HTTPS
`vcluster.discoveryURL` can provide separate discovery routing with the same
issuer. For a private Gateway CA, set `ingress.certificateAuthority`.

### Host requirements

Apply `dependencies/rbac.yaml`. It grants Job permissions to the Kubernetes
provider and Pod and Job read access to Crossplane. The host must serve
`ValidatingAdmissionPolicy` and `ValidatingAdmissionPolicyBinding` in
`admissionregistration.k8s.io/v1`. Volume bindings also require Kubernetes 1.36
or later, serving `MutatingAdmissionPolicy` and `MutatingAdmissionPolicyBinding`
in the same API version. See the
[Kubernetes policy reference](https://kubernetes.io/docs/reference/access-authn-authz/mutating-admission-policy/).
The Gateway must support HTTPRoute prefix
rewriting, BackendTLSPolicy, and Kubernetes streaming requests.
`vcluster.backendTLS.apiVersion` defaults to
`gateway.networking.k8s.io/v1`; set it to the version served by your platform.

Set `network.serviceCIDR` and `network.podCIDRs` to the host ranges. Virtual
workloads follow the environment's network policy. Managed databases in the
same service namespace are reachable through their generated connection
endpoints. Cross-namespace backends need an approved `network.internalEgress`
rule. Virtual clusters share the host namespace and node kernel; their RBAC
boundaries apply to their virtual APIs.

### Storage and control-plane resources

The `vcluster` EnvironmentConfig section supplies defaults for all declared
instances. `spec.vclusters.<name>.storage` overrides the control-plane PVC size.
`vcluster.storageClassName` selects its class from `volumes.storageClasses.allowed`.
If omitted, it uses the named-volume default class. The allowed classes are
also exposed to virtual workloads. A host admission policy enforces this list
for each syncer.
Control-plane, workload, database, and volume PVCs share the
`overallQuota.storage` limit. All Pod CPU and memory requests and limits
count against the same [host namespace quota](../reference-guides/environmentconfig.md#resource-quotas-and-container-defaults),
across every virtual namespace and cluster in the Datalab.

Set `vcluster.resources.requests` and `vcluster.resources.limits` in the
EnvironmentConfig to change control-plane resources. Both the native vCluster
configuration and the host StatefulSet use these values. Each supplied field
overrides its [resource default](../reference-guides/environmentconfig.md#storage-and-managed-stores).

### Placement and hibernation

Set Pod placement in the Datalab's EnvironmentConfig. Selectors and tolerations
are empty by default. This example keeps control planes and cleanup Jobs on
general nodes and sends all synced workloads to a separate worker pool:

```yaml
apiVersion: apiextensions.crossplane.io/v1beta1
kind: EnvironmentConfig
metadata:
  name: datalab-custom
  labels:
    datalabs.versioneer.at/name: datalab-custom
data:
  vcluster:
    scheduling:
      controlPlane:
        nodeSelector:
          pool: general
        tolerations: []
      workloads:
        nodeSelector:
          pool: vcluster
        enforceTolerations:
        - dedicated=vcluster:NoSchedule
```

Use labels that match your node pools. For this example, set the worker pool's
label to `pool=vcluster` and its taint to `dedicated=vcluster:NoSchedule`.
`controlPlane.tolerations` accepts Kubernetes toleration objects.
`workloads.enforceTolerations` accepts `key[=value]:effect` strings. vCluster adds
the configured selectors and tolerations and keeps compatible workload settings.
Workload placement includes CoreDNS and application controllers installed in
the virtual cluster.

A host admission policy enforces placement for each instance's syncer account.
It rejects direct `nodeName` assignment, another scheduler, and missing required
selectors or tolerations. New placement applies when Pods are created. Hibernate
and resume an instance to replace its existing workload Pods.

Configure worker-pool autoscaling separately, with a minimum of zero nodes.
Pending synced Pods can trigger scale-up from zero. Keep the general pool
available for control planes and cleanup Jobs. All instances that use the
worker pool must hibernate before it can reach zero.

#### Hibernate and resume

Set `spec.vclusters.<name>.hibernated` to `true` in the host Datalab manifest:

```yaml
spec:
  vclusters:
    vc0:
      hibernated: true
```

The provider scales the control plane to zero, waits for its Pod to terminate,
then removes that instance's synced host Pods, including Pending and system
Pods. Other instances and shared services continue to run.

The virtual API is unavailable and its connections report `ready: false`.
The provider defers changes that need the virtual API, including individual
virtual resource removals. Controller definitions, PVCs, storage retention
policies, and connection names remain. You can remove a hibernated instance or
its Datalab.

Set `hibernated` to `false`, its default, to resume with the same control-plane
PVC. After the API is ready, Deployments,
StatefulSets, and installed application controllers recreate their Pods.
Standalone Pod recovery is not supported. Resume must be requested through
the host Datalab; there is no
inactivity timer or wake on traffic.

Check `status.vclusters` for each instance. Its `observedGeneration` must match
the Datalab's `metadata.generation`:

| Phase | Meaning |
| --- | --- |
| `Starting` | Waiting for the control plane. |
| `Running` | Control plane ready. Connection readiness also checks routes and access. |
| `Hibernating` | Control-plane shutdown or host Pod cleanup is in progress. |
| `Hibernated` | Cleanup confirmed that the control plane and synced host Pods are gone. |
| `Resuming` | Old cleanup Jobs must stop before the control plane can restart. |
| `Failed` | Cleanup failed. Inspect the Job named in `cleanupJob` and its Pod logs. |

Reserve quota for cleanup Jobs: each requests 20m CPU and 32Mi memory, with
limits of 100m CPU and 128Mi memory. A Job can retry three times within a
30-minute deadline. After a failure, correct the cause, resume the instance,
then request hibernation again.

## Removal

Removing a group removes its role and binding after reconciliation while
retaining its virtual namespace data. Removing an instance removes its runtime
and control-plane PVC. Other instances, databases, the registry, and the shared
namespace remain. Deletion follows the host StorageClass retention policy.
Named host volumes and their backups remain while declared in `spec.volumes`.
Back up control-plane and database volumes before removing an instance or Datalab.

For access revocation, see [Token revocation](https://github.com/versioneer-tech/provider-datalab/blob/main/SECURITY.md#token-revocation).
