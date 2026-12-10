#!/usr/bin/env python3
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check the configured Web Editor with a fresh Chromium session."""

import argparse
import base64
from contextlib import contextmanager
import http.client
import json
from pathlib import Path
import subprocess
import tempfile
import time
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright
import yaml


ROOT = Path(__file__).resolve().parents[2]
ORIGIN = yaml.safe_load((ROOT / "examples/raster-access/inputs.yaml").read_text())["web"]["origin"]
BASE = ["kubectl", "--kubeconfig", "/tmp/provider-datalab-it.kubeconfig", "--context", "kind-provider-datalab-it",
        "-n", "test-raster"]


def serving():
    url = urlsplit(ORIGIN)
    connection = http.client.HTTPConnection("127.0.0.1", url.port, timeout=2)
    try:
        connection.request("GET", "/index.html", headers={"Host": url.netloc})
        response = connection.getresponse()
        assert response.getheader("X-Datalab-Demo") == "raster-access", "Another service uses the editor port"
        return response.status == 200
    except (ConnectionRefusedError, TimeoutError):
        return False
    finally:
        connection.close()


@contextmanager
def editor():
    process = None
    if not serving():
        port = urlsplit(ORIGIN).port
        process = subprocess.Popen([*BASE, "port-forward", "service/webeditor", f"{port}:8080", "--address=127.0.0.1"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        deadline = time.monotonic() + 30
        while not serving():
            assert process is not None and process.poll() is None, "Editor port forwarding failed"
            assert time.monotonic() < deadline, "Editor port forwarding did not start"
            time.sleep(0.2)
        yield
    finally:
        if process:
            process.terminate()
            process.wait(timeout=10)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", help="Use an installed Chromium executable")
    args = parser.parse_args()
    expect.set_options(timeout=60000)
    root = ROOT / "build/raster-access"
    root.mkdir(parents=True, exist_ok=True)
    output = Path(tempfile.mkdtemp(prefix="webeditor.", dir=root))
    # Keep the generated test password and browser tokens in memory only.
    password = subprocess.check_output([*BASE, "exec", "deployment/client", "--", "python", "-c",
        'import json; print(json.load(open("/tmp/raster-identities.json"))["john"]["password"])'], text=True).strip()
    authorization = ""
    graph = None
    statuses = []
    with editor(), tempfile.TemporaryDirectory(prefix="raster-browser.") as temporary, sync_playwright() as playwright:
        options = {"env": {"XDG_CONFIG_HOME": temporary, "XDG_CACHE_HOME": temporary, "LANG": "C.UTF-8"}}
        if args.browser:
            options["executable_path"] = args.browser
        browser = playwright.chromium.launch(**options)
        context = browser.new_context(accept_downloads=True, viewport={"width": 1440, "height": 1100})
        page = context.new_page()
        page.set_default_timeout(60000)
        page.on("dialog", lambda dialog: dialog.accept())

        def response_received(response):
            nonlocal authorization, graph
            path = urlsplit(response.url).path
            if path.startswith("/backend/"):
                statuses.append({"path": path, "status": response.status})
            if path == "/backend/result" and response.request.method == "POST":
                authorization = response.request.headers.get("authorization", "")
                graph = response.request.post_data_json

        page.on("response", response_received)
        try:
            page.goto(ORIGIN)
            login = page.get_by_role("button", name="Log in with OIDC", exact=True)
            expect(login).to_be_visible()
            expect(page.get_by_text("You need to specify the", exact=False)).to_have_count(0)
            page.screenshot(path=str(output / "01-editor.png"))
            with page.expect_popup() as popup_info:
                login.click()
            popup = popup_info.value
            popup.locator("#username").fill("john")
            popup.screenshot(path=str(output / "02-sign-in.png"))
            popup.locator("#password").fill(password)
            with popup.expect_event("close", timeout=60000):
                popup.locator("#kc-login").click()
            expect(login).to_have_count(0)
            print("PASS Web Editor selects the backend and client, loads the graph, and signs in as John", flush=True)
            page.screenshot(path=str(output / "03-signed-in.png"))
            page.get_by_text("Data Processing", exact=True).first.click()
            run = page.get_by_role("button", name="Run directly")
            expect(run).to_be_enabled()
            page.screenshot(path=str(output / "04-run.png"))
            with page.expect_download(timeout=180000) as download, page.expect_response(
                    lambda response: urlsplit(response.url).path == "/backend/result", timeout=180000) as result:
                run.click()
            response = result.value
            assert response.status == 200, "The Web Editor's synchronous request failed"
            content = response.body()
            download.value.save_as(output / "john-webeditor.tif")
            assert (output / "john-webeditor.tif").read_bytes() == content, "The editor downloaded a different response"
            expect(page.get_by_text("Processing in progress, please wait...", exact=False)).to_have_count(0)
            page.screenshot(path=str(output / "05-result.png"))
            assert graph["process"]["process_graph"]["read"]["arguments"]["url"].endswith(
                "/S2B_T33UXP_20260519T100022_L2A/rgb.tif"), "The editor did not load the Vienna graph"
            payload = authorization.split("/")[-1].split(".")[1]
            claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
            assert claims["preferred_username"] == "john"
            assert claims["resource_access"]["test-raster-joe"]["roles"] == ["s3_shared-rasters"]
            verify = """
