#!/usr/bin/env python3
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check local Markdown links, images, and section anchors."""

from html.parser import HTMLParser
from pathlib import Path
import subprocess
from urllib.parse import unquote, urlsplit

import markdown

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = '/versioneer-tech/provider-datalab'


class Links(HTMLParser):
    def __init__(self, content):
        super().__init__()
        self.links, self.anchors = [], set()
        self.feed(markdown.markdown(content, extensions=['toc', 'fenced_code', 'tables']))

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if 'id' in values:
            self.anchors.add(values['id'])
        if tag in {'a', 'img'}:
            target = values.get('href' if tag == 'a' else 'src')
            if target:
                self.links.append(target)


def check_links(root, paths):
    resolved_root = root.resolve()
    documents = {}
    anchors = {}
    errors = []
    for path in paths:
        resolved = path.resolve()
        if not resolved.is_relative_to(resolved_root):
            errors.append(f'{path.relative_to(root)}: Markdown file leaves the repository')
        elif resolved.is_file():
            document = Links(resolved.read_text())
            documents[path] = document
            anchors[resolved] = document.anchors
    for path, document in documents.items():
        for link in document.links:
            target = urlsplit(link)
            own_path = None
            if target.netloc == 'github.com':
                for kind in ('blob', 'tree'):
                    prefix = f'{REPOSITORY}/{kind}/main/'
                    if target.path.startswith(prefix):
                        own_path = target.path[len(prefix):]
            elif target.netloc == 'raw.githubusercontent.com':
                prefix = f'{REPOSITORY}/main/'
                if target.path.startswith(prefix):
                    own_path = target.path[len(prefix):]
            if (target.scheme or target.netloc) and own_path is None:
                continue
            resolved = ((root / unquote(own_path)) if own_path is not None else
                        (path.parent / unquote(target.path)) if target.path else path).resolve()
            if not resolved.is_relative_to(resolved_root):
                errors.append(f'{path.relative_to(root)}: link leaves the repository: {link}')
            elif not resolved.exists():
                errors.append(f'{path.relative_to(root)}: missing {link}')
            elif target.fragment and resolved in anchors and unquote(target.fragment) not in anchors[resolved]:
                errors.append(f'{path.relative_to(root)}: missing anchor {link}')
    return errors


def main():
    names = subprocess.check_output(['git', 'ls-files', '--cached', '--others', '--exclude-standard', '-z'], cwd=ROOT).decode().split('\0')
    paths = sorted({ROOT / name for name in names if name.endswith('.md') and
                    not name.startswith(('.codex/', 'build/')) and (ROOT / name).is_file()})
    errors = check_links(ROOT, paths)
    if errors:
        raise SystemExit('\n'.join(errors))
    print(f'Local links and anchors pass in {len(paths)} Markdown files.')


if __name__ == '__main__':
    main()
