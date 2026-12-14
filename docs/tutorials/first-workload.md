# Run your first workload

Assume Joe has registered on your platform with the Keycloak username `joe`.
You are the platform operator and want to give him a Datalab with one virtual
cluster and a persistent volume. Joe can also create it himself if the platform
grants him self-service access to manage Datalabs.

Create the workspace and download its connection files through the host
cluster's Kubernetes API. Then connect to the virtual cluster as Joe, create a
Pod, and write a file on its mounted volume. Replace the Pod and check that the
file remains. If you perform both parts, keep the host and virtual cluster
contexts separate. This checks persistence, not backup recovery.

## Before you start

Complete [installation](../how-to-guides/installation.md) and use the
[matching release files](../how-to-guides/installation.md#get-release-files).
Before creating Joe's Datalab:

- Confirm that `joe` exists in the configured Keycloak realm and has its
  `offline_access` role for [CLI device login](../how-to-guides/vcluster-access.md#human-access).
- Create the input storage Secret `datalab/s-joe`, or use an existing matching
  Secret. Follow [Create a workspace](../how-to-guides/create-workspace.md)
  for its fields and namespace.
- Apply the installation guide's [EnvironmentConfig](../how-to-guides/installation.md#4-set-the-shared-environment)
  and [Gateway](../how-to-guides/installation.md#service-addresses). Check the
  [host admission APIs and RBAC](../how-to-guides/vcluster.md#host-requirements).

Use host credentials that permit Datalab changes and reads of its connection
Secrets. The provider creates the connection profile and OAuth client secret
during provisioning; download them in step 3 after the workspace is ready.

Use a new Datalab name if `s-joe` already belongs to another workspace. Replace
that name consistently below. The example uses no snapshot APIs because backups
are disabled. A StorageClass with `WaitForFirstConsumer` can leave the host PVC
Pending until the Pod starts.

## 1. Declare the workspace through the host API

Save this complete resource as `s-joe.yaml`. If you already created `s-joe`,
merge these fields into its manifest and retain its other resources.

```yaml
apiVersion: versioneer.at/v1
kind: Datalab
metadata:
  name: s-joe
  namespace: workspace
spec:
  users: [joe]
  volumes:
    demo:
      storage: 2Gi
      backups: false
  vclusters:
    vc0:
      storage: 5Gi
      volumeBindings:
      - name: demo
        target:
          namespace: demo
          name: demo
```

Set `host_context` to your platform context, then apply the resource:

```bash
host_context=your-host-context
kubectl --context "${host_context}" apply -f s-joe.yaml
kubectl --context "${host_context}" -n workspace wait datalab/s-joe \
  --for=condition=Ready --timeout=20m
```

The volume belongs to the workspace. Its binding exposes it as PVC `demo/demo`
in `vc0`; it allocates no second storage volume.

## 2. Check provisioning through the host API

```bash
kubectl --context "${host_context}" -n workspace get datalab s-joe -o yaml
kubectl --context "${host_context}" -n s-joe get pvc volume-demo
```

Check `Synced=True`, `Ready=True`, and the `vc0` connections in `status.connections`.
The built-in `cluster-admin` profile must report `ready: true`. The PVC can
still be Pending before a consumer exists. If provisioning fails, use
[the provisioning checks](../how-to-guides/usage_concepts.md#check-provisioning).

<a id="3-sign-in-through-the-virtual-api"></a>

## 3. Connect to the virtual cluster as Joe

Follow the [human access steps](../how-to-guides/vcluster-access.md#human-access)
to download `s-joe-vc0.kubeconfig` and the client secret through the host API.
Complete steps 1–3 there: sign in as Joe, approve device login, and check
authorization. This tutorial uses Joe's built-in administrator profile.

```bash
kubectl --kubeconfig ./s-joe-vc0.kubeconfig -n demo get pvc demo
kubectl --kubeconfig ./s-joe-vc0.kubeconfig -n demo auth can-i create pods
```

The authorization check must return `yes`. The PVC is present; its phase can
remain Pending until the Pod starts. Further commands use only `vc0`'s
Kubernetes API, selected by `s-joe-vc0.kubeconfig`.

## 4. Write a file

Apply the maintained [mount Pod](https://github.com/versioneer-tech/provider-datalab/blob/main/examples/volume-pod.yaml)
from your release checkout:

```bash
kubectl --kubeconfig ./s-joe-vc0.kubeconfig apply -f examples/volume-pod.yaml
kubectl --kubeconfig ./s-joe-vc0.kubeconfig -n demo \
  wait pod/volume-demo --for=condition=Ready --timeout=5m
kubectl --kubeconfig ./s-joe-vc0.kubeconfig -n demo exec volume-demo -- \
  sh -c 'printf "saved\n" > /data/message'
kubectl --kubeconfig ./s-joe-vc0.kubeconfig -n demo exec volume-demo -- cat /data/message
```

The output must be `saved`. The Pod mounts virtual PVC `demo`, which refers to
host PVC `s-joe/volume-demo`. `ReadWriteOnce` permits mounts on one node; it
does not prevent concurrent writes by Pods on that node.

## 5. Replace the Pod and read the file

```bash
kubectl --kubeconfig ./s-joe-vc0.kubeconfig -n demo delete pod volume-demo --wait=true
kubectl --kubeconfig ./s-joe-vc0.kubeconfig apply -f examples/volume-pod.yaml
kubectl --kubeconfig ./s-joe-vc0.kubeconfig -n demo \
  wait pod/volume-demo --for=condition=Ready --timeout=5m
kubectl --kubeconfig ./s-joe-vc0.kubeconfig -n demo exec volume-demo -- cat /data/message
```

The output must still be `saved`, without another write. The replacement Pod
uses the existing volume.

## Clean up

Remove the application Pod when finished:

```bash
kubectl --kubeconfig ./s-joe-vc0.kubeconfig -n demo delete pod volume-demo
```

This retains the workspace, virtual cluster, and volume. To remove the binding,
remove `volumeBindings` from the Datalab manifest through the host API and wait
for the virtual PVC and PV records to disappear. Keep `spec.volumes.demo`
to retain the host data. Removing that volume entry deletes its host PVC.
See [Remove storage](../how-to-guides/volumes.md#remove-storage) before deleting
the volume or Datalab. Named volumes, application-created PVCs, and control-plane
storage have separate lifecycles.

For later work, add a [namespace profile](../how-to-guides/vcluster.md) and
[select its role during device login](../how-to-guides/vcluster-access.md#4-select-another-assigned-user-role).
