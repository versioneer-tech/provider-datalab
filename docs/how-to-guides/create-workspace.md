# Create a workspace

After [installation](installation.md), ask the operator for your claim
namespace and an existing Keycloak username. Choose a Datalab name that is
unique across the host cluster and differs from the claim namespace.

The input storage Secret must have the same name as the Datalab: `team-lab`
in this example. Its namespace is `storage.secretNamespace` (`datalab` here),
or the claim namespace if that setting is absent.

Save this as `team-lab.yaml`. Replace the names and credential placeholders.
Omit the Secret if the operator already supplies it.

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: team-lab
  namespace: datalab
type: Opaque
stringData:
  AWS_ACCESS_KEY_ID: <KEY_ID>
  AWS_SECRET_ACCESS_KEY: <SECRET>
---
apiVersion: versioneer.at/v1
kind: Datalab
metadata:
  name: team-lab
  namespace: workspace
spec:
  users: [joe]
```

Apply it and check readiness:

```bash
kubectl apply -f team-lab.yaml
kubectl wait -n workspace datalab/team-lab --for=condition=Ready --timeout=10m
kubectl get datalab team-lab -n workspace
```

`Ready=True` means the requested resources are ready. If it stays false, see
[Check provisioning](usage_concepts.md#check-provisioning).
Then add [virtual clusters](vcluster.md) or [managed services](usage_concepts.md).

The other guides show partial `spec` blocks. Merge them into this Datalab's
manifest, keep the existing stores, volumes, and virtual clusters, then run
`kubectl apply -f team-lab.yaml` again. Use the host cluster for Datalab changes
and a [virtual cluster profile](vcluster.md#download-a-profile) for application commands.
