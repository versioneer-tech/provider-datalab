# <img src="docs/imgs/logo.png" height="48" alt="Versioneer logo" /> Provider Datalab

[![Tests](https://github.com/versioneer-tech/provider-datalab/actions/workflows/pr.yaml/badge.svg?branch=main&event=push)](https://github.com/versioneer-tech/provider-datalab/actions/workflows/pr.yaml)
[![Package version](https://img.shields.io/github/v/tag/versioneer-tech/provider-datalab?include_prereleases&sort=semver&label=package)](https://github.com/versioneer-tech/provider-datalab/pkgs/container/provider-datalab)
[![License](https://img.shields.io/github/license/versioneer-tech/provider-datalab)](LICENSE)

Provider Datalab creates team workspaces on Kubernetes. A `Datalab` resource
declares users, virtual clusters, persistent volumes, and data services.
Crossplane creates them with the platform's identity, network, and storage settings.
A platform operator supplies the host cluster and shared services.

> [!NOTE]
> The `main` branch uses `versioneer.at/v1`.
> The `legacy` branch maintains the latest `0.12.x` releases, the last series
> with direct Educates support and limited to `pkg.internal/v1beta2`.

## Documentation

Use the [documentation site](https://provider-datalab.versioneer.at/),
[installation guide](docs/how-to-guides/installation.md), and
[API reference](docs/reference-guides/api.md).

For dataset access and the Web Editor example, see [S3 clients](docs/how-to-guides/s3-access.md).
For a searchable catalog, see the [STAC example](docs/how-to-guides/vcluster.md#datalab-stac-catalog).

<a id="get-started"></a>
<a id="cluster-prerequisites"></a>

After installation, [create a Datalab](docs/how-to-guides/create-workspace.md)
in your team's claim namespace:

```yaml
apiVersion: versioneer.at/v1
kind: Datalab
metadata:
  name: team-lab
  namespace: workspace
spec:
  users: [joe]
```

Use existing Keycloak usernames. The operator must supply their storage
credentials. Follow [Managed services](docs/how-to-guides/usage_concepts.md) for
services and backups, or [Virtual clusters](docs/how-to-guides/vcluster.md)
for Kubernetes workloads. Complete examples are in [examples/base](examples/base).

## Development

Edit `composition/`, `templates/`, and the embedded scripts. Rebuild
`composition.yaml` after a source change; do not edit that generated file.
The [template guide](templates/README.md) explains the build and resource layout.

### Setup

Use Python from [.python-version](.python-version) and Git. The full unit suite
also needs Docker and Go from [.go-version](.go-version). Cluster tests need
OpenSSL. The tool installer supports Linux AMD64; its versions and checksums
are in [scripts/tools.json](scripts/tools.json).

Set up [uv](https://docs.astral.sh/uv/) and the project from the repository root:

```bash
python3 scripts/install-tools.py uv
export PATH="$PWD/build/tools:$PATH"
uv sync --locked
uv run --locked python scripts/install-tools.py actionlint gitleaks crdoc hadolint
uv run --locked pre-commit install
```

Add tools when you need the corresponding task:

| Task | Install command |
| --- | --- |
| Full unit suite | `uv run --locked python scripts/install-tools.py crossplane dyff crane trivy govulncheck` |
| Kubernetes integration | `uv run --locked python scripts/install-tools.py crossplane kubectl kind helm crane` |
| Package security scans | `uv run --locked python scripts/install-tools.py crossplane crane trivy` |

<a id="build"></a>

### Build and run

```bash
uv run --locked python scripts/build-composition.py
```

The build combines the pipeline, Python steps, templates, and embedded scripts.
Checks reject a stale generated composition. For a test-specific TTL, use a
separate output file as described in the [template guide](templates/README.md).

Regenerate the API reference after an XRD change:

```bash
uv run --locked python scripts/build-api-docs.py
```

File checks reject a stale reference. Release documentation uses the same generator.

### Checks

Review documentation for the affected behavior and reader paths. Check that
names, examples, prerequisites, and limits match the source and that a reader
can complete the task. Automated checks cover all maintained documentation.

Select the required checks for a pull request:

```bash
uv run --locked python scripts/ci-checks.py --base origin/main
```

Use the actual PR base when known. `docs_only=true` requires file/documentation
checks. Otherwise run the full units, applicable integration, and the
[candidate security checks](SECURITY.md#local-candidate-checks). Markdown,
documentation images, and `mkdocs.yml` can qualify as docs only. Dependency or
unknown files, an empty comparison, or a missing base select all checks.
The comparison includes committed, staged, unstaged, and untracked changes.
Draft PRs defer cluster tests until marked ready. Manual CI runs and release
calls select everything. The final CI status is `required_checks`. See the
[release procedure](SECURITY.md#candidate-and-publication) for release validation.

Use the same commands locally and in CI. Run file checks first, then units
before integration:

| Command | What it checks |
| --- | --- |
| `uv run --locked bash tests/checks.bash` | Strict docs and links, Markdown/Dockerfile lint, API reference freshness, workflow syntax, secret detection, generated composition, copyright, and whitespace. No Docker or cluster needed. |
| `uv run --locked bash tests/unit.bash fast` | Python helpers, failure handling, and security/release policy. No Docker needed. |
| `uv run --locked bash tests/unit.bash` | All units, render fixtures, admission rules, and real Keycloak login and token exchange. Needs Docker. |
| `uv run --locked bash tests/integration/run.bash all --kind` | Eight service profiles and S3 access controls on the dedicated Kind cluster. Run after units pass. |

File checks keep each run's reports under `build/file-security/` and build the
documentation in `build/docs-check/`. Use `uv run --locked mkdocs serve` to preview documentation.
For another Kubernetes target, use the explicit connection and storage options
in the [integration guide](tests/integration/README.md).

On Kind, the full integration run also checks a Configuration package from the
Crossplane offline cache. To check a saved candidate, add
`--candidate <directory>/datalab.xpkg`. The runner verifies its digest,
installation status, and installed Composition. The run also checks the
[S3 access examples](tests/README.md#s3-access-examples). Vienna imagery needs
a separate download; the browser check runs separately.

The full unit command checks test dependency updates and vulnerabilities before
running fixtures. Reports stay under `build/test-dependencies/`. Review findings
and check failures before using the fixtures. Test-only findings are advisory;
they do not approve a production candidate. Run `uv run --locked bash tests/dependencies.bash`
for these reports alone. Focused and fast unit commands omit this network check.

See the test documentation for [focused unit and S3 checks](tests/README.md#focused-checks),
[fixture maintenance](tests/README.md#fixtures), and
[test coverage](tests/README.md#test-files). Focused checks do not replace the
required full checks for a runtime change.

### S3 access demo

Follow the [local Kind walkthrough](tests/README.md#s3-access-examples) for
static S3 clients and token access through the TiTiler-openEO Web Editor.
The [S3 access guide](docs/how-to-guides/s3-access.md) explains the access rules.

### Maintain dependencies

Declare Python dependencies in [pyproject.toml](pyproject.toml). The root
[uv.lock](uv.lock) covers build tools, docs, and tests. The `docs`, `tools`, and
`test` groups sync by default. The catalog and its build tools have separate
exports for the container build, including its reviewed source-only dependency.
Browser checks add the optional `browser` group; it has its own audit inventory
and is excluded from the S3 client image.

After an input change, refresh the lock and its hashed requirements exports:

```bash
uv lock
uv run --locked python scripts/requirements.py export
uv sync --locked
```

File checks reject a stale lock or export. Requirements files serve container
builds and scoped security inventories; do not edit them directly.

Review the resolved packages and install behavior, then repeat the locked
sync above and run the relevant checks. See the
[dependency policy](SECURITY.md#dependency-updates-and-tool-installation).

Dependabot checks the root Python lock, Actions, and hooks monthly, and template
images daily. A weekly report covers fixed tools and external inputs. Test images
and Go modules are checked when the full tests run. Run
`uv run --locked python scripts/check-image-updates.py` to report image updates in the other
source formats. Use `--reports <new-directory>` for another run. Scan and test
replacement images before changing their pins. `scripts/components.json` holds
shared platform image pins and checked URLs for charts and bootstrap manifests.
`scripts/components.py` verifies downloaded bytes before installation.
Update the lock and source image defaults together, then run all checks.

See [CONTRIBUTING.md](CONTRIBUTING.md) for pull request guidance.

<a id="security-and-releases"></a>
<a id="health-checks"></a>

## Security

See [SECURITY.md](SECURITY.md) for vulnerability reports, access boundaries,
[health checks](SECURITY.md#health-checks), dependency policy, and the
[release procedure](SECURITY.md#candidate-and-publication).
See [CHANGELOG.md](CHANGELOG.md) for release changes.

## License

[Apache License 2.0](LICENSE).
