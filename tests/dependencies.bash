#!/usr/bin/env bash
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

for tool in trivy govulncheck; do
  [[ -x "build/tools/${tool}" ]] || { printf 'Install the test scan tool: %s\n' "${tool}" >&2; exit 1; }
done
python3 -c 'import pip_audit, packaging'
mkdir -p build/test-dependencies
reports="$(mktemp -d "$PWD/build/test-dependencies/run.XXXXXX")"
printf 'Test dependency reports: %s\n' "${reports}"
python3 scripts/security.py prepare --scope test --version 0.0.0-rc.1 --commit "$(git rev-parse HEAD)" \
  --candidate "${reports}/candidate" --allow-dirty

# Update lookups are advisory. The security scanner fails on incomplete checks.
if ! python3 scripts/check-image-updates.py --scope test --reports "${reports}/updates"; then
  printf 'Review the test dependency update lookup failures in %s.\n' "${reports}/updates"
fi
python3 scripts/security.py scan --scope test --candidate "${reports}/candidate" \
  --reports "${reports}/security" --allow-dirty
