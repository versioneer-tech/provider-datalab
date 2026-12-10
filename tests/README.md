# Tests

Use the [development setup and check commands](../README.md#development).
The unit suite checks helpers and rendered resources with disposable function
containers and Keycloak. The [integration guide](integration/README.md) covers
deployed service checks and target requirements.

## Select checks

Follow [check selection](../README.md#checks) for local and CI requirements.

## Unit suite

The full suite renders every base example, compares the output with `dyff`,
and checks behavior against a shared set of function containers. Two workers
run the behavior suites and report their durations. The real Keycloak tests
check login, offline refresh, and token exchange. Role-only results go to
`build/permission-scenarios.json`.

For focused commands, see [Focused checks](#focused-checks). A selected example
runs its snapshots and related behavior checks: `001` adds Data exposure, `002`
adds backups and stores, and `003` adds service settings. It omits unrelated
suites and dependency reports. Use the full command for runtime validation.

## Focused checks

Render one example or run one helper suite from the repository root:

```bash
uv run --locked bash tests/unit.bash 001
uv run --locked python -m unittest discover -s tests -p test_credentials.py -v
```

Use [Fixtures](#fixtures) to review and replace an expected render.

### Focused S3 checks

For virtual S3 export changes, focused iteration can use:

```bash
uv run --locked python -m unittest discover -s tests -p test_s3_exports.py
uv run --locked python tests/s3-exports.py
uv run --locked bash tests/integration/verify-s3.bash --exports-only
```

The last command uses the dedicated Kind target by default. Install the current
XRD and test Composition first. It reuses the S3 profile's running Keycloak,
MinIO, Gateway, and certificate. It checks role grants, virtual reads, rejected
requests, and an open download during profile addition and removal. Use the
[S3 integration profile](integration/README.md#run-profiles) to prepare those fixtures.

## S3 access examples

Use the dedicated `provider-datalab-it` Kind cluster to check static S3
credentials and [token access to one export](../docs/how-to-guides/s3-access.md).

### What the demo deploys

Joe's workspace is `test-raster-joe`; Jim's is `test-raster-jim`. The runner
creates these Datalabs and the `test-raster` namespace for clients, a STAC
catalogue, and raster services. It uses the platform's Keycloak, MinIO, and Contour. The
[example files](../examples/raster-access/) contain image pins, export mappings,
caller-token adapters, and the Web Editor configuration.

The demo runs the EOAPIC STAC catalogue, STAC Auth Proxy, TiTiler-openEO,
and TiTiler-STACAPI. Static clients connect to MinIO with their assigned keys.
TiTiler-openEO and TiTiler-STACAPI read through the Datalab S3 gateway with the caller's token.
They receive public profiles and a CA certificate, without backend Secrets
or Kubernetes credentials. The adapters support the pinned example images.

The Web Editor uses `http://titiler-openeo.localhost:8080`, with the backend at
`/backend/` and Keycloak at `/auth/`. These local HTTP settings and test users
are for the dedicated cluster. Batch jobs and persistent services are disabled.

### Example files and uploaded data

Download the fixture with
[package-r's Vienna command](https://github.com/versioneer-tech/package-r/blob/main/tests/README.md#test-data).
The runner uploads the files to
`s3://test-raster-joe-shared/imagery/vienna-s2l2a-26/` and registers three STAC
items. [vienna.json](../examples/raster-access/vienna.json) defines the scenes
and expected raster properties. Small synthetic COGs test permission boundaries
without this download.

### Prepare or resume the demo

Complete the [development setup](../README.md#setup) and install the integration
tools. Run from the repository root:

```bash
uv run --locked python tests/integration/verify-raster.py --prepare \
  --vienna-data ../package-r/tests/data/vienna-s2l2a-26
```

This prepares Kind and the platform, then runs the two access examples.
It keeps resources for inspection. Without `--vienna-data`, a fresh setup runs
synthetic checks and reports the Vienna checks as skipped. The full integration
command also runs these access checks; it does not download imagery or run a browser.

To reuse retained resources and uploaded data:

```bash
uv run --locked python tests/integration/verify-raster.py --resume
```

Add `--prepare` if the cluster or platform needs to start again.

### Check static S3 clients

Run the three static clients:

```bash
for user in joe jane jim; do
  kubectl --kubeconfig /tmp/provider-datalab-it.kubeconfig \
    --context kind-provider-datalab-it -n test-raster \
    exec deployment/static-"${user}" -- \
    python -u /example/static_client.py "${user}"
done
```

Each client must print `PASS`. Jane is a member of Joe's workspace, so Joe
and Jane use Joe's keys and can write. Jim uses
his own keys: shared-bucket reads succeed; private-bucket reads, writes, and
deletes fail. With the Vienna fixture loaded, all three also read the same RGB COG.

Provider Storage and Workspace API are not installed. The fixture applies the
bucket policy and delivers credentials directly. It does not test the bucket-grant
controller or authorization of credential downloads.

### Open the Web Editor

Forward the Web Editor and its backend and sign-in proxies:

```bash
kubectl --kubeconfig /tmp/provider-datalab-it.kubeconfig \
  --context kind-provider-datalab-it -n test-raster \
  port-forward service/webeditor 8080:8080
```

Open <http://titiler-openeo.localhost:8080>. The backend and Vienna graph are
preset. Get John's generated password in your terminal:

```bash
kubectl --kubeconfig /tmp/provider-datalab-it.kubeconfig \
  --context kind-provider-datalab-it -n test-raster exec deployment/client -- \
  python -c 'import json; print(json.load(open("/tmp/raster-identities.json"))["john"]["password"])'
```

1. Select **Log in with OIDC** and sign in as `john`.
2. Select **Data Processing → Run directly**. The result request must return
   HTTP `200` and download a Vienna GeoTIFF.
3. In **Code**, change `/shared-rasters/` in the source URL to `/private/` and
   run again. The result must return HTTP `403`. Restore the shared URL afterward.

See the [S3 access guide](../docs/how-to-guides/s3-access.md#view-and-process-the-raster)
for the graph, raster properties, and screenshots. The local API reference is
<http://titiler-openeo.localhost:8080/backend/api.html>.

### Checks and results

Access checks cover static grants, export roles, denied reads and writes,
revocation in fresh tokens, catalogue visibility, and concurrent caller isolation.
With Vienna data, they also compare source hashes and processed pixels, CRS,
transform, and NoData. Reports and raster outputs go to a new directory under
`build/raster-access/`.

After loading Vienna data, install the
[Chromium headless shell](https://playwright.dev/python/docs/browsers#chromium-headless-shell)
and run the browser check separately:

```bash
uv run --locked --group browser playwright install --only-shell chromium
uv run --locked --group browser python tests/raster/webeditor.py
```

The browser checks sign-in, a GeoTIFF download, private-export denial, and
session recovery after reload. It saves the raster, screenshot, and results
under `build/raster-access/webeditor.*`, without tokens or passwords.
Use `--browser /path/to/chromium` for an installed browser. The test removes
only the port forward that it starts.

## Test files

| Files | Checks |
| --- | --- |
| `test_security.py` | Release selection, candidate checks, scan failures, image digest vulnerability exceptions, expiry, and tool integrity. |
| `test_release.py` | Full CI reuse, waiting, fallback, release retries, branch protection, and required job results. |
| `ci-checks.py` | Required check selection, including cancelling staged/unstaged edits and unknown or untracked files. |
| `test_docs.py`, `test_style.py` | Local and repository links, strict site failures, and recursive Action pin checks. |
| `test_requirements.py` | Stale security inventories and unchanged exports after a failed refresh. |
| `test_build.py`, `test_composition_helpers.py` | Build input, TTL values and stable service credentials. |
| `test_credentials.py`, `test_cleanup.py`, `test_snapshots.py` | Login and token handling, Pod cleanup, snapshot retention and access. |
| `test_postgres.py`, `test_valkey.py`, `test_valkey_acl.py` | PostgreSQL credentials, Valkey ACL readiness, snapshot retention, consistency, failure handling, and replacement. |
| `test_harness.py`, `test_probes.py` | Cluster selection, capability probes, workload health checks, and protection of unrelated resources. |
| `vclusters.py`, `admission/`, `volumes.py` | Virtual cluster access and lifecycle, host volumes, bindings, and admission rules. |
| `token-exchange.py`, `keycloak_policy.py` | Role restrictions and real Keycloak login, refresh, and exchange. |
| `oauth2.py`, `s3-connections.py`, `service-connections.py` | Discovery and credentials when sources change, disappear, or return. |
| `s3-exports.py`, `test_s3_exports.py` | Export publication and permissions, source path boundaries, rclone lookup, stable Pods, and removal of S3 when no export remains. |
| `raster/`, `integration/verify-raster.py` | Direct static S3 access, read-only bucket grants, export roles, real Vienna rasters, and Web Editor sign-in and processing with TiTiler-openEO. |
| `exposure.py`, `settings.py`, `stores.py`, `registry.py`, `backups.py` | Service settings, routes, images, credentials, and backups. |
| `environment-schema.py`, `environment-selection.py`, `response-ttl.py` | Input validation, environment merging, function TTLs, and readiness. |

Use representative inputs. Snapshots check rendered resource specs. Use
separate assertions for behavior such as credential rotation, data retention,
or denied access. Avoid repeating snapshot fields or fixing a test to an
internal hash, message, or call order unless the behavior requires it.

## Fixtures

Inputs are in [`examples/base/`](../examples/base).
[`environmentconfig.yaml`](environmentconfig.yaml) supplies `datalab` and
`datalab-custom`. Storage fixtures use different endpoints to check that Secret
values take precedence over environment settings.

| Example | Environment | Main checks |
| --- | --- | --- |
| `001` | `datalab` | Data and credential rotation |
| `002` | `datalab` | Writable Data and managed stores |
| `003` | `datalab-custom` | Virtual clusters, bound volume, read-only Data, PostgreSQL |
| `004` | `datalab-custom` | Custom service settings |

Renders go to `/tmp`; snapshots are in `tests/expected/`. Normalize a render
with `uv run --locked python tests/render.py /tmp/rendered.yaml`. Review its differences before
replacing a snapshot. Reuse an example when it covers the behavior under test.

## STAC example image

Build the image for the [STAC example](../examples/vcluster/stac-fastapi.yaml)
from the repository root. Push it to a registry that the host nodes can read:

```bash
docker build -f tests/vcluster/catalog.Dockerfile -t registry.acme.com/team/catalog:demo .
docker push registry.acme.com/team/catalog:demo
```

Use that reference for `__CATALOG_IMAGE__` in the example. Follow the
[catalog guide](../docs/how-to-guides/vcluster.md#datalab-stac-catalog) to run it.
