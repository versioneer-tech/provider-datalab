# Tests

Use the [development setup and check commands](../README.md#development).
The unit suite checks helpers and rendered resources with disposable function
containers and Keycloak. The [integration guide](integration/README.md) covers
deployed service checks and target requirements.

## Select checks

Follow [check selection](../README.md#checks). File and docs checks use
`tests/checks.bash` locally and in CI. Python security-policy tests are part of
the unit suite. Release calls use the same full Tests workflow when the tagged
commit has no qualifying full run. See the [release procedure](../SECURITY.md#candidate-and-publication).

## Unit suite

The full suite renders every base example, compares the output with `dyff`,
and checks behavior against a shared set of function containers. Two workers
run the behavior suites and report their durations. The real Keycloak tests
check login, offline refresh, and token exchange.

For focused commands, see [Focused checks](#focused-checks). Examples `001`, `002`,
and `003` also select the Data exposure, backup/store, and environment checks.
A focused run does not replace full runtime validation.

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
Focused checks do not replace the required full checks before release.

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
| `exposure.py`, `settings.py`, `stores.py`, `registry.py`, `backups.py` | Service settings, routes, images, credentials, and backups. |
| `environment-schema.py`, `environment-selection.py`, `response-ttl.py` | Input validation, environment merging, function TTLs, and readiness. |

Use representative inputs. Snapshots check rendered resource specs. Use
separate assertions for behavior such as credential rotation, data retention,
or denied access. Avoid repeating snapshot fields or fixing a test to an
internal hash, message, or call order unless the behavior requires it.

The disposable unit-test Keycloak server has ten minutes to build and import its test realm.
It checks issued tokens for login, offline refresh, and restricted exchange.
The scenario matrix covers administrators, members, limited identities, and
the service account with unscoped, namespace, cluster-admin, export, API, and
combined requests. It saves role-only results in
`build/permission-scenarios.json`; it saves no tokens or credentials.
A separate login client omits workspace roles despite group membership.
With Full Scope Allowed off, explicit role scope mappings restore `ws_access`
and `ws_api` in a fresh token. Unassigned administrator roles, profile roles,
and roles from another workspace stay absent.

The TLS integration fixture allows ten minutes for startup and fifteen minutes
for deployment rollout. Its first start builds configuration and creates the
database schema.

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
