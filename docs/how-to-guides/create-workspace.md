# Create a workspace

Joe wants to browse files in his team's bucket. Create a workspace named
`s-joe` and check that he can sign in as `joe` and download a file. This
example uses the default data browser and needs no virtual cluster.
To run a Pod as well, see [Run your first workload](../tutorials/first-workload.md).

Start on a platform with [Provider Datalab installed](installation.md) and
object storage available. The browser check also needs a
[service address](installation.md#service-addresses). Joe must already have
an account in the configured Keycloak realm. The platform operator can create
the Datalab for him, or Joe can use the host API if he has permission to
create Datalabs in the claim namespace.

Choose a Datalab name that is unique across the host cluster and differs from
the claim namespace. Use 1–63 lowercase letters, digits, or hyphens, starting
and ending with a letter or digit. Do not use `default` or a
name starting with `kube-`.

Save the example as `s-joe.yaml`. Replace the example names and credential
placeholders. The [input storage Secret](installation.md#6-supply-storage-credentials)
must have the same name as the Datalab. It goes in `storage.secretNamespace`
(`datalab` here), or in the claim namespace if that setting is absent.
If the platform already provides `datalab/s-joe`, omit the Secret document.
Creating or changing it requires separate host permissions.

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: s-joe
  namespace: datalab
type: Opaque
stringData:
  AWS_ACCESS_KEY_ID: <KEY_ID>
  AWS_SECRET_ACCESS_KEY: <SECRET>
---
apiVersion: versioneer.at/v1
kind: Datalab
metadata:
  name: s-joe
  namespace: workspace
spec:
  users: [joe]
```

Apply the manifest through the host API and check readiness.

```bash
kubectl apply -f s-joe.yaml
kubectl wait -n workspace datalab/s-joe --for=condition=Ready --timeout=10m
kubectl get datalab s-joe -n workspace
```

`Ready=True` means the requested resources are ready. If it stays false, see
[Check provisioning](usage_concepts.md#check-provisioning).

With public exposure configured and `ingress.domain: lab.acme.com`, open
`https://s-joe.lab.acme.com` from the user's network and sign in as `joe`.
Open the workspace bucket and download a test file.
See [Verify service access](usage_concepts.md#verify-service-access) to
check the S3 endpoint, and [Data and sharing](usage_concepts.md#data-and-sharing)
to disable the browser or keep it internal.

Add [virtual clusters](vcluster.md), [managed stores](usage_concepts.md), or
[named volumes](volumes.md) as needed. Merge the guides' partial `spec`
blocks into your manifest, keep all existing resources, then run
`kubectl apply -f s-joe.yaml` again on the host. For application commands,
use a [virtual cluster profile](vcluster-access.md).
