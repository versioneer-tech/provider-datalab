#!/usr/bin/env python3
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check documentation inputs, locked dependencies, and immutable references."""

from pathlib import Path
import json
import re
import runpy
import tomllib

import yaml

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = 'https://github.com/versioneer-tech/provider-datalab'


def action_references(value):
    if isinstance(value, dict):
        for key, child in value.items():
            if key == 'uses' and isinstance(child, str):
                yield child
            else:
                yield from action_references(child)
    elif isinstance(value, list):
        for child in value:
            yield from action_references(child)


def check_action_pins(root):
    errors = []
    for directory in (root / '.github/workflows', root / '.github/actions'):
        for path in sorted(directory.rglob('*')):
            if not path.is_file() or path.suffix not in {'.yml', '.yaml'}:
                continue
            for reference in action_references(yaml.safe_load(path.read_text())):
                if not (reference.startswith('./') or
                        re.fullmatch(r'[^@\s]+@[0-9a-f]{40}', reference) or
                        re.fullmatch(r'docker://[^@\s]+@sha256:[0-9a-f]{64}', reference)):
                    errors.append(f'{path.relative_to(root)}: Action needs an immutable pin: {reference}')
    return errors


def main():
    errors = []

    def require(condition, message):
        if not condition:
            errors.append(message)

    config = yaml.safe_load((ROOT / 'mkdocs.yml').read_text())
    require(config.get('site_url') == 'https://provider-datalab.versioneer.at/' and
            config.get('repo_url') == REPOSITORY, 'MkDocs URLs must use the canonical destinations.')
    theme = config.get('theme', {})
    for key in ('logo', 'favicon'):
        require(bool(theme.get(key)) and (ROOT / 'docs' / theme[key]).is_file(),
                f'MkDocs {key} asset is missing.')
    require(config.get('extra', {}).get('version', {}).get('provider') == 'mike',
            'MkDocs version selection needs mike.')
    require(all(config.get('validation', {}).get('links', {}).get(key) == 'warn'
                for key in ('anchors', 'unrecognized_links')),
            'MkDocs must reject missing anchors and unrecognized links in strict mode.')

    project = tomllib.loads((ROOT / 'pyproject.toml').read_text())
    require(project.get('tool', {}).get('uv', {}).get('package') is False and
            {'docs', 'tools', 'test'} <= set(project['tool']['uv'].get('default-groups', [])),
            'The tooling project needs default docs, tools, and test groups.')
    require((ROOT / 'uv.lock').is_file(), 'The uv lock is missing.')
    hooks = yaml.safe_load((ROOT / '.pre-commit-config.yaml').read_text())
    require(hooks.get('default_install_hook_types') == ['pre-commit'], 'Install only the used hook stage.')
    for repo in hooks['repos']:
        require(repo['repo'] == 'local' or re.fullmatch(r'[0-9a-f]{40}', str(repo.get('rev', ''))),
                'External hooks need full commit pins.')
        for hook in repo['hooks']:
            require(hook.get('language') == 'system' and hook.get('entry', '').startswith('uv run --locked '),
                    'Hooks must use the locked uv project.')
    errors.extend(check_action_pins(ROOT))
    security = runpy.run_path(str(ROOT / 'scripts/security.py'))
    for reference in security['external_images'](ROOT):
        require(bool(re.search(r'@sha256:[0-9a-f]{64}$', reference)), f'Image needs a digest: {reference}')
    tools = json.loads((ROOT / 'scripts/tools.json').read_text())
    artifacts = json.loads((ROOT / 'scripts/components.json').read_text())['artifacts']
    for name, spec in {**tools, **artifacts}.items():
        require(bool(re.fullmatch(r'h1:[A-Za-z0-9+/]{43}=', spec.get('module_sum', ''))) if "module" in spec else
                bool(re.fullmatch(r'[0-9a-f]{64}', spec.get('sha256', ''))),
                f'{name} needs a fixed download checksum.')
    require('commitizen' not in (ROOT / 'pyproject.toml').read_text().lower() and
            'commitizen' not in (ROOT / '.pre-commit-config.yaml').read_text().lower(),
            'Commitizen is outside the common tooling.')
    if errors:
        raise SystemExit('\n'.join(errors))
    print('Documentation inputs and dependency integrity checks pass.')


if __name__ == '__main__':
    main()
