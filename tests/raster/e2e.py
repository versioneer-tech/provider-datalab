# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check catalogue and export access with real identities and raster reads."""

import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import math
from pathlib import Path
import secrets
import sys
import time
from urllib.error import HTTPError

import numpy as np
from rasterio.io import MemoryFile
from rasterio.transform import from_bounds
import requests

from s3_request import s3_request


SETTINGS = json.loads(Path("/example/demo-settings.json").read_text())
ISSUER = "http://keycloak.keycloak:8080/realms/" + SETTINGS["realm"]
ADMIN = "http://keycloak.keycloak:8080/admin/realms/" + SETTINGS["realm"]
WEB_ORIGIN = SETTINGS["origin"]
JOE, JIM = "test-raster-joe", "test-raster-jim"
COLLECTION = "test-dss-raster.imagery"
STATE = Path("/tmp/raster-identities.json")
PROFILES = Path("/config/profiles.json")
VIENNA = Path("/fixture/vienna.json")
VIENNA_COLLECTION = "test-dss-raster.vienna"


def api(url, *, token=None, data=None, form=None, method=None, expected=(200, 201, 204)):
    response = requests.request(method or ("POST" if data is not None or form else "GET"), url,
                                json=data, data=form, headers={"Authorization": "Bearer " + token} if token else {},
                                timeout=30, allow_redirects=False)
    assert response.status_code in expected, f"HTTP {response.status_code} from {url.split('?')[0]}"
    return response.json() if response.content else None


def admin_token():
    return api("http://keycloak.keycloak:8080/realms/master/protocol/openid-connect/token", form={
        "grant_type": "password", "client_id": "admin-cli", "username": "integration-admin",
        "password": "integration-admin"})["access_token"]


def token(user, client="test-raster-login"):
    return api(ISSUER + "/protocol/openid-connect/token", form={
        "grant_type": "password", "client_id": client, "username": user,
        "password": json.loads(STATE.read_text())[user]["password"], "scope": "openid"})["access_token"]


def claims(value):
    payload = value.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


def identity():
    admin = admin_token()
    existing_realm = requests.get(ADMIN, headers={"Authorization": "Bearer " + admin}, timeout=30)
    if existing_realm.status_code == 404:
        api("http://keycloak.keycloak:8080/admin/realms", token=admin,
            data={"realm": SETTINGS["realm"], "enabled": True, "accessTokenLifespan": 3600,
                  "attributes": {"frontendUrl": WEB_ORIGIN + "/auth"}})
    else:
        assert existing_realm.status_code == 200
        realm = existing_realm.json()
        realm.setdefault("attributes", {})["frontendUrl"] = WEB_ORIGIN + "/auth"
        api(ADMIN, token=admin, method="PUT", data=realm)
    state = {}
    for user in ("joe", "jane", "jim", "john"):
        existing = api(ADMIN + "/users?username=" + user + "&exact=true", token=admin)
        if existing:
            assert (existing[0].get("lastName") == "Raster example" and
                    existing[0].get("email") == user + "@raster.example.invalid"), "An unrelated user exists"
            identifier = existing[0]["id"]
        else:
            api(ADMIN + "/users", token=admin, data={"username": user, "enabled": True,
                "firstName": user.title(), "lastName": "Raster example", "email": user + "@raster.example.invalid",
                "emailVerified": True, "requiredActions": [], "attributes": {"test-profile": ["raster"]}})
            identifier = api(ADMIN + "/users?username=" + user + "&exact=true", token=admin)[0]["id"]
        password = secrets.token_urlsafe(24)
        api(ADMIN + "/users/" + identifier + "/reset-password", token=admin, method="PUT",
            data={"type": "password", "value": password, "temporary": False})
        state[user] = {"id": identifier, "password": password}
    STATE.write_text(json.dumps(state))
    STATE.chmod(0o600)
    client = {"clientId": "test-raster-login", "publicClient": True, "directAccessGrantsEnabled": True,
              "standardFlowEnabled": True, "fullScopeAllowed": True,
              "redirectUris": [WEB_ORIGIN, WEB_ORIGIN + "/"], "webOrigins": [WEB_ORIGIN],
              "attributes": {"pkce.code.challenge.method": "S256"}, "optionalClientScopes": ["offline_access"],
              "defaultClientScopes": ["basic", "roles", "profile", "email"],
              "protocolMappers": [
                  {"name": "raster-audience", "protocol": "openid-connect", "protocolMapper": "oidc-audience-mapper",
                   "config": {"included.custom.audience": "test-raster", "access.token.claim": "true"}},
                  {"name": "titiler-openeo-audience", "protocol": "openid-connect", "protocolMapper": "oidc-audience-mapper",
                   "config": {"included.custom.audience": "test-raster-login", "access.token.claim": "true"}},
                  {"name": "groups", "protocol": "openid-connect", "protocolMapper": "oidc-group-membership-mapper",
                   "config": {"claim.name": "groups", "full.path": "true", "access.token.claim": "true"}}]}
    existing = api(ADMIN + "/clients?clientId=test-raster-login", token=admin)
    if existing:
        api(ADMIN + "/clients/" + existing[0]["id"], token=admin, method="PUT", data=client)
    else:
        api(ADMIN + "/clients", token=admin, data=client)
    groups = api(ADMIN + "/groups?search=dss&exact=true", token=admin)
    if not groups:
        api(ADMIN + "/groups", token=admin, data={"name": "dss"})
        groups = api(ADMIN + "/groups?search=dss&exact=true", token=admin)
    parent = groups[0]["id"]
    children = api(ADMIN + "/groups/" + parent + "/children", token=admin)
    group = next((value for value in children if value["name"] == "test-dss-raster-ro"), None)
    if group is None:
        api(ADMIN + "/groups/" + parent + "/children", token=admin, data={"name": "test-dss-raster-ro"})
        group = next(value for value in api(ADMIN + "/groups/" + parent + "/children", token=admin)
                     if value["name"] == "test-dss-raster-ro")
    for user in state.values():
        api(ADMIN + "/users/" + user["id"] + "/groups/" + group["id"], token=admin, method="PUT")
    print("PASS four test users have separate catalogue read permission", flush=True)


