# Create a workspace

Assume Joe has registered on your platform with the Keycloak username `joe`.
Create his workspace, `s-joe`, through the host API. You can do this for Joe as
the platform operator, or Joe can do it himself with permission to create
Datalabs in the claim namespace.

Complete [installation](installation.md) first, including object storage and
any public service route used below.

Use the claim namespace and Keycloak realm configured during
[installation](installation.md). Select an existing username in that realm.
Choose a Datalab name that is unique across the host cluster and differs from
the claim namespace. Use 1–63 lowercase letters, digits, or hyphens, starting
and ending with a letter or digit. Do not use `default` or a
name starting with `kube-`.

The input storage Secret must have the same name as the Datalab: `s-joe`
in this example. Its namespace is `storage.secretNamespace` (`datalab` here),
or the claim namespace if that setting is absent.

Save this as `s-joe.yaml`. Replace the names and credential placeholders.
If `datalab/s-joe` already contains the required storage credentials, omit the
Secret document. Creating or changing that Secret needs separate host permissions.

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

This example uses the platform's default service settings. It requests no
virtual cluster, database, or named volume. Add those resources in the
following guides, or follow [Run your first workload](../tutorials/first-workload.md).

Apply it and check readiness:

```bash
kubectl apply -f s-joe.yaml
kubectl wait -n workspace datalab/s-joe --for=condition=Ready --timeout=10m
kubectl get datalab s-joe -n workspace
```

`Ready=True` means the requested resources are ready. If it stays false, see
[Check provisioning](usage_concepts.md#check-provisioning).

The data browser is enabled by default. With public exposure configured and
`ingress.domain: lab.acme.com`, open `https://s-joe.lab.acme.com` from the user's
network and sign in as `joe`. Open the workspace bucket and download a test
file. See [Verify service access](usage_concepts.md#verify-service-access) to
check the S3 endpoint, and [Data and sharing](usage_concepts.md#data-and-sharing)
to disable the browser or keep it internal.
Then add [virtual clusters](vcluster.md) or [managed services](usage_concepts.md).

The other guides show partial `spec` blocks. Merge them into this Datalab's
manifest, keep the existing stores, volumes, and virtual clusters, then run
`kubectl apply -f s-joe.yaml` again. Use the host cluster for Datalab changes
and a [virtual cluster profile](vcluster-access.md#download-a-profile) for application commands.
