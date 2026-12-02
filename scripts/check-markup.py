#!/usr/bin/env python3
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Lint maintained Markdown and Dockerfiles without changing their format."""

from pathlib import Path
import runpy
import subprocess


ROOT = Path(__file__).resolve().parents[1]


def main():
    security = runpy.run_path(str(ROOT / 'scripts/security.py'))
    paths = security['source_paths'](ROOT)
    # crdoc owns this page's format; freshness, links, and the site build still check it.
    markdown = [str(path) for path in paths if path.suffix == '.md' and str(path) != 'docs/reference-guides/api.md']
    dockerfiles = [str(path) for path in paths if path.name == 'Dockerfile' or
                   path.name.endswith('.Dockerfile') or path.name.startswith('Dockerfile.')]
    if markdown:
        subprocess.run(['rumdl', 'check', '--config', '.markdownlint.json', *markdown], cwd=ROOT, check=True)
    if dockerfiles:
        subprocess.run([str(ROOT / 'build/tools/hadolint'), '--failure-threshold=warning', *dockerfiles],
                       cwd=ROOT, check=True)


if __name__ == '__main__':
    main()