def seed():
    storage = "http://default-hl.minio:9000"
    for bucket in ("test-raster-joe-private", "test-raster-joe-shared", "test-raster-jim-private", "test-raster-public"):
        try:
            with s3_request(storage, bucket, access_key="minioadmin", secret_key="minioadmin"):
                raise AssertionError("A fixture bucket already exists; preserve it")
        except HTTPError as error:
            assert error.code == 404
        with s3_request(storage, bucket, method="PUT", access_key="minioadmin", secret_key="minioadmin"):
            pass
    for bucket, key, pixel in (("test-raster-joe-private", "scene.tif", 32),
                               ("test-raster-joe-shared", "imagery/scene.tif", 96),
                               ("test-raster-joe-shared", "outside/scene.tif", 64),
                               ("test-raster-jim-private", "scene.tif", 160),
                               ("test-raster-public", "scene.tif", 224)):
        extent = 20037508.342789244
        with MemoryFile() as memory:
            with memory.open(driver="COG", width=512, height=512, count=1, dtype="uint8", crs="EPSG:3857",
                             transform=from_bounds(-extent, -extent, extent, extent, 512, 512)) as dataset:
                dataset.write(np.full((1, 512, 512), pixel, dtype="uint8"))
            with s3_request(storage, bucket, key, method="PUT", data=memory.read(),
                            access_key="minioadmin", secret_key="minioadmin"):
                pass
    print("PASS small COG fixtures are stored once in their source buckets", flush=True)


