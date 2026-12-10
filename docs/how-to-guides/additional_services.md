# Additional services

Install applications through a [virtual cluster profile](vcluster.md). Use a
namespace profile for ordinary workloads and an administrator profile for
controllers or CRDs. The commands below use the downloaded profile explicitly:

```bash
kubectl --kubeconfig ./s-joe-vc0.kubeconfig get namespace demo
```

Use your own profile filename and ensure that it permits access to `demo`.
All application commands below use this virtual API. Apply Datalab changes
through the host API as described in [Create a workspace](create-workspace.md).

The platform supplies [managed stores](usage_concepts.md#postgresql),
[connection bindings](connections.md), and [persistent volumes](volumes.md).
Application owners supply the application image, configuration, and lifecycle.

## Connect to storage and PostgreSQL

The examples below use virtual namespace `demo`. Add these bindings to the
Datalab's existing `vc0` entry. PostgreSQL also needs a `pg0` store with a `dev`
database, as in the
[Jeff example](https://github.com/versioneer-tech/provider-datalab/blob/main/examples/base/002-lab.yaml).

```yaml
spec:
  vclusters:
    vc0:
      secretBindings:
      - type: s3
        name: primary
        target:
          namespace: demo
          name: mlflow-storage
      - type: postgres
        name: pg0
        target:
          namespace: demo
          name: postgres-credentials
```

After applying the bindings, check the target Secrets through the virtual API:

```bash
kubectl --kubeconfig ./s-joe-vc0.kubeconfig -n demo wait --for=create \
  secret/mlflow-storage secret/postgres-credentials --timeout=5m
```

The PostgreSQL connection uses an administrative account. Use it for approved setup or
diagnostics; ask the operator for an application account with suitable grants
for a persistent service. See
[credential access](https://github.com/versioneer-tech/provider-datalab/blob/main/SECURITY.md#credential-access).

## Dask

Follow [Dask's Kubernetes deployment guide](https://docs.dask.org/en/stable/deploying-kubernetes.html)
for the scheduler, workers, or Dask Gateway. Keep the Python client, scheduler,
and worker environments compatible. Installing the operator or Gateway needs
virtual cluster administrator access.

Use a ClusterIP Service and port forwarding for local access. For a scheduler
Service named `dask-scheduler` in `demo`, open its dashboard with:

```bash
kubectl --kubeconfig ./s-joe-vc0.kubeconfig -n demo \
  port-forward service/dask-scheduler 8787:8787
```

## MLflow

Use the [MLflow tracking server guide](https://mlflow.org/docs/latest/tracking/server/)
for application deployment. Supply an image with MLflow and its S3 dependencies
already installed. Map these environment variables from `mlflow-storage`:

| Environment variable | Secret key |
| --- | --- |
| `MLFLOW_S3_ENDPOINT_URL` | `AWS_ENDPOINT_URL` |
| `AWS_ACCESS_KEY_ID` | `AWS_ACCESS_KEY_ID` |
| `AWS_SECRET_ACCESS_KEY` | `AWS_SECRET_ACCESS_KEY` |
| `AWS_SESSION_TOKEN` | `AWS_SESSION_TOKEN`, when present |

The source Secret must supply the endpoint and credentials for a bucket that
the application can write to. Use the backend S3 connection from
`status.connections`; the proxy in `status.s3` permits reads only. See
[MLflow's S3 artifact settings](https://mlflow.org/docs/latest/self-hosting/architecture/artifact-store/).
If the input Secret omits `AWS_ENDPOINT_URL`, set `MLFLOW_S3_ENDPOINT_URL`
from the connection's `endpoint`. Set `AWS_DEFAULT_REGION` from its `region`
when your object store requires it.

For a small single-instance service, mount a PVC at `/mlflow` and use these
server arguments, with your bucket name:

```bash
mlflow server \
  --backend-store-uri sqlite:////mlflow/mlflow.db \
  --artifacts-destination s3://satellite-data/mlruns \
  --host 0.0.0.0 \
  --port 5000
```

Use a `Recreate` Deployment strategy so only one Pod writes the SQLite database.
For a shared service, arrange a database and artifact backup policy with the
operator. Clients can use the server's artifact proxy without storage credentials.

For a Service named `mlflow` in `demo`, connect through the virtual API:

```bash
kubectl --kubeconfig ./s-joe-vc0.kubeconfig -n demo \
  port-forward service/mlflow 5000:5000
```

In another terminal, set the tracking address:

```bash
export MLFLOW_TRACKING_URI=http://127.0.0.1:5000
```

## PostgreSQL with psql

Replace `__POSTGRES_CLIENT_IMAGE__` with the platform-approved image containing
`psql`. Create a diagnostic Pod that reads the bound connection:

```bash
kubectl --kubeconfig ./s-joe-vc0.kubeconfig -n demo apply -f - <<'EOF'
apiVersion: v1
kind: Pod
metadata:
  name: postgres-check
spec:
  restartPolicy: Never
  automountServiceAccountToken: false
  securityContext:
    runAsNonRoot: true
    runAsUser: 1000
    runAsGroup: 1000
    seccompProfile:
      type: RuntimeDefault
  containers:
  - name: psql
    image: __POSTGRES_CLIENT_IMAGE__
    stdin: true
    tty: true
    command: ["psql", "--dbname=dev"]
    securityContext:
      allowPrivilegeEscalation: false
      capabilities:
        drop: [ALL]
    env:
    - name: PGHOST
      valueFrom:
        secretKeyRef: {name: postgres-credentials, key: host}
    - name: PGPORT
      valueFrom:
        secretKeyRef: {name: postgres-credentials, key: port}
    - name: PGUSER
      valueFrom:
        secretKeyRef: {name: postgres-credentials, key: user}
    - name: PGPASSWORD
      valueFrom:
        secretKeyRef: {name: postgres-credentials, key: password}
EOF
kubectl --kubeconfig ./s-joe-vc0.kubeconfig -n demo \
  wait pod/postgres-check --for=condition=Ready --timeout=5m
kubectl --kubeconfig ./s-joe-vc0.kubeconfig -n demo attach -it postgres-check
```

Check the connection without changing persistent tables:

```sql
\set ON_ERROR_STOP on
CREATE TEMP TABLE datalab_check (value text);
INSERT INTO datalab_check VALUES ('ready');
SELECT value FROM datalab_check;
```

Enter `\q` to exit psql, then remove the diagnostic Pod:

```bash
kubectl --kubeconfig ./s-joe-vc0.kubeconfig -n demo delete pod postgres-check
```

## Keep or remove a service

Before retaining an application, agree with the platform team on storage,
backups, monitoring, maintenance, and deletion. Application-created PVCs need
their own backup policy. [Named Datalab volumes](volumes.md) provide host PVCs
and optional snapshot schedules with a separate lifecycle.