import sys
import numpy as np
from rasterio.io import MemoryFile
with MemoryFile(sys.stdin.buffer.read()) as first, MemoryFile(open('/tmp/john-titiler-openeo.tif', 'rb').read()) as second:
    with first.open() as actual, second.open() as expected:
        assert actual.count == expected.count == 3 and actual.shape == expected.shape == (2387, 1760)
        assert actual.crs == expected.crs and actual.transform == expected.transform
        assert actual.nodata == expected.nodata == 0
        assert np.array_equal(actual.read(), expected.read())
print('PASS browser result has the original Vienna RGB pixels and CRS')
"""
            subprocess.run([*BASE, "exec", "-i", "deployment/client", "--", "python", "-c", verify], input=content, check=True)
            validation = page.evaluate('''async ({authorization, process}) => {
                const response = await fetch('/backend/validation', {method: 'POST',
                    headers: {'Authorization': authorization, 'Content-Type': 'application/json'}, body: JSON.stringify(process)});
                return {status: response.status, body: await response.json()};
            }''', {"authorization": authorization, "process": graph["process"]})
            assert validation["status"] == 200 and validation["body"]["errors"] == []
            private = json.loads(json.dumps(graph))
            read = private["process"]["process_graph"]["read"]["arguments"]
            read["url"] = read["url"].replace("/shared-rasters/", "/private/")
            denied = page.evaluate('''async ({authorization, graph}) => {
                const response = await fetch('/backend/result', {method: 'POST',
                    headers: {'Authorization': authorization, 'Content-Type': 'application/json'}, body: JSON.stringify(graph)});
                return {status: response.status, cache: response.headers.get('Cache-Control')};
            }''', {"authorization": authorization, "graph": private})
            assert denied["status"] == 403 and "no-store" in denied["cache"]
            page.reload()
            expect(page.get_by_role("button", name="Log in with OIDC", exact=True)).to_have_count(0)
            page.get_by_text("Data Processing", exact=True).first.click()
            run = page.get_by_role("button", name="Run directly")
            expect(run).to_be_enabled()
            with page.expect_download(timeout=180000) as repeated_download, page.expect_response(
                    lambda response: urlsplit(response.url).path == "/backend/result", timeout=180000) as repeated:
                run.click()
            assert repeated.value.status == 200, "The browser session did not survive reload"
            repeated_download.value.path()
            expect(page.get_by_text("Processing in progress, please wait...", exact=False)).to_have_count(0)
            page.mouse.move(10, 110)
            page.screenshot(path=str(output / "editor.png"))
            (output / "results.json").write_text(json.dumps({"backendSelected": True, "graphLoaded": True,
                "johnPkceLogin": True, "viennaResult": True, "downloadVerified": True, "validation": True, "privateDenied": True, "sessionAfterReload": True,
                "requests": statuses}, indent=2) + "\n")
            print("PASS Web Editor: preset backend and Vienna graph, John sign-in, synchronous result, private denial, and session reload")
            print("Browser results: " + str(output))
        except Exception:
            page.screenshot(path=str(output / "failure.png"))
            raise
        finally:
            context.close()
            browser.close()


if __name__ == "__main__":
    main()