def grants():
    admin = admin_token()
    deadline = time.monotonic() + 600
    while True:
        admin = admin_token()
        clients = api(ADMIN + "/clients?clientId=" + JOE, token=admin)
        if clients:
            client = clients[0]
            response = requests.get(ADMIN + "/clients/" + client["id"] + "/roles/s3_shared-rasters",
                                    headers={"Authorization": "Bearer " + admin}, timeout=30)
            if response.status_code == 200:
                role = response.json()
                break
            assert response.status_code == 404
        assert time.monotonic() < deadline, "Joe's export role was not reconciled in the example realm"
        time.sleep(3)
    john = json.loads(STATE.read_text())["john"]["id"]
    api(ADMIN + "/users/" + john + "/role-mappings/clients/" + client["id"], token=admin, data=[role])
    print("PASS John receives only Joe's shared-rasters export role", flush=True)
    expected = (("joe", JOE, {"s3_private", "s3_shared-rasters"}),
                ("jane", JOE, {"s3_private", "s3_shared-rasters"}),
                ("jim", JIM, {"s3_private", "s3_partner-rasters"}))
    deadline = time.monotonic() + 600
    for user, workspace, roles in expected:
        while not roles.issubset(claims(token(user)).get("resource_access", {}).get(workspace, {}).get("roles", [])):
            assert time.monotonic() < deadline, "Workspace export roles are not ready for " + user
            time.sleep(3)
    print("PASS workspace users receive their composed export roles in fresh tokens", flush=True)


def catalogue():
    profiles = json.loads(PROFILES.read_text())
    root = "http://catalogue.test-raster:8080"
    for collection in ("joe.private", "john.private", COLLECTION, "public"):
        api(root + "/collections", data={"type": "Collection", "stac_version": "1.1.0", "id": collection,
            "description": "Raster access example", "license": "proprietary", "links": [],
            "extent": {"spatial": {"bbox": [[-180, -85, 180, 85]]},
                       "temporal": {"interval": [["2026-01-01T00:00:00Z", None]]}}}, expected=(200, 201, 409))
    for collection, name, profile in (("joe.private", "owned", "joe-private"),
                                       (COLLECTION, "membership", "joe-private"),
                                       (COLLECTION, "workspace-share", "jim-partner"),
                                       (COLLECTION, "role-share", "joe-shared"),
                                       (COLLECTION, "jim-private", "jim-private"),
                                       ("john.private", "known-href", "joe-private"),
                                       ("public", "anonymous", None)):
        asset = {"href": "http://default-hl.minio:9000/test-raster-public/scene.tif",
                 "type": "image/tiff; application=geotiff; profile=cloud-optimized", "roles": ["data"]}
        properties = {"datetime": "2026-01-01T00:00:00Z"}
        extensions = []
        if profile:
            descriptor = profiles[profile]
            asset.update({"href": f"s3://{descriptor['bucket']}/scene.tif", "storage:refs": [profile]})
            properties["storage:schemes"] = {profile: {"type": "custom-s3", "platform": descriptor["endpoint"]}}
            extensions.append("https://stac-extensions.github.io/storage/v2.0.0/schema.json")
        item = {"type": "Feature", "stac_version": "1.1.0", "stac_extensions": extensions,
                "id": name, "collection": collection, "properties": properties,
                "geometry": {"type": "Polygon", "coordinates": [[[-180, -85], [180, -85], [180, 85], [-180, 85], [-180, -85]]]},
                "bbox": [-180, -85, 180, 85], "links": [], "assets": {"data": asset}}
        api(root + "/collections/" + collection + "/items", data=item, expected=(200, 201, 409))
    print("PASS STAC assets describe virtual buckets and explicit export endpoints", flush=True)
    fixture = json.loads(VIENNA.read_text())
    if fixture:
        api(root + "/collections", data={"type": "Collection", "stac_version": "1.1.0", "id": VIENNA_COLLECTION,
            "description": "Vienna Sentinel-2 scenes from the common package-r fixture",
            "license": fixture["license"], "links": [{"rel": "license", "href": fixture["licenseLink"]}],
            "extent": {"spatial": {"bbox": [fixture["bbox"]]},
                       "temporal": {"interval": [["2026-02-18T00:00:00Z", "2026-08-15T00:00:00Z"]]}}}, expected=(200, 201, 409))
        for scene in fixture["items"]:
            west, south, east, north = scene["bbox"]
            assets = {}
            for name, asset in scene["assets"].items():
                assets[name] = {**asset, "href": "s3://shared-rasters/vienna-s2l2a-26/" + asset["href"],
                                "storage:refs": ["joe-shared"]}
            item = {"type": "Feature", "stac_version": "1.1.0", "id": scene["id"], "collection": VIENNA_COLLECTION,
                    "stac_extensions": ["https://stac-extensions.github.io/storage/v2.0.0/schema.json",
                                        "https://stac-extensions.github.io/projection/v2.0.0/schema.json",
                                        "https://stac-extensions.github.io/eo/v1.1.0/schema.json",
                                        "https://stac-extensions.github.io/raster/v1.1.0/schema.json"],
                    "geometry": {"type": "Polygon", "coordinates": [[[west, south], [east, south], [east, north], [west, north], [west, south]]]},
                    "bbox": scene["bbox"], "links": [], "properties": {"datetime": scene["datetime"],
                    "eo:cloud_cover": scene["cloudCover"], "storage:schemes": {"joe-shared": {
                        "type": "custom-s3", "platform": profiles["joe-shared"]["endpoint"]}}}, "assets": assets}
            api(root + "/collections/" + VIENNA_COLLECTION + "/items", data=item, expected=(200, 201, 409))
        print("PASS three Vienna STAC items refer to the real RGB, spectral, and metadata assets in Joe's export", flush=True)


