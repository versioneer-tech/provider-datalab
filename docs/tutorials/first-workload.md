# Run your first workload

Create a workspace with one virtual cluster and a named volume, then write and
read a file through the virtual API. Replace the Pod and check that the file
remains. This checks persistence; it does not test backup recovery.

The platform operator performs steps 1 and 2 through the host API. The application
owner performs steps 3–5 through the virtual API. If you have both roles, keep
the two contexts separate.

## Before you start

Use the [matching release files](../how-to-guides/installation.md#get-release-files) on an
installed platform. The operator must supply:

- Keycloak user `joe` and the input storage Secret from
  [Create a workspace](../how-to-guides/create-workspace.md).
- The [virtual cluster prerequisites](../how-to-guides/vcluster.md#platform-settings),
  including the HTTPS Gateway, identity configuration, allowed StorageClasses,
  and host mutating admission APIs.
- A device-login profile and the Datalab client secret through the platform's
  credential process, as described in step 3.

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
      groups:
      - name: namespace-demo
        namespace: demo
        role: edit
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
The `namespace-demo` profile must report `ready: true`. The PVC can still be
Pending before a consumer exists. If provisioning fails, use
[the provisioning checks](../how-to-guides/usage_concepts.md#check-provisioning).

## 3. Sign in through the virtual API

Follow the [human access steps](../how-to-guides/vcluster-access.md#human-access)
to obtain `s-joe-vc0.kubeconfig` and the client secret, approve device login,
and check authorization. Then use that guide's
[scope-changing step](../how-to-guides/vcluster-access.md#4-select-another-assigned-user-role)
to create `s-joe-vc0-human.kubeconfig` with the `namespace-demo` permission scope.

Continue with that namespace profile:

```bash
kubectl --kubeconfig ./s-joe-vc0-human.kubeconfig -n demo get pvc demo
kubectl --kubeconfig ./s-joe-vc0-human.kubeconfig -n demo auth can-i create pods
```

The authorization check must return `yes`. The PVC is present; its phase can
remain Pending until the Pod starts. Further commands use only this virtual API.

## 4. Write a file

Apply the maintained [mount Pod](https://github.com/versioneer-tech/provider-datalab/blob/main/examples/volume-pod.yaml)
from your release checkout:

```bash
kubectl --kubeconfig ./s-joe-vc0-human.kubeconfig apply -f examples/volume-pod.yaml
kubectl --kubeconfig ./s-joe-vc0-human.kubeconfig -n demo \
  wait pod/volume-demo --for=condition=Ready --timeout=5m
kubectl --kubeconfig ./s-joe-vc0-human.kubeconfig -n demo exec volume-demo -- \
  sh -c 'printf "saved\n" > /data/message'
kubectl --kubeconfig ./s-joe-vc0-human.kubeconfig -n demo exec volume-demo -- cat /data/message
```

The output must be `saved`. The Pod mounts virtual PVC `demo`, which refers to
host PVC `s-joe/volume-demo`. `ReadWriteOnce` permits mounts on one node; it
does not prevent concurrent writes by Pods on that node.

## 5. Replace the Pod and read the file

```bash
kubectl --kubeconfig ./s-joe-vc0-human.kubeconfig -n demo delete pod volume-demo --wait=true
kubectl --kubeconfig ./s-joe-vc0-human.kubeconfig apply -f examples/volume-pod.yaml
kubectl --kubeconfig ./s-joe-vc0-human.kubeconfig -n demo \
  wait pod/volume-demo --for=condition=Ready --timeout=5m
kubectl --kubeconfig ./s-joe-vc0-human.kubeconfig -n demo exec volume-demo -- cat /data/message
```

The output must still be `saved`, without another write. The replacement Pod
uses the existing volume.

## Clean up

Remove the application Pod when finished:

```bash
kubectl --kubeconfig ./s-joe-vc0-human.kubeconfig -n demo delete pod volume-demo
```

This retains the workspace, virtual cluster, and volume. To remove the binding,
the operator first removes `volumeBindings` through the host Datalab manifest
and waits for the virtual PVC and PV records to disappear. Keep `spec.volumes.demo`
to retain the host data. Removing that volume entry deletes its host PVC.
See [Remove storage](../how-to-guides/volumes.md#remove-storage) before deleting
the volume or Datalab. Named volumes, application-created PVCs, and control-plane
storage have separate lifecycles.
