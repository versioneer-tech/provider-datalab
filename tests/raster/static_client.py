# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Read S3 with the credentials delivered to one example user."""

from pathlib import Path
import hashlib
import json
import sys
from urllib.error import HTTPError

import numpy as np
from rasterio.io import MemoryFile

from s3_request import s3_request


def main(user):
    root = Path("/static/current")
    credentials = {name: (root / name).read_text() for name in
                   ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_ENDPOINT_URL")}
    assert not Path("/var/run/secrets/kubernetes.io/serviceaccount/token").exists()

    def request(bucket, key, method="GET", data=None):
        return s3_request(credentials["AWS_ENDPOINT_URL"], bucket, key, method=method, data=data,
                          access_key=credentials["AWS_ACCESS_KEY_ID"], secret_key=credentials["AWS_SECRET_ACCESS_KEY"])

    bucket = "test-raster-joe-shared" if user == "jim" else "test-raster-joe-private"
    key = "imagery/scene.tif" if user == "jim" else "scene.tif"
    with request(bucket, key) as response:
        with MemoryFile(response.read()) as memory, memory.open() as dataset:
            assert np.all(dataset.read(1) == (96 if user == "jim" else 32))
    fixture = json.loads(Path("/fixture/vienna.json").read_text())
    if fixture:
        scene = next(item for item in fixture["items"] if item["id"] == fixture["representative"])
        relative = scene["assets"]["rgb"]["href"]
        with request("test-raster-joe-shared", "imagery/vienna-s2l2a-26/" + relative) as response:
            payload = response.read()
        assert hashlib.sha256(payload).hexdigest() == fixture["files"][relative]["sha256"]
        print("PASS " + user.title() + " reads the common Vienna RGB COG with the assigned static credentials")
    if user == "jim":
        assert credentials["AWS_ACCESS_KEY_ID"] == "test-raster-jim"
        assert not Path("/static/joe").exists()
        for bucket, key, method in (("test-raster-joe-private", "scene.tif", "GET"),
                                    ("test-raster-joe-shared", "imagery/changed.tif", "PUT"),
                                    ("test-raster-joe-shared", "imagery/scene.tif", "DELETE")):
            try:
                with request(bucket, key, method, b"denied" if method == "PUT" else None):
                    raise AssertionError("Jim exceeded the read-only bucket grant")
            except HTTPError as error:
                assert error.code == 403
        print("PASS Jim uses his own keys: shared-bucket read succeeds; private-bucket read, write, and delete fail")
    else:
        assert credentials["AWS_ACCESS_KEY_ID"] == "test-raster-joe"
        with request(bucket, "test-" + user + ".txt", "PUT", b"workspace write"):
            pass
        with request(bucket, "test-" + user + ".txt", "DELETE"):
            pass
        print("PASS " + user.title() + " uses the workspace's static keys for direct S3 reads and writes")


if __name__ == "__main__":
    main(sys.argv[1])
