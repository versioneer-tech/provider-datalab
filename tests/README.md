# Tests

Use the [development setup and check commands](../CONTRIBUTING.md#development).
The unit suite checks helpers and rendered resources with disposable function
containers and Keycloak. The [integration guide](integration/README.md) covers
deployed service checks and target requirements.

## Select checks

Follow [check selection](../CONTRIBUTING.md#checks) for local and CI requirements.

## Unit suite

The full suite renders every base example, compares the output with `dyff`,
and checks behavior against a shared set of function containers. Two workers
run the behavior suites and report their durations. The real Keycloak tests
check login, offline refresh, and token exchange. Role-only results go to
`build/permission-scenarios.json`.

For focused commands, see [Focused checks](#focused-checks). A selected example
runs its snapshots and related behavior checks: `001` adds data browser exposure, `002`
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
uv run --locked bash tests/unit.bash s3
uv run --locked bash tests/integration/verify-s3.bash --exports-only
```

The last command uses the dedicated Kind target by default. Install the current
XRD and test Composition first. It reuses the S3 profile's running Keycloak,
MinIO, Gateway, and certificate. It checks role grants, virtual reads, rejected
requests, and an open download during profile addition and removal. Use the
[S3 integration profile](integration/README.md#run-profiles) to prepare those fixtures.

### HTTP export share checks

Check visibility and STAC access metadata, then render automatic shares and
their readiness:

```bash
uv run --locked python -m unittest discover -s tests -p test_export_shares.py
uv run --locked bash tests/unit.bash exports
```

These checks use synthetic sources. They check generated resources and observed
status, not live HTTP requests.

The full S3 profile also uses small text objects to check anonymous public
HTTP/S3 reads, private bearer downloads, unsigned private-read denial, and
public write denial. It does not need external sample data.

### Shared S3 export scope

Run the token and scope checks with the disposable Keycloak server:

```bash
uv run --locked bash tests/unit.bash iam
```

The consumer has `fullScopeAllowed=false` and no Datalab protocol mappers.
Datalabs `demo-joe` and `demo-jim` both declare `shared` and `imagery` exports.
Joe holds `demo-joe`'s `s3_shared` and `demo-jim`'s `s3_imagery`, plus unrelated
roles.

| Request or change | Expected export roles and audiences |
| --- | --- |
| No export scope | No export roles or Datalab audiences |
| `s3_exports` | `demo-joe`: `s3_shared`; `demo-jim`: `s3_imagery`; both audiences |
| Only `demo-joe`'s role is held | Its role and audience only |
| No export roles are held | No roles are granted and no Datalab audience is added |
| Another approved scope is selected | Its roles and audiences remain |
| `demo-joe`'s client and bindings are removed | `demo-jim`'s access and the shared scope remain |

Joe receives direct grants, John receives group and composite grants, and Jim
receives one export grant. Jane has no export grant. Group and composite grants
give the same selected export roles as direct grants. Workspace roles, virtual
cluster roles, undeclared roles, and stale roles for public exports stay out of
these claims. Pending shared bindings must not block native token exchange.

## Test files

| Files | Checks |
| --- | --- |
| `test_security.py` | Release selection, candidate checks, scan failures, image digest vulnerability exceptions, expiry, and tool integrity. |
| `test_release.py` | Full CI reuse, waiting, fallback, release retries, branch protection, and required job results. |
| `ci-checks.py` | Required check selection, including cancelling staged/unstaged edits and unknown or untracked files. |
| `test_docs.py`, `test_style.py` | Local and repository links, strict site failures, and recursive Action pin checks. |
| `test_requirements.py` | Stale security inventories and unchanged exports after a failed refresh. |
| `test_components.py` | Platform image pins, download integrity, candidate target restrictions, and scan inventory boundaries. |
| `test_build.py`, `test_composition_helpers.py` | Build input, TTL values and stable service credentials. |
| `test_credentials.py`, `test_cleanup.py`, `test_snapshots.py` | Login and token handling, Pod cleanup, snapshot retention and access. |
| `test_postgres.py`, `test_valkey.py`, `test_valkey_acl.py` | PostgreSQL credentials, Valkey ACL readiness, snapshot retention, consistency, failure handling, and replacement. |
| `test_harness.py`, `test_probes.py` | Cluster selection, capability probes, workload health checks, and protection of unrelated resources. |
| `vclusters.py`, `admission/`, `volumes.py` | Virtual cluster access and lifecycle, host volumes, bindings, and admission rules. |
| `token-exchange.py`, `keycloak_policy.py`, `keycloak_s3.py` | Role restrictions, real Keycloak login, refresh and exchange, and shared S3 export scopes. |
| `oauth2.py`, `s3-connections.py`, `service-connections.py` | Discovery and credentials when sources change, disappear, or return. |
| `s3-exports.py`, `test_s3_exports.py` | Export publication and permissions, source path boundaries, rclone lookup, stable S3 Pods, and removal of S3 when no export remains. |
| `export-shares.py`, `test_export_shares.py` | Automatic shares, public/private boundaries, STAC access metadata, and export readiness. |
| `s3/e2e.py`, `s3/exports.py` | Public and private HTTP/S3 access, read-only requests, role grants, and export changes with synthetic objects. |
| `data-status.py`, `exposure.py`, `settings.py`, `stores.py`, `registry.py`, `backups.py` | Browser discovery and readiness, service settings, routes, images, credentials, and backups. |
| `environment-schema.py`, `environment-selection.py`, `response-ttl.py` | Input and complete Datalab documentation example validation, environment merging, function TTLs, and readiness. |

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
| `001` (Joe) | `datalab` | Mixed public/private exports, credential rotation, virtual cluster, bound volume, PostgreSQL |
| `002` (Jim) | `datalab` | No exports, writable data browser, managed stores, and John/Jane membership |
| `003` (Jane) | `datalab-custom` | Private-only export, virtual clusters, bound volume, read-only data browser, PostgreSQL |
| `004` (John) | `datalab-custom` | Public-only export and custom service settings |

Renders go to `/tmp`; snapshots are in `tests/expected/`. Normalize a render
with `uv run --locked python tests/render.py /tmp/rendered.yaml`. Review its differences before
replacing a snapshot. Reuse an example when it covers the behavior under test.
