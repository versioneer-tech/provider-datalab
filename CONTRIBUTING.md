# Contribute

Open an issue to discuss a large change before you start work. For a defect,
include the affected version, steps to reproduce it, and the expected result.
Use synthetic data and remove credentials from examples and logs.

Keep pull requests focused. Explain the behavior change and list completed
checks and checks that could not run. Add tests for required behavior, a known
defect, or a material risk. Do not add tests only to increase coverage.
Sign your commits.

Contributions use the [Apache-2.0 license](LICENSE). Keep copyright and upstream
notices. No contributor license agreement is required.

Send vulnerability reports through the [security policy](SECURITY.md#report-a-vulnerability),
not a public issue.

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
uv run --locked python scripts/install-tools.py gitleaks crdoc hadolint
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
[candidate security checks](#local-candidate-checks). Unknown files,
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
installation status, and installed Composition. Use `verify-registry --kind`
with `--candidate` to run only the authenticated registry write and read check
against the installed revision.

The full unit command checks test dependency updates and vulnerabilities first.
Reports stay under `build/test-dependencies/`. Review advisory findings before
using fixtures. Scanner errors and incomplete inventories fail the full check.
Run `uv run --locked bash tests/dependencies.bash` for reports alone. Focused and
fast commands omit this network check.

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

## Local candidate checks

After [development setup](#setup), install the scan tools and use a
new directory for each candidate. These commands preserve earlier reports and
use an empty registry configuration for public images:

```bash
uv run --locked python scripts/install-tools.py crossplane crane trivy
mkdir -p build
run_dir="$(mktemp -d "$PWD/build/candidate-check.XXXXXX")"
export DOCKER_CONFIG="$run_dir/registry"
mkdir -p "$DOCKER_CONFIG"
uv run --locked python scripts/security.py prepare --version 0.0.0-rc.1 \
  --commit "$(git rev-parse HEAD)" --candidate "$run_dir/candidate" --allow-dirty
uv run --locked python scripts/security.py scan --candidate "$run_dir/candidate" \
  --reports "$run_dir/reports" --allow-dirty
uv run --locked python scripts/security.py verify --candidate "$run_dir/candidate" \
  --reports "$run_dir/reports" --allow-dirty
```

Read `summary.md` for findings and errors. `--allow-dirty` is for local checks;
these candidates cannot be published.

## Candidate and publication

1. Update [CHANGELOG.md](CHANGELOG.md) and prepare release notes with behavior
   changes and security fixes. Merge the changes with signed commits and wait
   for their selected checks to pass.
2. From a clean checkout, create and push a tag for that commit with Git.
   Use the same version in the changelog and tag, without a `v` prefix:
   `git -c tag.gpgSign=false tag <version> <commit>`.
3. Check publication, release assets, and versioned documentation. Assess any
   failed scan before retrying.

The [release workflow](.github/workflows/tag.yaml) checks that the commit belongs
to the protected default branch. It reuses full Tests for the exact commit from
a default-branch push, a manual run on that branch, or an earlier release attempt. It waits up
to 90 minutes for active Tests. If no run exists, or only documentation checks
ran, it calls the shared full Tests workflow at the tagged commit. A successful
PR run alone does not qualify. Failures, cancellations, unexpected skips, API
errors, and timeouts block publication without an automatic retry.

After qualification, the workflow rechecks branch protection and ancestry.
It builds the versioned package, runs the Kind registry check against that
package, and scans it. Publication retrieves the candidate and reports by
artifact ID and verifies their contents and current
[risk acceptances](SECURITY.md#scan-policy). It publishes the
checked package without rebuilding it and verifies its registry digest.
Release assets include source, inventories, CycloneDX SBOMs, scan results,
and checksums. Documentation follows artifacts. Alpha, beta, and RC releases
are prereleases; only stable releases advance `latest`.

Published documentation uses the release tag for its downloads, package, and
repository file links. Local previews link to `main`. The navigation's current
security-policy link remains current reporting guidance.

The final `required_publication` job rejects incomplete publication, including
unexpected skips. Only valid CI reuse permits skipped full Tests. Candidate
success includes its required scan.

Publication uses one queue for all tags. Only the newest published stable
release can advance the release and documentation aliases.

After partial publication, use **Re-run failed jobs** in the original Actions
run to reuse the saved candidate and scan reports. The retry verifies existing
draft assets before uploading missing ones. Stop recovery if the saved
artifacts are unavailable or verification fails.

For GPG signing, configure `user.signingkey` and `commit.gpgsign` on the computer
that holds your key. See [commit signing](https://docs.github.com/en/authentication/managing-commit-signature-verification/signing-commits).
CI does not verify commit or tag signatures.
