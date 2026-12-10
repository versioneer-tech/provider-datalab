# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Add caller-token export reads to synchronous TiTiler-openEO requests."""

from contextvars import ContextVar
from functools import partial
import os

from fastapi import HTTPException
from openeo_pg_parser_networkx.process_registry import Process
from starlette.responses import JSONResponse
from starlette.middleware.cors import CORSMiddleware
from titiler.openeo import main
from titiler.openeo.processes import PROCESS_SPECIFICATIONS
from titiler.openeo.processes.implementations.io import load_url as upstream_load_url

from export_access import PROFILES, ExportEnv, authorize, options as export_options


CALLER = ContextVar("export_caller", default="")


def read_task(task, profile, key, token):
    authorize(profile, key, token)
    with ExportEnv(**export_options(profile, token)):
        return task()


def load_url(url: str, format=None, options=None):
    # Resolve an explicit endpoint and virtual bucket. Never send tokens to an arbitrary URL.
    matches = [(profile, url.removeprefix(prefix)) for profile in PROFILES.values()
               if url.startswith(prefix := profile["endpoint"].rstrip("/") + "/" + profile["bucket"] + "/")]
    if len(matches) != 1:
        raise HTTPException(400, "Use one configured export URL")
    profile, key = matches[0]
    if format not in {None, "GTiff", "COG", "GeoTIFF"}:
        raise HTTPException(400, "This example reads raster exports")
    token = CALLER.get()
    authorize(profile, key, token)
    with ExportEnv(**export_options(profile, token)):
        stack = upstream_load_url(f"s3://{profile['bucket']}/{key}", format=format, options=options)
    # TiTiler-openEO 0.22.0 defers pixel reads in these tasks. Bind the caller to each task.
    stack._tasks = [(partial(read_task, task, profile, key, token), item) for task, item in stack._tasks]
    return stack


main.process_registry["load_url"] = Process(spec=PROCESS_SPECIFICATIONS["load_url"], implementation=load_url)
application = main.create_app()


class CallerContext:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        # Do not persist a process graph that can retain a caller's token in deferred work.
        path = scope["path"].removeprefix(scope.get("root_path", ""))
        if scope["method"] not in {"GET", "HEAD", "OPTIONS"} and path not in {"/result", "/validation"}:
            return await JSONResponse({"detail": "This example supports synchronous results"}, status_code=405)(scope, receive, send)
        authorization = dict(scope["headers"]).get(b"authorization", b"").decode()
        scheme, _, value = authorization.partition(" ")
        token = value if scheme.lower() == "bearer" else ""
        if token.startswith("oidc/"):
            token = token.split("/", 2)[-1]
        if path in {"/result", "/validation"} and not token:
            return await JSONResponse({"detail": "An access token is required"}, status_code=401,
                                      headers={"WWW-Authenticate": "Bearer", "Cache-Control": "private, no-store"})(scope, receive, send)
        current = CALLER.set(token)
        try:
            async def no_store(message):
                if message["type"] == "http.response.start":
                    message["headers"] = [(key, value) for key, value in message.get("headers", []) if key.lower() != b"cache-control"]
                    message["headers"].append((b"cache-control", b"private, no-store"))
                await send(message)
            await self.app(scope, receive, no_store)
        finally:
            CALLER.reset(current)


app = CORSMiddleware(CallerContext(application),
                     allow_origins=[os.environ.get("RASTER_WEB_ORIGIN", "http://titiler-openeo.localhost:8080")],
                     allow_methods=["GET", "HEAD", "POST", "OPTIONS"],
                     allow_headers=["Authorization", "Content-Type"],
                     expose_headers=["Content-Disposition"])
