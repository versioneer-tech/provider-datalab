# <img src="docs/imgs/logo.png" height="48" alt="Versioneer logo" /> Provider Datalab

[![Tests](https://github.com/versioneer-tech/provider-datalab/actions/workflows/pr.yaml/badge.svg?branch=main&event=push)](https://github.com/versioneer-tech/provider-datalab/actions/workflows/pr.yaml)
[![Package version](https://img.shields.io/github/v/tag/versioneer-tech/provider-datalab?include_prereleases&sort=semver&label=package)](https://github.com/versioneer-tech/provider-datalab/pkgs/container/provider-datalab)
[![License](https://img.shields.io/github/license/versioneer-tech/provider-datalab)](LICENSE)

Provider Datalab supports self-service team workspaces on Kubernetes. A `Datalab` resource
declares users, virtual clusters, persistent volumes, and data services.
Crossplane creates them with the platform's identity, network, and storage settings.
Workspace owners can manage this resource when the platform grants them access.
The platform operator manages the host cluster and shared services.

> [!NOTE]
> The `main` branch uses `versioneer.at/v1`.
> The `legacy` branch maintains the latest `0.12.x` releases, the last series
> with direct Educates support and limited to `pkg.internal/v1beta2`.

## Documentation

Use the [documentation site](https://provider-datalab.versioneer.at/).
Select your installed package version in the documentation site's version menu.
The [overview](docs/overview.md) explains the host and virtual APIs.
Platform operators start with [Installation](docs/how-to-guides/installation.md).
For application access, use [Access a virtual cluster](docs/how-to-guides/vcluster-access.md)
and [Run your first workload](docs/tutorials/first-workload.md).
Use the [API reference](docs/reference-guides/api.md) to look up resource fields.

<a id="get-started"></a>
<a id="cluster-prerequisites"></a>

After installation, [create a Datalab](docs/how-to-guides/create-workspace.md)
in your team's claim namespace:

```yaml
apiVersion: versioneer.at/v1
kind: Datalab
metadata:
  name: s-joe
  namespace: workspace
spec:
  users: [joe]
```

Use existing Keycloak usernames. For object-storage services, create the
Datalab's [input storage Secret](docs/how-to-guides/installation.md#6-supply-storage-credentials).
Follow [Managed services](docs/how-to-guides/usage_concepts.md) for
services and backups, or [Virtual clusters](docs/how-to-guides/vcluster.md)
for Kubernetes workloads. Complete examples are in [examples/base](examples/base).

## Development

Edit `composition/`, `templates/`, and the embedded scripts. Rebuild
`composition.yaml` after a source change; do not edit that generated file.
The [template guide](templates/README.md) explains the build and resource layout.

### Setup

Use Python from [.python-version](.python-version), Go from [.go-version](.go-version),
and Git. Setup builds `crdoc` with Go. The full unit suite also needs Docker;
cluster tests need OpenSSL. The tool installer supports Linux AMD64; its
versions and checksums are in [scripts/tools.json](scripts/tools.json).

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

File checks reject a stale reference.

### Checks

Select the required checks for a pull request:

```bash
uv run --locked python scripts/ci-checks.py --base origin/main
```

Use the actual PR base when known. The comparison includes committed, staged,
unstaged, and untracked changes. `docs_only=true` requires file/documentation
checks. Otherwise run full units, applicable integration, and
[candidate security checks](SECURITY.md#local-candidate-checks). Unknown files,
an empty comparison, or a missing base select all checks.
Use these commands locally and in CI, in this order:

| Command | What it checks |
| --- | --- |
| `uv run --locked bash tests/checks.bash` | Strict docs and links, Markdown/Dockerfile lint, API reference freshness, workflow syntax, secret detection, generated composition, copyright, and whitespace. No Docker or cluster needed. |
| `uv run --locked bash tests/unit.bash fast` | Python helpers, failure handling, and security/release policy. No Docker needed. |
| `uv run --locked bash tests/unit.bash` | All units, render fixtures, admission rules, and real Keycloak login and token exchange. Needs Docker. |
| `uv run --locked bash tests/integration/run.bash all --kind` | Eight service profiles and S3 access controls on the dedicated Kind cluster. Run after units pass. |

File checks save reports under `build/file-security/` and the site in
`build/docs-check/`. Preview it with `uv run --locked mkdocs serve`.
Check changed guides for usable steps, consistent names, and accurate limits.
For another Kubernetes target, use the [integration guide](tests/integration/README.md).

On Kind, the full integration run also checks a Configuration package from the
Crossplane offline cache. To check a saved candidate, add
`--candidate <directory>/datalab.xpkg`. The runner verifies its digest,
installation status, and installed Composition.

The full unit command checks test dependency updates and vulnerabilities first.
Reports stay under `build/test-dependencies/`; test-only findings are advisory.
Review them before using fixtures. Run `uv run --locked bash tests/dependencies.bash`
for reports alone. Focused and fast commands omit this network check.

Draft PRs defer cluster tests. Manual and release calls select all checks.
The final CI status is `required_checks`; see [CI and release policy](SECURITY.md#build-and-release-checks).

See the test documentation for [focused unit and S3 checks](tests/README.md#focused-checks),
[fixture maintenance](tests/README.md#fixtures), and
[test coverage](tests/README.md#test-files). Focused checks do not replace the
required full checks for a runtime change.

### Maintain dependencies

Declare Python dependencies in [pyproject.toml](pyproject.toml). The root
[uv.lock](uv.lock) covers build tools, docs, and tests. The `docs`, `tools`, and
`test` groups sync by default.
The virtual cluster HTTP probe has a separate export for its PostgreSQL client dependency.

After an input change, refresh the lock and its hashed requirements exports:

```bash
uv lock
uv run --locked python scripts/requirements.py export
uv sync --locked
```

File checks reject a stale lock or export. Requirements files serve container
builds and scoped security inventories; do not edit them directly.
Review resolved packages and install behavior, then run the selected checks.
See the [dependency policy](SECURITY.md#dependency-updates-and-tool-installation)
for schedules and update review. Run `uv run --locked python scripts/check-image-updates.py`
for the image report; use `--reports <new-directory>` to save another run.
`scripts/components.json` holds shared platform pins and checked download URLs;
`scripts/components.py` verifies downloaded bytes before installation.
Update the pins with affected source defaults, then run all checks.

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
