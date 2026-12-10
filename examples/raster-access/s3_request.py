# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Sign a path-style S3 request with an explicit identity."""

import datetime
import hashlib
import hmac
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def s3_request(endpoint, bucket, key="", *, access_key, secret_key, token=None,
               method="HEAD", data=None, context=None):
    endpoint = endpoint.rstrip("/")
    address = urlsplit(endpoint)
    if address.scheme not in {"http", "https"} or address.path or address.query or address.fragment:
        raise ValueError("An S3 endpoint must contain only a scheme and host")
    path = quote("/" + bucket + ("/" + key if key else ""), safe="/-_.~")
    now = datetime.datetime.now(datetime.timezone.utc)
    day, timestamp = now.strftime("%Y%m%d"), now.strftime("%Y%m%dT%H%M%SZ")
    payload = hashlib.sha256(data or b"").hexdigest()
    headers = {"host": address.netloc, "x-amz-content-sha256": payload, "x-amz-date": timestamp}
    if token:
        headers["x-amz-security-token"] = token
    names = ";".join(sorted(headers))
    canonical = "\n".join([method, path, "", "".join(f"{name}:{headers[name]}\n" for name in sorted(headers)),
                           names, payload])
    scope = f"{day}/us-east-1/s3/aws4_request"
    message = "\n".join(["AWS4-HMAC-SHA256", timestamp, scope, hashlib.sha256(canonical.encode()).hexdigest()])
    signing_key = ("AWS4" + secret_key).encode()
    for part in (day, "us-east-1", "s3", "aws4_request"):
        signing_key = hmac.new(signing_key, part.encode(), hashlib.sha256).digest()
    signature = hmac.new(signing_key, message.encode(), hashlib.sha256).hexdigest()
    headers["authorization"] = (f"AWS4-HMAC-SHA256 Credential={access_key}/{scope}, "
                                f"SignedHeaders={names}, Signature={signature}")
    opener = build_opener(NoRedirect(), HTTPSHandler(context=context))
    return opener.open(Request(endpoint + path, data=data, method=method, headers=headers), timeout=30)
