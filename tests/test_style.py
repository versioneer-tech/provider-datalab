# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check immutable Action pins in all supported YAML locations."""

from pathlib import Path
import runpy
import tempfile
import unittest


STYLE = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts/check-style.py'))


class ActionPinTests(unittest.TestCase):
    def test_nested_workflows_and_composites_reject_mutable_pins(self):
        for directory in ('.github/workflows/nested', '.github/actions/group/tool'):
            for suffix in ('.yml', '.yaml'):
                with self.subTest(directory=directory, suffix=suffix), tempfile.TemporaryDirectory() as temporary:
                    root = Path(temporary)
                    path = root / directory / ('action' + suffix)
                    path.parent.mkdir(parents=True)
                    path.write_text('runs:\n  steps:\n    - {uses: actions/checkout@v7}\n')
                    errors = STYLE['check_action_pins'](root)
                    self.assertEqual(len(errors), 1)
                    self.assertIn(str(path.relative_to(root)), errors[0])

    def test_local_commit_and_image_digest_pins_are_allowed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / '.github/actions/nested/action.yml'
            path.parent.mkdir(parents=True)
            path.write_text('runs:\n  steps:\n' + ''.join(
                f'    - uses: {reference}\n' for reference in
                ('./.github/actions/local', 'actions/checkout@' + 'a' * 40,
                 'docker://alpine:3@sha256:' + 'b' * 64)))
            self.assertEqual(STYLE['check_action_pins'](root), [])
            path.write_text('runs:\n  steps:\n    - uses: docker://alpine:3\n')
            self.assertEqual(len(STYLE['check_action_pins'](root)), 1)


if __name__ == '__main__':
    unittest.main()
