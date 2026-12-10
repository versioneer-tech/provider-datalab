# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Authorize export reads and set request-scoped GDAL options."""

import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit

from fastapi import HTTPException
import rasterio
from rasterio.env import setenv

from s3_request import s3_request


PROFILES = json.loads(Path(os.environ["RASTER_PROFILES_FILE"]).read_text())


class ExportEnv(rasterio.Env):
    def __init__(self, **options):
        self.keys = {key: options.pop(key) for key in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY") if key in options}
        super().__init__(**options)

    def __enter__(self):
        result = super().__enter__()
        setenv(**self.keys)
        return result


def authorize(profile, key, token):
    if not token:
        raise HTTPException(401, "An access token is required")
    signing_id = profile["accessKeyId"]
    try:
        with s3_request(profile["endpoint"], profile["bucket"], key,
                        access_key=signing_id, secret_key=signing_id, token=token):
            pass
    except HTTPError as error:
        raise HTTPException(error.code if error.code in {401, 403, 404} else 502,
                            "The export denied the asset request") from None
    except URLError:
        raise HTTPException(502, "The export is unavailable") from None


def options(profile, token):
    endpoint = urlsplit(profile["endpoint"])
    result = {"AWS_S3_ENDPOINT": endpoint.netloc, "AWS_HTTPS": "YES", "AWS_VIRTUAL_HOSTING": "FALSE",
            "AWS_REGION": "us-east-1", "AWS_ACCESS_KEY_ID": profile["accessKeyId"],
            "AWS_SECRET_ACCESS_KEY": profile["accessKeyId"], "AWS_SESSION_TOKEN": token,
            "AWS_NO_SIGN_REQUEST": "NO", "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR", "VSI_CACHE": "FALSE",
            "CPL_VSIL_CURL_NON_CACHED": f"/vsis3/{profile['bucket']}/"}
    if certificate := os.environ.get("RASTER_CA_FILE"):
        result["GDAL_CURL_CA_BUNDLE"] = certificate
    return result
