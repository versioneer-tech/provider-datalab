#!/usr/bin/env python3
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Generate the Datalab API reference from its resource schema."""

import argparse
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

import yaml

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "docs/reference-guides/api.md"


def render():
    crd = yaml.safe_load((ROOT / "xrd.yaml").read_text())
    crd["apiVersion"] = "apiextensions.k8s.io/v1"
    crd["kind"] = "CustomResourceDefinition"
    crd["spec"]["versions"] = [version for version in crd["spec"]["versions"] if version.get("referenceable")]
    with TemporaryDirectory(prefix="datalab-api-") as directory:
        source, output = Path(directory) / "crd.yaml", Path(directory) / "api.md"
        source.write_text(yaml.safe_dump(crd))
        subprocess.run([ROOT / "build/tools/crdoc", "-r", source, "-o", output], check=True)
        content = output.read_text()
    content = re.sub(
        r"https://kubernetes\.io/docs/reference/generated/kubernetes-api/v[^/]+/#objectmeta-v1-meta",
        "https://kubernetes.io/docs/reference/kubernetes-api/definitions/object-meta-v1-meta/",
        content,
    )
    content = re.sub(r"\n{3,}", "\n\n", content).strip() + "\n"
    return "<!-- Generated from xrd.yaml with scripts/build-api-docs.py. -->\n\n" + content


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail if the saved reference is stale.")
    args = parser.parse_args()
    content = render()
    if args.check:
        if not OUTPUT.is_file() or OUTPUT.read_text() != content:
            parser.exit(1, "API reference is stale. Run python3 scripts/build-api-docs.py.\n")
        print("API reference is current.")
    else:
        OUTPUT.write_text(content)


if __name__ == "__main__":
    main()
