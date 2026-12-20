# Run your first workload

Joe wants to share a satellite image of Vienna with John. First, save
`vienna-rgb.tif` on a workspace volume. Replace the Pod and check that the
new Pod can read the same image.

## Before you start

Use the [matching release files](../how-to-guides/installation.md#get-release-files)
for the example Pod.

**If your workspace is ready**, start at [step 3](#3-connect-to-the-virtual-cluster-as-joe).
You need a virtual cluster with a persistent volume claim (PVC) named `demo`
in namespace `demo`, the device login kubeconfig, and the OAuth client secret.
You can run these steps without host credentials.

**If you are preparing the workspace**, complete
[installation](../how-to-guides/installation.md) and check these prerequisites
before step 1.

- Confirm that `joe` exists in the configured Keycloak realm and has the
  `offline_access` role for [device login](../how-to-guides/vcluster-access.md#3-start-kubectl-and-approve-the-device-login).
- Create the input storage Secret `datalab/s-joe`, or use an existing matching
  Secret. Follow [Create a workspace](../how-to-guides/create-workspace.md)
  for its fields and namespace.
- Apply the installation guide's [EnvironmentConfig](../how-to-guides/installation.md#4-set-the-shared-environment)
  and [Gateway](../how-to-guides/installation.md#service-addresses). Check the
  [host admission APIs and RBAC](../how-to-guides/vcluster.md#host-requirements).
- Use a host context that permits Datalab changes, checks of the host PVC,
  and reads of the profile and OAuth client Secrets.

Use a new Datalab name if `s-joe` already belongs to another workspace. Replace
that name consistently below. The example uses no snapshot APIs because backups
are disabled.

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

The 2 GiB volume holds Joe's image. Its binding exposes it as PVC `demo/demo`
in `vc0`. The separate 5 GiB volume stores the state of the control plane.

## 2. Check provisioning through the host API

```bash
kubectl --context "${host_context}" -n workspace get datalab s-joe -o yaml
kubectl --context "${host_context}" -n s-joe get pvc volume-demo
```

Check `Synced=True`, `Ready=True`, and the `vc0` connections in `status.connections`.
The built-in `cluster-admin` profile must report `ready: true`. With
`WaitForFirstConsumer`, the PVC can stay Pending until the Pod starts.
If provisioning fails, use
[the provisioning checks](../how-to-guides/usage_concepts.md#check-provisioning).

Use the [host download setup](../how-to-guides/vcluster-access.md#download-a-profile),
then download the [device login profile](../how-to-guides/vcluster-access.md#1-download-the-profile-with-device-login)
and [OAuth client secret](../how-to-guides/vcluster-access.md#2-download-the-oauth-client-secret).
If Joe runs the remaining steps, give him both files through your platform's
credential process. The client secret also permits service-account access.

<a id="3-sign-in-through-the-virtual-api"></a>

## 3. Connect to the virtual cluster as Joe

Follow [device login](../how-to-guides/vcluster-access.md#3-start-kubectl-and-approve-the-device-login)
to sign in as Joe with the built-in administrator profile. From here on,
use `s-joe-vc0.kubeconfig` to reach the virtual cluster.

```bash
kubectl --kubeconfig ./s-joe-vc0.kubeconfig -n demo get pvc demo
kubectl --kubeconfig ./s-joe-vc0.kubeconfig -n demo auth can-i create pods
```

Check that PVC `demo` exists and the authorization check returns `yes`.
The PVC can still be Pending until you start the Pod.

## 4. Write a file

Use your own small RGB GeoTIFF or download this
[Sentinel-2 image of Vienna (18 MiB)](https://ws-bob.lab.develop-v2.eoepca.org/api/public/share/vienna-s2l2a/S2B_T33UWP_20260814T095452_L2A/overview.tif?presign&followRedirect).
Save it as `vienna-rgb.tif` in the root of your release checkout.

Start the [example Pod](https://github.com/versioneer-tech/provider-datalab/blob/main/examples/volume-pod.yaml)
and copy the image to its mounted volume. The `-C` option prevents the shell
from overwriting an existing file.

```bash
kubectl --kubeconfig ./s-joe-vc0.kubeconfig apply -f examples/volume-pod.yaml
kubectl --kubeconfig ./s-joe-vc0.kubeconfig -n demo \
  wait pod/volume-demo --for=condition=Ready --timeout=5m
kubectl --kubeconfig ./s-joe-vc0.kubeconfig -n demo exec -i volume-demo -- \
  sh -C -c 'mkdir -p /data/imagery && cat > /data/imagery/vienna-rgb.tif' < vienna-rgb.tif
```

The Pod mounts virtual PVC `demo`, which refers to host PVC `s-joe/volume-demo`.
`ReadWriteOnce` permits mounts on one node. Pods on that node can still write
to the volume at the same time.

## 5. Replace the Pod and read the file

Read the image from the new Pod. Use `cmp` on your computer to compare it
with the original file.

```bash
kubectl --kubeconfig ./s-joe-vc0.kubeconfig -n demo delete pod volume-demo --wait=true
kubectl --kubeconfig ./s-joe-vc0.kubeconfig apply -f examples/volume-pod.yaml
kubectl --kubeconfig ./s-joe-vc0.kubeconfig -n demo \
  wait pod/volume-demo --for=condition=Ready --timeout=5m
kubectl --kubeconfig ./s-joe-vc0.kubeconfig -n demo exec volume-demo -- \
  cat /data/imagery/vienna-rgb.tif | cmp vienna-rgb.tif - && echo "Images match"
```

`Images match` confirms that the replacement Pod read the original image
without another write.

To share the image, [upload your local copy](../how-to-guides/usage_concepts.md#data-and-sharing)
to `s3://s-joe-bucket/s2-l2a/2026/vienna/`. Configure the
[read-only Vienna export](../how-to-guides/s3-exports.md#virtual-exports)
and [grant John access](../how-to-guides/s3-exports.md#grant-john-access).
John can read every object under that prefix. The copy on the volume stays
in the workspace.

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
