# Connections and Secret bindings

The provider publishes connection metadata in `status.connections`. Credentials
remain in the referenced Secrets.

First request the [managed service](usage_concepts.md) and, for a binding,
the [virtual cluster](vcluster.md). Read the Datalab through the host API:

```bash
kubectl -n workspace get datalab s-joe -o yaml
```

In `status.connections`, find the required type and name, check `ready: true`,
and read `secretRef`. Replace `s-joe` with your Datalab name.

For example, a ready PostgreSQL connection can look like this:

```yaml
status:
  connections:
  - type: postgres
    name: pg0
    ready: true
    secretRef:
      namespace: workspace
      name: s-joe-postgres-pg0-connection-f693161adf
```

| Type | Name | Secret contents |
| --- | --- | --- |
| `s3` | `primary` | Storage source Secret; AWS keys and optional session token |
| `postgres` | Store name | `host`, `port`, `user`, `password`, `dbname`, `uri`, and JSON `names` |
| `valkey` | Store name | `user`, `password`, JSON `names`, and JSON `prefixes` |
| `registry` | `primary` | `user` and `password` |
| `custom` | Configured Secret name | Source data and usable Secret type |
| `vcluster` | Instance and profile | Public `kubeconfig`, `client-id`, and `issuer-url` |

Each `spec.stores.<name>` entry creates one connection with the same `type`
and name. Its `names` field lists the logical databases or Valkey key prefixes.
Names share the service credentials. Valkey clients must add the selected prefix;
the provider does not enforce prefix access.

Read the Secret name and namespace from `status.connections[].secretRef`.
Managed service and custom connections wait until their published copy matches
the source. S3 requires a current source Secret and a ready observer. Virtual
profiles require ready runtime, routing, RBAC, and identity resources.
Connection readiness does not confirm Secret delivery into a virtual cluster.

The service examples use additional Secrets in the claim namespace:
`<datalab>-s3`, `<datalab>-postgres-<store>`, and
`<datalab>-valkey-<store>`. They supply host, URI, and storage fields.
For bindings, use the Secret reference in status.

An S3 binding copies the input Secret's keys. If an application needs
`AWS_ENDPOINT_URL` or `AWS_REGION`, add them to the input Secret or configure
them separately from the connection metadata.

When the data browser or registry is enabled, `<datalab>-storage` supplies only storage
credentials in the service namespace. Public data browser and S3 proxies use a separate
`<datalab>-oauth2-client` Secret. Neither runtime Secret contains database
credentials. Database outputs are generated independently of storage access.

## Bind a connection

Select a ready `status.connections` entry by `type` and `name`. Add it to
`spec.vclusters.<instance>.secretBindings` with a target namespace and Secret
name. Available service types are `s3`, `postgres`, `valkey`, and
`registry`. Only declared service instances can be selected.

```yaml
spec:
  stores:
    pg0:
      type: postgres
      names: [dev, prod]
      storage: 1Gi
  vclusters:
    vc0:
      secretBindings:
      - type: postgres
        name: pg0
        target:
          namespace: demo
          name: postgres-credentials
```

Merge this block into the existing Datalab manifest and apply it through the
host API. It keeps the `dev` and `prod` databases from
[Managed services](usage_concepts.md#postgresql) and binds their credentials to
`vc0`, in the `demo` namespace used by its `namespace-demo` profile.

The mapping uses the selected connection's `secretRef`. vCluster creates the
target namespace and copies the whole Secret with its original data keys.
It applies source updates and deletion to the copy. Only ready, unambiguous
connections generate mappings; reconciliation removes mappings that are no
longer ready. Check that the target Secret exists before starting the application.

Use the [downloaded virtual profile](vcluster-access.md#download-a-profile) to check
the target, with your own kubeconfig filename:

```bash
kubectl --kubeconfig ./s-joe-vc0.kubeconfig -n demo \
  wait --for=create secret/postgres-credentials --timeout=5m
```

Applications must reload changed files or restart; environment variables do
not update in a running process. Revoke the backend identity when access must end.

### Custom connections

List predefined host Secrets in
`EnvironmentConfig.data.customSecrets`:

```yaml
data:
  customSecrets:
  - name: application-key
  - name: shared-key
    namespace: platform-secrets
```

Without `namespace`, the provider checks the Datalab's service namespace.
Names must be unique. It observes the source without changing it. Missing
optional sources are omitted from status and do not block Datalab readiness.
An available source is listed with `ready: false` until its published copy is
current. Bind it with the same API:

```yaml
spec:
  vclusters:
    vc0:
      secretBindings:
      - type: custom
        name: application-key
        target:
          namespace: demo
          name: application-credentials
```

See [Credential access in SECURITY.md](https://github.com/versioneer-tech/provider-datalab/blob/main/SECURITY.md#credential-access)
for Secret permissions, administrative database accounts, and provider Object access.
