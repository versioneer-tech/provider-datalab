# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Read Datalab exports through TiTiler with the caller's access token."""

from typing import Annotated
from urllib.parse import urlsplit

import attr
import pystac
import requests
from fastapi import HTTPException, Path as ApiPath
from starlette.requests import Request
from titiler.stacapi import main
from titiler.stacapi.dependencies import ItemIdParams
from titiler.stacapi.reader import STACAPIReader

from export_access import PROFILES, ExportEnv, authorize, options


TOKEN_ATTRIBUTE = "_raster_access_token"


def item_with_auth(request: Request,
                   collection_id: Annotated[str, ApiPath()],
                   item_id: Annotated[str, ApiPath()]) -> pystac.Item:
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    token = value.strip() if scheme.lower() == "bearer" else ""
    headers = {"Authorization": "Bearer " + token} if token else {}
    # Check catalogue access on every request, including requests with a reused token.
    try:
        response = requests.post(request.app.state.stac_url.rstrip("/") + "/search",
                                 json={"collections": [collection_id], "ids": [item_id]},
                                 headers=headers, timeout=20, allow_redirects=False)
    except requests.RequestException:
        raise HTTPException(502, "The catalogue is unavailable") from None
    if response.status_code in {401, 403}:
        raise HTTPException(response.status_code, "The catalogue denied access")
    if response.status_code != 200:
        raise HTTPException(502, "The catalogue request failed")
    items = response.json().get("features", [])
    if not items:
        raise HTTPException(404, "The catalogue item is unavailable")
    item = pystac.Item.from_dict(items[0])
    if item.id != item_id or item.collection_id != collection_id:
        raise HTTPException(502, "The catalogue returned another item")
    setattr(item, TOKEN_ATTRIBUTE, token)
    return item


@attr.s
class ExportReader(STACAPIReader):
    ctx = attr.ib(default=ExportEnv)

    def _get_asset_info(self, asset):
        info = super()._get_asset_info(asset)
        address = urlsplit(str(info["url"]))
        if address.scheme != "s3":
            if address.scheme not in {"http", "https"}:
                raise HTTPException(400, "The asset URL scheme is unsupported")
            return info
        refs = self.input.assets[asset].extra_fields.get("storage:refs", [])
        if len(refs) != 1 or refs[0] not in PROFILES:
            raise HTTPException(400, "The asset needs one configured export")
        profile = PROFILES[refs[0]]
        if address.netloc != profile["bucket"]:
            raise HTTPException(400, "The asset bucket differs from its export")
        token = getattr(self.input, TOKEN_ATTRIBUTE, "")
        # Authorize before GDAL can use bytes held by another open file handle.
        authorize(profile, address.path.lstrip("/"), token)
        info["env"] = {**info.get("env", {}), **options(profile, token)}
        return info


app = main.app
app.dependency_overrides[ItemIdParams] = item_with_auth
main.stac.reader = ExportReader
