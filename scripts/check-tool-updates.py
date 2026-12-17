#!/usr/bin/env python3
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Report weekly tool and Python updates from upstream release metadata."""

import argparse
from datetime import UTC, datetime
from html import escape
import json
import os
from pathlib import Path
import re
import sys
import urllib.request
from urllib.parse import urlsplit

import yaml

ROOT = Path(__file__).resolve().parents[1]


def fetch(url, structured=True):
    request = urllib.request.Request(url, headers={'User-Agent': 'provider-datalab-update-check'})
    endpoint = urlsplit(url)
    if endpoint.scheme == 'https' and endpoint.netloc == 'api.github.com' and (token := os.getenv('GH_TOKEN')):
        request.add_unredirected_header('Authorization', 'Bearer ' + token)
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response) if structured else response.read().decode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reports', type=Path, default=ROOT / 'build/tool-updates')
    args = parser.parse_args()
    results = []
    for name, spec in json.loads((ROOT / 'scripts/tools.json').read_text()).items():
        item = {'tool': name, 'current': spec['version']}
        try:
            match = re.match(r'https://github.com/([^/]+/[^/]+)/releases/', spec.get('url', ''))
            if 'module' in spec:
                item['latest'] = fetch('https://proxy.golang.org/' + spec['module'] + '/@latest')['Version']
            elif match:
                item['latest'] = fetch('https://api.github.com/repos/' + match[1] + '/releases/latest')['tag_name'].lstrip('v')
            elif name == 'kubectl':
                item['latest'] = fetch('https://dl.k8s.io/release/stable.txt', False).strip().lstrip('v')
            elif name == 'crossplane':
                item['latest'] = fetch('https://api.github.com/repos/crossplane/cli/releases/latest')['tag_name'].lstrip('v')
            elif name == 'helm':
                item['latest'] = fetch('https://api.github.com/repos/helm/helm/releases/latest')['tag_name'].lstrip('v')
            else:
                raise ValueError('No upstream version source')
        except (OSError, ValueError, KeyError) as error:
            item['error'] = str(error)
        results.append(item)
    item = {'tool': 'Python', 'current': '.'.join(map(str, sys.version_info[:3]))}
    try:
        series = (ROOT / '.python-version').read_text().strip()
        versions = set(re.findall(r'href="(' + re.escape(series) + r'\.[0-9]+)/"', fetch('https://www.python.org/ftp/python/', False)))
        item['latest'] = max(versions, key=lambda version: tuple(map(int, version.split('.'))))
    except (OSError, ValueError) as error:
        item['error'] = str(error)
    results.append(item)
    for name, spec in json.loads((ROOT / 'scripts/components.json').read_text())['artifacts'].items():
        item = {'tool': name, 'current': spec['url'].rsplit('/', 1)[-1]}
        try:
            charts = {
                'crossplane-chart': ('https://charts.crossplane.io/stable/index.yaml', 'crossplane'),
                'cnpg-chart': ('https://cloudnative-pg.github.io/charts/index.yaml', 'cloudnative-pg'),
            }
            repositories = {
                'contour-provisioner': 'projectcontour/contour',
                'network-policy': 'kubernetes-sigs/kube-network-policies',
                'nfs-chart': 'kubernetes-csi/csi-driver-nfs',
                'snapshot-crds': 'kubernetes-csi/csi-driver-nfs',
            }
            if name in charts:
                url, chart = charts[name]
                index = yaml.safe_load(fetch(url, False))
                versions = [entry['version'] for entry in index['entries'][chart]
                            if re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', entry['version'])]
                item['latest'] = max(versions, key=lambda version: tuple(map(int, version.split('.'))))
            else:
                item['latest'] = fetch('https://api.github.com/repos/' + repositories[name] + '/releases/latest')['tag_name']
        except (OSError, ValueError, KeyError, StopIteration, yaml.YAMLError) as error:
            item['error'] = str(error)
        results.append(item)
    item = {'tool': 'Go', 'current': (ROOT / '.go-version').read_text().strip()}
    try:
        releases = fetch('https://go.dev/dl/?mode=json')
        item['latest'] = next(entry['version'].removeprefix('go') for entry in releases if entry['stable'])
    except (OSError, ValueError, KeyError, StopIteration) as error:
        item['error'] = str(error)
    results.append(item)
    args.reports.mkdir(parents=True, exist_ok=False)
    (args.reports / 'updates.json').write_text(json.dumps({'checked_at': datetime.now(UTC).isoformat(), 'tools': results}, indent=2) + '\n')
    lines = ['# Tool updates', '', 'Review versions and upstream checksums before changing the tool manifest.', '',
             '| Tool | Current | Upstream |', '| --- | --- | --- |']
    for item in results:
        latest = item.get('latest')
        if 'error' in item:
            error = escape(' '.join(item['error'].split())).replace('|', '&#124;')
            latest = 'Lookup failed. ' + error
        lines.append(f"| {item['tool']} | {item['current']} | {latest} |")
    (args.reports / 'summary.md').write_text('\n'.join(lines) + '\n')
    return any('error' in item for item in results)


if __name__ == '__main__':
    raise SystemExit(main())