def verify():
    tokens = {user: token(user) for user in ("joe", "jane", "jim", "john")}
    john_roles = claims(tokens["john"]).get("resource_access", {})
    assert john_roles[JOE]["roles"] == ["s3_shared-rasters"]
    assert JIM not in john_roles
    assert not any("stac_editor" in entry.get("roles", []) for entry in john_roles.values())
    assert JOE not in claims(tokens["jim"]).get("resource_access", {})
    assert "ws_admin" not in claims(tokens["jane"])["resource_access"][JOE]["roles"]
    profiles = json.loads(PROFILES.read_text())
    profile = profiles["joe-shared"]
    with s3_request(profile["endpoint"], profile["bucket"], "scene.tif", method="GET",
                    access_key=profile["accessKeyId"], secret_key=profile["accessKeyId"], token=tokens["john"]) as response:
        with MemoryFile(response.read()) as memory, memory.open() as dataset:
            assert np.all(dataset.read(1) == 96)
    print("PASS use case 2: John's Keycloak token reads the selected export without static storage keys", flush=True)

    def tile(user, collection, name, pixel=None, status=200):
        url = f"http://raster.test-raster:8080/collections/{collection}/items/{name}/tiles/WebMercatorQuad/0/0/0.png"
        response = requests.get(url, params={"assets": "data", "rescale": "0,255"}, timeout=60,
                                headers={"Authorization": "Bearer " + tokens[user]} if user else {})
        assert response.status_code == status, f"{user or 'anonymous'} {collection}/{name}: HTTP {response.status_code}, expected {status}"
        if pixel is not None:
            assert "no-store" in response.headers.get("Cache-Control", "")
            with MemoryFile(response.content) as memory, memory.open() as dataset:
                assert np.all(dataset.read(1) == pixel), f"{user}: wrong raster content"
            if user == "john" and name == "role-share":
                Path("/tmp/control-tile.png").write_bytes(response.content)

    for user, collection, item, pixel, label in (
            ("joe", "joe.private", "owned", 32, "workspace owner"),
            ("jane", COLLECTION, "membership", 32, "workspace member"),
            ("jim", COLLECTION, "workspace-share", 96, "bucket granted to another workspace"),
            ("john", COLLECTION, "role-share", 96, "direct export role")):
        tile(user, collection, item, pixel)
        print("PASS raster access as " + label + " (" + user + ")", flush=True)
    tile(None, "public", "anonymous", 224)
    tile(None, COLLECTION, "role-share", status=404)
    tile("jane", "joe.private", "owned", status=404)
    tile("john", "john.private", "known-href", status=403)
    tile("jim", COLLECTION, "role-share", status=403)
    tile("john", COLLECTION, "membership", status=403)
    print("PASS catalogue permission and export permission are checked separately", flush=True)
    cases = [("joe", "joe.private", "owned", 32, 200), ("john", "john.private", "known-href", None, 403),
             ("jim", COLLECTION, "jim-private", 160, 200), ("jane", COLLECTION, "membership", 32, 200)] * 4
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda value: tile(*value), cases))
    print("PASS concurrent callers and equal virtual bucket names do not share access or raster content", flush=True)
    for profile_name, user, method, key in (("joe-private", "john", "HEAD", "scene.tif"),
                                            ("joe-shared", "john", "PUT", "new.tif"),
                                            ("jim-partner", "jim", "HEAD", "../outside/scene.tif")):
        profile = profiles[profile_name]
        try:
            with s3_request(profile["endpoint"], profile["bucket"], key, method=method,
                            access_key=profile["accessKeyId"], secret_key=profile["accessKeyId"], token=tokens[user]):
                raise AssertionError("An unauthorized S3 request succeeded")
        except HTTPError as error:
            assert error.code in {403, 404}, f"Unexpected S3 failure: {error.code}"
    admin = admin_token()
    client = api(ADMIN + "/clients?clientId=" + JOE, token=admin)[0]
    login_name = "test-raster-workspace-only"
    login_config = {"clientId": login_name, "publicClient": True, "directAccessGrantsEnabled": True,
                    "standardFlowEnabled": False, "fullScopeAllowed": False,
                    "defaultClientScopes": ["basic", "roles", "profile"], "protocolMappers": [
                        {"name": "workspace-audience", "protocol": "openid-connect", "protocolMapper": "oidc-audience-mapper",
                         "config": {"included.custom.audience": JOE, "access.token.claim": "true"}}]}
    login_clients = api(ADMIN + "/clients?clientId=" + login_name, token=admin)
    if login_clients:
        api(ADMIN + "/clients/" + login_clients[0]["id"], token=admin, method="PUT", data=login_config)
    else:
        api(ADMIN + "/clients", token=admin, data=login_config)
    login_client = api(ADMIN + "/clients?clientId=" + login_name, token=admin)[0]
    workspace_roles = [api(ADMIN + "/clients/" + client["id"] + "/roles/" + name, token=admin)
                       for name in ("ws_access", "ws_admin", "ws_api")]
    api(ADMIN + "/clients/" + login_client["id"] + "/scope-mappings/clients/" + client["id"], token=admin, data=workspace_roles)
    workspace_token = token("joe", client=login_name)
    selected = set(claims(workspace_token).get("resource_access", {}).get(JOE, {}).get("roles", []))
    assert selected and selected <= {"ws_access", "ws_admin", "ws_api"}
    target = profiles["joe-shared"]
    try:
        with s3_request(target["endpoint"], target["bucket"], "scene.tif", access_key=target["accessKeyId"],
                        secret_key=target["accessKeyId"], token=workspace_token):
            raise AssertionError("Workspace roles substituted for the export role")
    except HTTPError as error:
        assert error.code == 403
    print("PASS ws_access, ws_admin, and ws_api do not substitute for the export role", flush=True)
    role = api(ADMIN + "/clients/" + client["id"] + "/roles/s3_shared-rasters", token=admin)
    john = json.loads(STATE.read_text())["john"]["id"]
    mapping = ADMIN + "/users/" + john + "/role-mappings/clients/" + client["id"]
    try:
        api(mapping, token=admin, method="DELETE", data=[role])
        tokens["john"] = token("john")
        tile("john", COLLECTION, "role-share", status=403)
    finally:
        api(mapping, token=admin, data=[role])
    print("PASS fresh tokens lose revoked export access; export writes and prefix escape are denied", flush=True)


