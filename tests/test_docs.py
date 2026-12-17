# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check local destinations and the strict documentation build."""

from pathlib import Path
from html.parser import HTMLParser
import runpy
import subprocess
import sys
import tempfile
import unittest

import yaml
import markdown


ROOT = Path(__file__).resolve().parents[1]
DOCS = runpy.run_path(str(ROOT / 'scripts/check-docs.py'))
REPOSITORY = 'https://github.com/versioneer-tech/provider-datalab'


class LinkTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.readme = self.root / 'README.md'
        self.guide = self.root / 'Guide one.md'
        self.guide.write_text('# Valid heading\n\n<a id="old-anchor"></a>\n')

    def errors(self, text):
        self.readme.write_text(text)
        return DOCS['check_links'](self.root, [self.readme, self.guide])

    def test_markdown_symlink_cannot_select_an_outside_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            outside = Path(temporary) / 'outside.md'
            outside.write_text('# Outside\n')
            alias = self.root / 'alias.md'
            alias.symlink_to(outside)
            self.assertEqual(DOCS['check_links'](self.root, [alias]),
                             ['alias.md: Markdown file leaves the repository'])

    def test_markdown_symlink_uses_its_own_directory_for_relative_links(self):
        self.guide.write_text('[Neighbor](neighbor.md)\n')
        neighbor = self.root / 'neighbor.md'
        neighbor.write_text('# Neighbor\n')
        alias = self.root / 'nested/alias.md'
        alias.parent.mkdir()
        alias.symlink_to(self.guide)
        self.assertEqual(DOCS['check_links'](self.root, [self.guide, neighbor, alias]),
                         ['nested/alias.md: missing neighbor.md'])

    def test_encoded_paths_explicit_anchors_and_current_repository_links(self):
        self.assertEqual(self.errors(f'[guide]({REPOSITORY}/blob/main/Guide%20one.md#valid-heading)\n'
                                     '[old](Guide%20one.md#old-anchor)\n'
                                     f'[directory]({REPOSITORY}/tree/main/)\n'), [])

    def test_missing_local_and_repository_files_images_and_anchors_fail(self):
        for link in ('missing.md', 'Guide%20one.md#absent',
                     REPOSITORY + '/blob/main/missing.md',
                     REPOSITORY + '/blob/main/Guide%20one.md#absent',
                     'https://raw.githubusercontent.com/versioneer-tech/provider-datalab/main/missing.md'):
            with self.subTest(link=link):
                self.assertEqual(len(self.errors(f'[link]({link})\n')), 1)
        self.assertEqual(len(self.errors('![missing](missing.png)\n')), 1)

    def test_external_and_other_revision_links_are_outside_local_scope(self):
        self.assertEqual(self.errors('[external](https://example.com/missing.md#absent)\n'
                                     f'[release]({REPOSITORY}/blob/v1.0.0/missing.md#absent)\n'), [])

    def test_links_outside_the_repository_fail_without_reading_the_target(self):
        self.assertIn('leaves the repository', self.errors('[outside](../outside.md)\n')[0])


class StrictBuildTests(unittest.TestCase):
    def test_missing_anchors_and_unrecognized_links_fail_the_site_build(self):
        validation = yaml.safe_load((ROOT / 'mkdocs.yml').read_text()).get('validation', {})
        for link in ('#absent', 'unknown-target/'):
            with self.subTest(link=link), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                (root / 'docs').mkdir()
                (root / 'docs/index.md').write_text(f'# Home\n\n[broken]({link})\n')
                config = root / 'mkdocs.yml'
                config.write_text(yaml.safe_dump({'site_name': 'Test docs', 'plugins': [], 'validation': validation}))
                result = subprocess.run([sys.executable, '-m', 'mkdocs', 'build', '--strict', '-f', str(config)],
                                        capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn(link, result.stdout + result.stderr)


class GeneratedReferenceTests(unittest.TestCase):
    def test_virtual_profile_placeholders_remain_visible_in_html(self):
        api = runpy.run_path(str(ROOT / 'scripts/build-api-docs.py'))
        text = []

        class VisibleText(HTMLParser):
            def handle_data(self, data):
                text.append(data)

        VisibleText().feed(markdown.markdown(api['render']()))
        self.assertIn('vclusters.<instance>.<group>', ''.join(text))


if __name__ == '__main__':
    unittest.main()
