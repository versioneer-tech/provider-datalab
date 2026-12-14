#!/usr/bin/env python3
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Test Datalab browser routing and read-only S3 access on one hostname."""

import argparse
import configparser
import json
import os
from pathlib import Path
import ssl
import time
import urllib.error
import urllib.request
from urllib.parse import quote

import boto3
from botocore import UNSIGNED
from botocore.config import Config
from botocore.exceptions import ClientError


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tenant', default='verify-s3')
    parser.add_argument('--issuer', default='http://keycloak.keycloak:8080/realms/integration')
    parser.add_argument('--browser-only', action='store_true')
    parser.add_argument('--no-public-share', action='store_true')
    args = parser.parse_args()
    endpoint = f'https://{args.tenant}.lab.acme.com'
    certificate = '/certs/tls.crt'

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *_args):
            return None

    opener = urllib.request.build_opener(
        NoRedirect(), urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=certificate)))
    for url, expected in ((endpoint + '/', 302), (endpoint.replace('https:', 'http:') + '/', 301)):
        try:
            opener.open(url, timeout=10)
        except urllib.error.HTTPError as exc:
            assert exc.code == expected, (url, exc.code)
            location = exc.headers['Location']
            redirect_target = args.issuer + '/' if expected == 302 else endpoint
            assert location.startswith(redirect_target), location
            print(f'GET {url} -> {exc.code}; Location: {location.split("?")[0]}', flush=True)
        else:
            raise AssertionError('Expected redirect: ' + url)
    cors_request = urllib.request.Request(endpoint + '/share/public/', headers={'Origin': 'https://viewer.acme.com'})
    if args.no_public_share:
        try:
            opener.open(cors_request, timeout=10)
        except urllib.error.HTTPError as error:
            assert error.code == 302, error.code
            assert error.headers['Location'].startswith(args.issuer + '/'), error.headers['Location']
        else:
            raise AssertionError('An undeclared public share is accessible')
        print('PASS an undeclared public share uses browser login', flush=True)
        return
    with opener.open(cors_request, timeout=10) as response:
        assert response.status == 200
        assert response.headers.get('Access-Control-Allow-Origin') == '*'
    preflight = urllib.request.Request(endpoint + '/share/public/', method='OPTIONS', headers={
        'Origin': 'https://viewer.acme.com',
        'Access-Control-Request-Method': 'GET',
        'Access-Control-Request-Headers': 'Range',
    })
    with opener.open(preflight, timeout=10) as response:
        assert response.status == 204
        assert response.headers.get('Access-Control-Allow-Origin') == '*'
        assert 'GET' in response.headers.get('Access-Control-Allow-Methods', '')
        assert 'Range' in response.headers.get('Access-Control-Allow-Headers', '')
    other_origin = urllib.request.Request(endpoint + '/share/public/', headers={
        'Origin': 'https://other.example',
    })
    with opener.open(other_origin, timeout=10) as response:
        assert response.status == 200
        assert response.headers.get('Access-Control-Allow-Origin') == '*'
    print('PASS public package wildcard CORS and preflight', flush=True)
    if args.browser_only:
        return

    work = Path('/tmp/datalab-s3')
    work.mkdir(exist_ok=True)
    os.environ['AWS_CONFIG_FILE'] = str(work / 'config')
    os.environ['AWS_SHARED_CREDENTIALS_FILE'] = '/dev/null'
    os.environ['AWS_EC2_METADATA_DISABLED'] = 'true'
    config = Config(signature_version='s3v4', s3={'addressing_style': 'path'}, retries={'max_attempts': 0},
                    connect_timeout=5, read_timeout=15, user_agent='verify-s3-client')
    profile = configparser.RawConfigParser()
    profile['profile datalab'] = {
        'region': 'eu-central-1',
        'credential_process': f'python /test/s3-credentials.py --tenant {args.tenant} --issuer {args.issuer}',
    }
    with (work / 'config').open('w') as stream:
        profile.write(stream)
    session = boto3.Session(profile_name='datalab')
    client = session.client('s3', endpoint_url=endpoint, verify=certificate, config=config)

    # Seed the disposable backend. Public S3 access must remain read only.
    storage = boto3.client('s3', endpoint_url='http://default-hl.minio:9000', region_name='eu-central-1',
                           aws_access_key_id='minioadmin', aws_secret_access_key='minioadmin', config=config)
    bucket = 'verify-s3-data'
    try:
        storage.create_bucket(Bucket=bucket)
    except ClientError as exc:
        if exc.response['Error']['Code'] not in ('BucketAlreadyOwnedByYou', 'BucketAlreadyExists'):
            raise
    key = 'samples/folder/file with spaces.txt'
    content = f'Datalab S3 range read {time.time_ns()}\n'.encode()
    storage.put_object(Bucket=bucket, Key=key, Body=content)
    public_key = 'public/sample.txt'
    public_content = b'Public export fixture\n'
    storage.put_object(Bucket=bucket, Key=public_key, Body=public_content)
    virtual_bucket = 'all'
    object_path = '/' + virtual_bucket + '/' + quote(key, safe='/')
    assert {item['Name'] for item in client.list_buckets()['Buckets']} == {virtual_bucket}

    def list_with_key(reader, export, object_key, prefix=''):
        # rclone can cache a listing from before the object was uploaded.
        deadline = time.monotonic() + 30
        while True:
            try:
                result = reader.list_objects_v2(Bucket=export, Prefix=prefix)
                if object_key in {item['Key'] for item in result.get('Contents', [])}:
                    return result
            except ClientError as error:
                if error.response['ResponseMetadata']['HTTPStatusCode'] != 404:
                    raise
            if time.monotonic() >= deadline:
                raise AssertionError('The seeded object is not visible through S3.')
            time.sleep(1)

    anonymous = boto3.client('s3', endpoint_url=endpoint, region_name='eu-central-1', verify=certificate,
                            config=Config(signature_version=UNSIGNED, s3={'addressing_style': 'path'},
                                          retries={'max_attempts': 0}, connect_timeout=5, read_timeout=15))
    list_with_key(anonymous, 'public', 'sample.txt')
    assert anonymous.get_object(Bucket='public', Key='sample.txt')['Body'].read() == public_content
    for operation, arguments in (
            ('head_object', {'Bucket': virtual_bucket, 'Key': key}),
            ('put_object', {'Bucket': 'public', 'Key': 'sample.txt', 'Body': b'replacement'}),
            ('delete_object', {'Bucket': 'public', 'Key': 'sample.txt'})):
        try:
            getattr(anonymous, operation)(**arguments)
        except ClientError as error:
            assert error.response['ResponseMetadata']['HTTPStatusCode'] in (401, 403)
        else:
            raise AssertionError('An unsigned request bypassed an export restriction: ' + operation)
    assert anonymous.get_object(Bucket='public', Key='sample.txt')['Body'].read() == public_content

    def http_download(export, path, expected, token=None):
        headers = {'Authorization': 'Bearer ' + token} if token else {}
        request = urllib.request.Request(endpoint + '/api/public/dl/' + export + '/' + quote(path, safe='/'),
                                         headers=headers)
        deadline = time.monotonic() + 30
        while True:
            try:
                opener.open(request, timeout=15)
            except urllib.error.HTTPError as error:
                if error.code == 404 and time.monotonic() < deadline:
                    time.sleep(1)
                    continue
                assert error.code == 307, error.code
                location = error.headers['Location']
                break
            else:
                raise AssertionError('Expected a signed HTTP download redirect')
        with opener.open(location, timeout=15) as response:
            assert response.status == 200 and response.read() == expected

    http_download('public', 'sample.txt', public_content)
    http_download(virtual_bucket, key, content, session.get_credentials().get_frozen_credentials().token)
    try:
        opener.open(endpoint + '/api/public/dl/' + virtual_bucket + '/' + quote(key, safe='/'), timeout=15)
    except urllib.error.HTTPError as error:
        assert error.code in (401, 403), error.code
    else:
        raise AssertionError('A private HTTP export accepted an anonymous request')
    download = endpoint + '/api/public/share/' + virtual_bucket + '/' + quote(key, safe='/') + '?presign&followRedirect'
    for headers, expected in (
            ({'Sec-Fetch-Mode': 'navigate'}, (302,)),
            ({'Accept': 'text/html'}, (302,)),
            ({'Sec-Fetch-Mode': 'cors', 'Accept': 'text/html'}, (401,)),
            ({'Sec-Fetch-Mode': 'navigate', 'Authorization': 'Bearer invalid'}, (401, 403))):
        try:
            opener.open(urllib.request.Request(download, headers=headers), timeout=15)
        except urllib.error.HTTPError as error:
            assert error.code in expected, (headers.keys(), error.code)
            if error.code == 302:
                assert error.headers['Location'].startswith(args.issuer + '/'), error.headers['Location']
            else:
                assert not error.headers.get('Location'), 'An API or invalid token request started login'
        else:
            raise AssertionError('A private download bypassed authentication')
    print('PASS direct browser downloads start login; API and invalid token requests stay denied', flush=True)
    print('PASS anonymous public HTTP/S3 reads, private bearer downloads, and unsigned access restrictions', flush=True)

    def show(method, path, response, body):
        print(f'{method} {endpoint}{path} -> {response["ResponseMetadata"]["HTTPStatusCode"]}; '
              f'{json.dumps(body)}', flush=True)

    listed = list_with_key(client, virtual_bucket, key, prefix='samples/')
    show('GET', '/' + virtual_bucket + '?list-type=2&prefix=samples%2F', listed,
         {'Keys': [item['Key'] for item in listed['Contents']]})
    head = client.head_object(Bucket=virtual_bucket, Key=key)
    assert head['ContentLength'] == len(content)
    show('HEAD', object_path, head, {'Content-Length': head['ContentLength']})
    full = client.get_object(Bucket=virtual_bucket, Key=key)
    assert full['Body'].read() == content
    show('GET', object_path, full, {'Body': content.decode()})
    ranged = client.get_object(Bucket=virtual_bucket, Key=key, Range='bytes=4-10')
    assert ranged['ResponseMetadata']['HTTPStatusCode'] == 206
    assert ranged['Body'].read() == content[4:11]
    assert ranged['ContentRange'] == f'bytes 4-10/{len(content)}'
    show('GET Range: bytes=4-10', object_path, ranged,
         {'Content-Range': ranged['ContentRange'], 'Body': content[4:11].decode()})

    for method, operation, extra in (('PUT', 'put_object', {'Body': b'replacement'}),
                                      ('DELETE', 'delete_object', {})):
        try:
            getattr(client, operation)(Bucket=virtual_bucket, Key=key, **extra)
        except ClientError as exc:
            assert exc.response['ResponseMetadata']['HTTPStatusCode'] == 403
            show(method, object_path, exc.response, {'Result': 'read-only request rejected'})
        else:
            raise AssertionError('Read-only S3 accepted ' + method)
    assert client.get_object(Bucket=virtual_bucket, Key=key)['Body'].read() == content
    storage.delete_object(Bucket=bucket, Key=key)
    storage.delete_object(Bucket=bucket, Key=public_key)
    storage.delete_bucket(Bucket=bucket)
    print('PASS shared hostname, generated client credentials, S3 reads and read-only enforcement', flush=True)


if __name__ == '__main__':
    main()
