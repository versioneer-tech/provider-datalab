#!/usr/bin/env python3
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Publish checked candidates and download published scan inputs."""

import argparse
import gzip
import importlib.util
import json
import subprocess
import tarfile
import tempfile
from pathlib import Path
from urllib.parse import quote

SPEC = importlib.util.spec_from_file_location("release_security", Path(__file__).with_name("security.py"))
SECURITY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SECURITY)


def api(path, *arguments):
    return json.loads(SECURITY.run(["gh", "api", path, *arguments], capture_output=True, text=True).stdout)


def check_remote_tag(repository, tag, commit):
    target = api(f"repos/{repository}/git/ref/tags/{tag}")["object"]
    while target["type"] == "tag":
        target = api(f"repos/{repository}/git/tags/{target['sha']}")["object"]
    if target["type"] != "commit" or target["sha"] != commit:
        raise ValueError("Release tag does not match the checked commit")


def list_releases(repository):
    result = SECURITY.run(["gh", "api", "--paginate", "--slurp", f"repos/{repository}/releases"],
                          capture_output=True, text=True)
    return [release for page in json.loads(result.stdout) for release in page]


def find_release(repository, tag, marker):
    matches = []
    prefix = f"<!-- publication {tag} "
    for release in list_releases(repository):
        markers = [line for line in (release.get("body") or "").splitlines() if line.startswith(prefix)]
        if release["tag_name"] != tag and not (release["draft"] and markers):
            continue
        if markers and markers != [marker]:
            raise ValueError(f"Release {release['id']} was created for different publication inputs")
        matches.append(release)
    if len(matches) > 1:
        raise ValueError("Multiple releases match the publication tag: " + ", ".join(str(item["id"]) for item in matches))
    return matches[0] if matches else None


def advances_latest(tag, releases):
    if "-" in tag:
        return False
    versions = [tuple(map(int, item["tag_name"].split("."))) for item in releases
                if not item.get("draft") and not item.get("prerelease") and
                SECURITY.VERSION.fullmatch(item["tag_name"]) and "-" not in item["tag_name"]]
    return not versions or tuple(map(int, tag.split("."))) >= max(versions)


def download(repository, tag, destination):
    if not SECURITY.VERSION.fullmatch(tag):
        raise ValueError("Invalid release tag")
    release = api(f"repos/{repository}/releases/tags/{tag}")
    if release["draft"]:
        raise ValueError("Draft releases cannot be scanned")
    destination.mkdir(parents=True, exist_ok=False)
    names = ("security-manifest.json", "datalab.xpkg", "source.tar.gz", "package.cdx.json", "external-components.json")
    for name in names:
        SECURITY.run(["gh", "release", "download", tag, "--repo", repository, "--pattern", name, "--dir", destination])
    manifest = SECURITY.verify(destination, version=tag)
    check_remote_tag(repository, tag, manifest["commit"])
    for reference in (manifest["image"] + ":" + tag, manifest["image"] + "@" + manifest["image_digest"]):
        actual = SECURITY.run([SECURITY.tool("crane"), "digest", reference], capture_output=True, text=True).stdout.strip()
        if actual != manifest["image_digest"]:
            raise ValueError("Published package digest does not match: " + reference)


def report_archive(reports, target):
    # Fixed archive headers keep the same reports identical on retry.
    with target.open("wb") as output, gzip.GzipFile(fileobj=output, mode="wb", mtime=0, filename="") as compressed:
        with tarfile.open(fileobj=compressed, mode="w") as bundle:
            for path in sorted(reports.rglob("*")):
                if path.is_symlink() or (not path.is_file() and not path.is_dir()):
                    raise ValueError("Unexpected security report member")
                if path.is_file():
                    member = tarfile.TarInfo("scan-records/" + path.relative_to(reports).as_posix())
                    member.size = path.stat().st_size
                    with path.open("rb") as source:
                        bundle.addfile(member, source)


def upload_assets(repository, tag, commit, assets):
    # Bind an untagged draft to the original artifacts before the first upload.
    publication = next(path for path in assets if path.name == "publication.json")
    marker = f"<!-- publication {tag} {SECURITY.checksum(publication)} -->"
    release = find_release(repository, tag, marker)
    if release is None:
        release = api(f"repos/{repository}/releases", "--method", "POST",
                      "-f", "tag_name=" + tag, "-f", "target_commitish=" + commit, "-f", "body=" + marker,
                      "-F", "draft=true", "-F", "generate_release_notes=true",
                      "-F", "prerelease=" + str("-" in tag).lower())
        if not release.get("draft") or marker not in (release.get("body") or "").splitlines():
            raise ValueError(f"Created release {release.get('id')} lacks the expected draft identity")
    release_id = release.get("id")
    if type(release_id) is not int or release_id <= 0:
        raise ValueError("Invalid release ID")
    actual_tag = release.get("tag_name") or ""
    if actual_tag != tag and not (release["draft"] and (not actual_tag or actual_tag.startswith("untagged-"))):
        raise ValueError(f"Release {release_id} has an unexpected tag: {actual_tag}")
    existing = {asset["name"]: asset for asset in release["assets"]}
    expected_names = {path.name for path in assets}
    if len(existing) != len(release["assets"]) or existing.keys() - expected_names:
        raise ValueError("Release has unexpected or duplicate assets")
    if existing and "publication.json" not in existing:
        raise ValueError("Existing assets have no saved candidate and report identity")
    if not release["draft"] and existing.keys() != expected_names:
        raise ValueError("Published release is missing a checked asset")

    # Check all existing files before making any changes to the draft.
    with tempfile.TemporaryDirectory(prefix="datalab-release-assets-") as temporary:
        for path in assets:
            if path.name in existing:
                asset_id = existing[path.name]["id"]
                downloaded = Path(temporary) / path.name
                with downloaded.open("wb") as output:
                    SECURITY.run(["gh", "api", f"repos/{repository}/releases/assets/{asset_id}",
                                  "-H", "Accept: application/octet-stream"], stdout=output)
                if SECURITY.checksum(downloaded) != SECURITY.checksum(path):
                    raise ValueError("Existing release asset differs: " + path.name)

    missing = [path for path in assets if path.name not in existing]
    if missing:
        upload_url = f"https://uploads.github.com/repos/{repository}/releases/{release_id}/assets"
        if (release.get("upload_url") or "").casefold() != (upload_url + "{?name,label}").casefold():
            raise ValueError(f"Release {release_id} has an unexpected asset upload URL")
        for path in missing:
            asset_name = quote(path.name, safe="")
            api(f"{upload_url}?name={asset_name}", "--method", "POST",
                "-H", "Content-Type: application/octet-stream",
                "-H", f"Content-Length: {path.stat().st_size}", "--input", path)
    return release


def publish(repository, candidate, reports, tag, commit, candidate_id, reports_id, run_id):
    manifest = SECURITY.verify(candidate, reports, version=tag, commit=commit)
    reference = manifest["image"] + ":" + tag
    # Refuse to replace an existing tag with other bytes after a partial run.
    existing = subprocess.run([str(SECURITY.tool("crane")), "digest", reference], capture_output=True, text=True)
    if existing.returncode == 0 and existing.stdout.strip() != manifest["image_digest"]:
        raise ValueError("The published tag already identifies another package")
    if existing.returncode and not any(word in existing.stderr for word in ("MANIFEST_UNKNOWN", "NAME_UNKNOWN")):
        raise ValueError("Cannot establish whether the publication tag exists")
    check_remote_tag(repository, tag, commit)
    report_archive(reports, candidate / "scan-records.tar.gz")
    inventories = sorted(reports.glob("*.cdx.json"))
    SECURITY.write_json(candidate / "publication.json", {
        "repository": repository, "commit": commit, "image_digest": manifest["image_digest"],
        "candidate_artifact_id": candidate_id, "reports_artifact_id": reports_id,
        "candidate_manifest_sha256": SECURITY.checksum(candidate / "security-manifest.json"),
        "scan_summary_sha256": SECURITY.checksum(reports / "scan-summary.json"),
        "workflow_run_id": run_id,
    })
    # Bind the draft to the saved pair before uploading any other asset.
    assets = [candidate / name for name in ("publication.json", *manifest["files"],
                                           "security-manifest.json", "scan-records.tar.gz")]
    assets.extend(inventories)
    checksums = candidate / "release-checksums.txt"
    checksums.write_text("".join(f"{SECURITY.checksum(path)}  {path.name}\n" for path in assets))
    assets.append(checksums)
    release = upload_assets(repository, tag, commit, assets)
    if existing.returncode:
        SECURITY.run([SECURITY.tool("crane"), "push", candidate / "datalab.xpkg", reference])
    actual = SECURITY.run([SECURITY.tool("crane"), "digest", reference], capture_output=True, text=True).stdout.strip()
    if actual != manifest["image_digest"]:
        raise ValueError("Registry did not preserve the checked package manifest")
    if release["draft"]:
        latest = advances_latest(tag, list_releases(repository))
        check_remote_tag(repository, tag, commit)
        release_id = release["id"]
        published = api(f"repos/{repository}/releases/{release_id}", "--method", "PATCH",
                        "-f", "tag_name=" + tag, "-f", "target_commitish=" + commit, "-F", "draft=false",
                        "-F", "prerelease=" + str("-" in tag).lower(), "-f", "make_latest=" + str(latest).lower())
        if published["id"] != release_id or published["tag_name"] != tag or published["draft"]:
            raise ValueError(f"GitHub did not finalize release {release_id} for {tag}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("download", "publish", "latest"):
        child = sub.add_parser(name)
        child.add_argument("--repository", required=True)
        child.add_argument("--tag", required=True)
        if name != "latest":
            child.add_argument("--candidate", type=Path, default=Path("build/candidate"))
        if name == "publish":
            child.add_argument("--commit", required=True)
            child.add_argument("--reports", type=Path, default=Path("build/security"))
            child.add_argument("--candidate-id", type=int, required=True)
            child.add_argument("--reports-id", type=int, required=True)
            child.add_argument("--run-id", type=int, required=True)
    args = parser.parse_args()
    if args.command == "download":
        try:
            download(args.repository, args.tag, args.candidate.resolve())
        except (ValueError, OSError, subprocess.CalledProcessError) as error:
            SECURITY.write_json(Path("build/security/scan-summary.json"), {
                "passed": False, "release_tag": args.tag, "errors": [str(error)],
            })
            raise
    elif args.command == "publish":
        publish(args.repository, args.candidate.resolve(), args.reports.resolve(), args.tag, args.commit,
                args.candidate_id, args.reports_id, args.run_id)
    else:
        if not SECURITY.VERSION.fullmatch(args.tag):
            parser.error("Invalid release tag")
        releases = list_releases(args.repository)
        if not any(item["tag_name"] == args.tag and not item["draft"] for item in releases):
            parser.error("The release must be published before updating documentation")
        print(str(advances_latest(args.tag, releases)).lower())


if __name__ == "__main__":
    main()
