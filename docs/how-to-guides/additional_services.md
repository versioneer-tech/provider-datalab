# Connect applications to workspace services

<a id="additional-services"></a>

These examples show how applications use the virtual API, connection Secrets,
and storage. Dask and MLflow use their own deployment instructions; their
sections below are integration notes. The PostgreSQL section includes a
diagnostic Pod manifest.

Install applications through a [virtual cluster profile](vcluster-access.md). Use a
namespace profile for ordinary workloads and an administrator profile for
controllers or CRDs. The commands below use the downloaded profile explicitly:

```bash
kubectl --kubeconfig ./s-joe-vc0.kubeconfig get namespace demo
```

Use your own profile filename and ensure that it permits access to `demo`.
All application commands below use this virtual API. Apply Datalab changes
through the host API as described in [Create a workspace](create-workspace.md).

Request the needed [managed stores](usage_concepts.md#postgresql),
[connection bindings](connections.md), and [persistent volumes](volumes.md)
through the Datalab resource. Then deploy your application image and
configuration through the virtual API.

## Connect to storage and PostgreSQL

The examples below use virtual namespace `demo`. Add these bindings to the
Datalab's existing `vc0` entry. PostgreSQL also needs a `pg0` store with a `dev`
database, as in the
[Managed services example](usage_concepts.md#postgresql).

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
diagnostics. For a persistent service, create an application account with suitable grants
and bind its credentials separately. See
[credential access](https://github.com/versioneer-tech/provider-datalab/blob/main/SECURITY.md#credential-access).

## Dask

Follow [Dask's Kubernetes deployment guide](https://docs.dask.org/en/stable/deploying-kubernetes.html)
for the scheduler, workers, or Dask Gateway. Keep the Python client, scheduler,
and worker environments compatible. Installing Dask Operator or Dask Gateway
needs virtual cluster administrator access.

The commands below assume Dask is already running with a ClusterIP Service
named `dask-scheduler` in `demo`, exposing client port 8786 and dashboard port
8787. Use your deployment's Service name if it differs:

```bash
kubectl --kubeconfig ./s-joe-vc0.kubeconfig -n demo \
  port-forward service/dask-scheduler 8786:8786 8787:8787
```

Keep the forward running. In another terminal, use a compatible local Dask
environment to submit a task:

```python
from dask.distributed import Client

with Client("tcp://127.0.0.1:8786") as client:
    print(client.submit(sum, [1, 2, 3]).result())
```

The result must be `6`. Open `http://127.0.0.1:8787` to check the workers and tasks.

## MLflow

Use the [MLflow tracking server guide](https://mlflow.org/docs/latest/self-hosting/architecture/tracking-server/)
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
`status.connections`; the proxy in `status.exports[].s3` permits reads only. See
[MLflow's S3 artifact settings](https://mlflow.org/docs/latest/self-hosting/architecture/artifact-store/).
If the input Secret omits `AWS_ENDPOINT_URL`, set `MLFLOW_S3_ENDPOINT_URL`
from the connection's `endpoint`. Set `AWS_DEFAULT_REGION` from its `region`
when your object store requires it.

Deploy an MLflow server with the image, Secret values, and persistent mount
described here. For a small single-instance service, mount a PVC at `/mlflow`
and use these process arguments with your bucket name. They are not a
Kubernetes Deployment manifest. The later port forward assumes a Service
named `mlflow` in `demo` on port 5000:

```bash
mlflow server \
  --backend-store-uri sqlite:////mlflow/mlflow.db \
  --artifacts-destination s3://s-joe/mlruns \
  --host 0.0.0.0 \
  --port 5000 \
  --workers 1
```

Use a `Recreate` Deployment strategy so only one Pod writes the SQLite database.
For a shared service, configure database and artifact backups.
Clients can use the server's artifact proxy without storage credentials.

For a Service named `mlflow` in `demo`, connect through the virtual API:

```bash
kubectl --kubeconfig ./s-joe-vc0.kubeconfig -n demo \
  port-forward service/mlflow 5000:5000
```

In another terminal, set the tracking address:

```bash
export MLFLOW_TRACKING_URI=http://127.0.0.1:5000
```

With MLflow installed in that local Python environment, record a small run:

```python
import mlflow

with mlflow.start_run(run_name="connection-check"):
    mlflow.log_param("source", "datalab")
    mlflow.log_metric("check", 1)
    mlflow.log_text("ready\n", "check.txt")
```

Open `http://127.0.0.1:5000` and check that the run contains the parameter,
metric, and `check.txt` artifact. This checks both the metadata database and
the S3 artifact path.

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
