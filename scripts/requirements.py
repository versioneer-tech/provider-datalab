#!/usr/bin/env python3
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Export hashed security inventories from the uv project lock."""

import argparse
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
EXPORTS = {
    "scripts/requirements.txt": (),
    "docs/requirements.txt": ("docs",),
    "tools/requirements.txt": ("tools",),
    "tests/s3/requirements.txt": ("test",),
    "tests/raster/requirements.txt": ("browser",),
    "tests/vcluster/requirements.txt": ("catalog",),
    "tests/vcluster/tooling/requirements.txt": ("catalog-build",),
}
HEADER = "# Generated from uv.lock by scripts/requirements.py. Do not edit.\n"


def inventories(root=ROOT):
    outputs = {}
    for name, groups in EXPORTS.items():
        command = ["uv", "export", "--locked", "--format", "requirements.txt",
                   "--no-default-groups", "--no-emit-project", "--no-header",
                   "--no-annotate", "--quiet"]
        for group in groups:
            command.extend(["--only-group" if name.startswith("tests/") else "--group", group])
        result = subprocess.run(command, cwd=root, check=True, capture_output=True, text=True)
        outputs[name] = HEADER + result.stdout
    return outputs


def check(root=ROOT):
    for name, content in inventories(root).items():
        path = root / name
        if not path.is_file() or path.read_text() != content:
            raise ValueError(f"Stale security inventory: {name}")


def export(root=ROOT):
    # Complete every export before changing any inventory.
    outputs = inventories(root)
    for name, content in outputs.items():
        (root / name).write_text(content)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("check", "export"))
    args = parser.parse_args()
    try:
        if args.command == "export":
            export()
        else:
            check()
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        if isinstance(error, subprocess.CalledProcessError) and error.stderr:
            print(error.stderr, end="")
        parser.exit(1, f"{error}\nRun uv lock, then uv run --locked python scripts/requirements.py export.\n")
    print("Security inventories match uv.lock.")


if __name__ == "__main__":
    main()