def titiler_openeo():
    profiles = json.loads(PROFILES.read_text())
    tokens = {user: token(user) for user in ("joe", "jim", "john")}

    def result(user, profile, pixel=None, status=200):
        descriptor = profiles[profile]
        graph = json.loads(Path("/example/john-process.json").read_text())
        graph["process"]["process_graph"]["read"]["arguments"]["url"] = descriptor["endpoint"] + "/" + descriptor["bucket"] + "/scene.tif"
        response = requests.post("http://titiler-openeo.test-raster:8080/result", json=graph, timeout=90,
                                 headers={"Authorization": "Bearer oidc/oidc/" + tokens[user]} if user else {})
        assert response.status_code == status, f"TiTiler-openEO {user or 'anonymous'} {profile}: HTTP {response.status_code}, expected {status}"
        if pixel is not None:
            assert "no-store" in response.headers.get("Cache-Control", "")
            with MemoryFile(response.content) as memory, memory.open() as dataset:
                assert np.all(dataset.read(1) == pixel), "TiTiler-openEO returned another raster"
            if user == "john" and profile == "joe-shared":
                Path("/tmp/control-titiler-openeo.tif").write_bytes(response.content)

    result("john", "joe-shared", 96)
    result("jim", "jim-partner", 96)
    result("joe", "joe-private", 32)
    result("john", "joe-private", status=403)
    result("jim", "joe-shared", status=403)
    result(None, "joe-shared", status=401)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda value: result(*value), [("john", "joe-shared", 96), ("jim", "joe-shared", None, 403)] * 3))
    print("PASS TiTiler-openEO load_url uses each caller's export permission; unauthorized and anonymous reads fail", flush=True)


def vienna():
    fixture = json.loads(VIENNA.read_text())
    assert fixture, "Load the common Vienna fixture first"
    profiles = json.loads(PROFILES.read_text())
    profile = profiles["joe-shared"]
    john = token("john")
    headers = {"Authorization": "Bearer oidc/oidc/" + john}
    for scene in fixture["items"]:
        relative = scene["assets"]["rgb"]["href"]
        key = "vienna-s2l2a-26/" + relative
        with s3_request(profile["endpoint"], profile["bucket"], key, method="GET", access_key=profile["accessKeyId"],
                        secret_key=profile["accessKeyId"], token=john) as response:
            source = response.read()
        assert hashlib.sha256(source).hexdigest() == fixture["files"][relative]["sha256"]
        graph = json.loads(Path("/example/john-process.json").read_text())
        graph["process"]["process_graph"]["read"]["arguments"]["url"] = profile["endpoint"] + "/shared-rasters/" + key
        result = requests.post("http://titiler-openeo:8080/result", json=graph, headers=headers, timeout=180)
        assert result.status_code == 200, f"TiTiler-openEO Vienna {scene['id']}: HTTP {result.status_code}"
        with MemoryFile(source) as source_file, source_file.open() as expected:
            with MemoryFile(result.content) as output_file, output_file.open() as actual:
                assert actual.count == expected.count == 3
                assert actual.shape == expected.shape == tuple(scene["assets"]["rgb"]["proj:shape"])
                assert actual.crs == expected.crs and actual.transform == expected.transform
                assert actual.nodata == expected.nodata == 0
                assert np.array_equal(actual.read(), expected.read()), "TiTiler-openEO changed the Vienna RGB pixels"
        if scene["id"] == fixture["representative"]:
            Path("/tmp/john-titiler-openeo.tif").write_bytes(result.content)
    lon, lat = fixture["tileCenter"]
    zoom = 13
    x = int((lon + 180) / 360 * 2**zoom)
    y = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * 2**zoom)
    response = requests.get(f"http://raster:8080/collections/{VIENNA_COLLECTION}/items/{fixture['representative']}/tiles/WebMercatorQuad/{zoom}/{x}/{y}.png",
                            params={"assets": "rgb", "rescale": "0,255"}, headers={"Authorization": "Bearer " + john}, timeout=90)
    assert response.status_code == 200, f"TiTiler Vienna tile: HTTP {response.status_code}"
    with MemoryFile(response.content) as memory, memory.open() as tile:
        assert tile.width == tile.height == 256 and tile.count >= 3
        assert np.unique(tile.read(1)).size > 20, "The Vienna tile has no image detail"
    Path("/tmp/john-tile.png").write_bytes(response.content)
    denied = json.loads(Path("/example/john-process.json").read_text())
    denied["process"]["process_graph"]["read"]["arguments"]["url"] = profile["endpoint"] + "/private/" + key
    response = requests.post("http://titiler-openeo:8080/result", json=denied, headers=headers, timeout=90)
    assert response.status_code == 403
    print("PASS Vienna: John reads the three original RGB COGs, receives identical TiTiler-openEO pixels and a real city tile; private access fails", flush=True)


if __name__ == "__main__":
    {"identity": identity, "seed": seed, "grants": grants, "catalogue": catalogue,
     "verify": verify, "titiler-openeo": titiler_openeo, "vienna": vienna}[sys.argv[1]]()
