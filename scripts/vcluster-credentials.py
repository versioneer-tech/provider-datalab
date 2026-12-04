#!/usr/bin/env python3
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Use a caller token or sign in through the Datalab device flow."""

import argparse
import base64
from binascii import Error as Base64Error
from contextlib import contextmanager
from datetime import datetime, timezone
from getpass import getpass, GetPassWarning
import hashlib
import json
import os
from pathlib import Path
import secrets
import ssl
import stat
import sys
import time
import warnings
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


class OAuthError(ValueError):
    pass


def token_expiry(token):
    payload = token.split('.')[1]
    claims = json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))
    # The API validates the JWT. This value controls only local token reuse.
    return float(claims['exp'])


def post(issuer, endpoint, values, context):
    request = Request(issuer + '/protocol/openid-connect/' + endpoint,
                      data=urlencode(values).encode())
    try:
        with urlopen(request, context=context, timeout=30) as result:
            return json.load(result)
    except HTTPError as error:
        try:
            code = json.load(error).get('error')
        except (ValueError, AttributeError):
            code = None
        # Do not copy server responses: they can contain credentials.
        raise OAuthError(code or 'token_request_failed') from None


def device_login(issuer, client, scope, context):
    device = post(issuer, 'auth/device', {**client, 'scope': scope}, context)
    print('Open ' + device['verification_uri'] + ' and enter code ' + device['user_code']
          + ' to sign in to ' + client['client_id'] + '.', file=sys.stderr)
    deadline = time.monotonic() + float(device['expires_in'])
    interval = max(1, float(device.get('interval', 5)))
    while time.monotonic() + interval < deadline:
        time.sleep(interval)
        try:
            return post(issuer, 'token', {
                **client, 'grant_type': 'urn:ietf:params:oauth:grant-type:device_code',
                'device_code': device['device_code'],
            }, context)
        except OAuthError as error:
            if str(error) == 'slow_down':
                interval += 5
            elif str(error) != 'authorization_pending':
                raise
    raise OAuthError('expired_token')


@contextmanager
def cache_directory(path, parent=None):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    path = Path(path)
    if parent is None:
        path = path.absolute()
        directory = os.open(path.anchor, flags)
        parts = path.parts[1:]
    else:
        directory = os.dup(parent)
        parts = path.parts
    try:
        for part in parts:
            try:
                os.mkdir(part, 0o700, dir_fd=directory)
            except FileExistsError:
                pass
            child = os.open(part, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        info = os.fstat(directory)
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError('The cache directory must be owned by the current user with mode 0700')
        yield directory
    finally:
        os.close(directory)


def cache_file(directory, name):
    try:
        descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    except FileNotFoundError:
        return None
    info = os.fstat(descriptor)
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
        os.close(descriptor)
        raise ValueError('The cache file must be a private regular file owned by the current user')
    return descriptor


def read_cache(directory, name):
    descriptor = cache_file(directory, name)
    if descriptor is None:
        return {}
    try:
        with os.fdopen(descriptor) as source:
            value = json.load(source)
        return value if isinstance(value, dict) else {}
    except ValueError:
        return {}


def save_cache(directory, name, value):
    descriptor = cache_file(directory, name)
    if descriptor is not None:
        os.close(descriptor)
    temporary = '.datalab-cache-' + secrets.token_hex(16)
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         0o600, dir_fd=directory)
    try:
        with os.fdopen(descriptor, 'w') as output:
            os.fchmod(output.fileno(), 0o600)
            json.dump(value, output)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
        os.fsync(directory)
    finally:
        try:
            os.unlink(temporary, dir_fd=directory)
        except FileNotFoundError:
            pass


def secret_cache_name(args):
    return hashlib.sha256(json.dumps([args.issuer, args.client_id]).encode()).hexdigest() + '.json'


def client_secret(args, directory):
    if args.client_secret_file:
        secret = Path(args.client_secret_file).read_text().strip()
        source = 'file'
    elif args.client_secret_env:
        secret = os.environ[args.client_secret_env]
        source = 'environment'
    else:
        if not args.no_store_client_secret:
            with cache_directory('client-secrets', directory) as saved:
                secret = read_cache(saved, secret_cache_name(args)).get('client_secret')
            if isinstance(secret, str) and secret:
                return secret, 'saved'
        info = os.environ.get('KUBERNETES_EXEC_INFO')
        interactive = json.loads(info).get('spec', {}).get('interactive', False) if info else True
        if not interactive or not sys.stdin.isatty():
            raise ValueError('Client secret input requires an interactive terminal')
        # Stop instead of echoing the secret if terminal control is unavailable.
        with warnings.catch_warnings():
            warnings.simplefilter('error', GetPassWarning)
            secret = getpass('Client secret for ' + args.client_id + ': ', stream=sys.stderr)
        source = 'prompt'
    if not secret:
        raise ValueError('Empty client secret')
    return secret, source


def login(args):
    scope = ' '.join(sorted(set(['openid', 'offline_access', *(args.scope or [])])))
    key = hashlib.sha256(json.dumps([args.issuer, args.client_id, scope]).encode()).hexdigest()
    with cache_directory(Path(args.cache_dir).expanduser()) as directory:
        return login_cached(args, scope, key + '.json', directory)


def login_cached(args, scope, name, directory):
    cached = {} if args.force_login else read_cache(directory, name)
    try:
        session_expires = float(cached.get('session_expires_at', 0))
    except (ValueError, TypeError):
        session_expires = 0
    if session_expires <= time.time() + 30:
        cached = {}
    try:
        expires = min(float(cached['expires_at']), token_expiry(cached['access_token']))
        if expires > time.time() + 30:
            return cached['access_token'], expires
    except (ValueError, Base64Error, KeyError, IndexError, TypeError):
        pass

    ca_data = base64.b64decode(args.issuer_ca_data).decode() if args.issuer_ca_data else None
    context = ssl.create_default_context(cafile=args.issuer_ca, cadata=ca_data)
    secret, source = client_secret(args, directory)
    client = {'client_id': args.client_id, 'client_secret': secret}
    token = None
    try:
        if cached.get('refresh_token'):
            try:
                token = post(args.issuer, 'token', {
                    **client, 'grant_type': 'refresh_token', 'refresh_token': cached['refresh_token'],
                }, context)
            except OAuthError as error:
                if str(error) != 'invalid_grant':
                    raise
        if token is None:
            cached = {}
            token = device_login(args.issuer, client, scope, context)
            session_expires = time.time() + 30 * 24 * 60 * 60
    except OAuthError as error:
        if source == 'saved' and str(error) == 'invalid_client':
            with cache_directory('client-secrets', directory) as saved:
                descriptor = cache_file(saved, secret_cache_name(args))
                if descriptor is not None:
                    os.close(descriptor)
                    os.unlink(secret_cache_name(args), dir_fd=saved)
            raise OAuthError('saved_client_rejected') from None
        raise
    expires = min(time.time() + float(token['expires_in']), token_expiry(token['access_token']), session_expires)
    if expires <= time.time() + 30:
        raise ValueError('The issued token has expired')
    save_cache(directory, name, {
        'access_token': token['access_token'], 'expires_at': expires,
        'refresh_token': token.get('refresh_token', cached.get('refresh_token')),
        'session_expires_at': session_expires,
    })
    if source == 'prompt' and not args.no_store_client_secret:
        with cache_directory('client-secrets', directory) as saved:
            save_cache(saved, secret_cache_name(args), {'client_secret': secret})
    return token['access_token'], expires


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--issuer')
    parser.add_argument('--client-id')
    parser.add_argument('--token-only', action='store_true', help='Use only a caller token file; never start login.')
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--access-token-file', default=os.environ.get('DATALAB_ACCESS_TOKEN_FILE'))
    source.add_argument('--client-secret-file')
    source.add_argument('--client-secret-env')
    parser.add_argument('--no-store-client-secret', action='store_true',
                        help='Do not read or save prompted client secrets in the cache.')
    parser.add_argument('--scope', action='append', help='OAuth scope; repeat for more scopes. No workspace permission scope is requested by default.')
    parser.add_argument('--cache-dir', default=os.environ.get('DATALAB_TOKEN_CACHE_DIR') or str(
        Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache') / 'datalab' / 'oidc'))
    parser.add_argument('--force-login', action='store_true', help='Ignore cached tokens and start device login.')
    parser.add_argument('--issuer-ca')
    parser.add_argument('--issuer-ca-data')
    args = parser.parse_args()
    if args.token_only:
        if args.client_secret_file or args.client_secret_env:
            parser.error('--token-only does not accept client credentials.')
        if not args.access_token_file:
            parser.error('Supply --access-token-file or set DATALAB_ACCESS_TOKEN_FILE.')
    else:
        if not args.client_secret_file and not args.client_secret_env:
            args.client_secret_file = os.environ.get('DATALAB_CLIENT_SECRET_FILE')
    if sum(bool(value) for value in (args.access_token_file, args.client_secret_file, args.client_secret_env)) > 1:
        parser.error('Supply one access token file or client secret source. Set DATALAB_ACCESS_TOKEN_FILE or DATALAB_CLIENT_SECRET_FILE.')
    if not args.access_token_file:
        if not args.issuer or not args.client_id:
            parser.error('Device login requires --issuer and --client-id.')
        if not args.issuer.startswith('https://'):
            parser.error('--issuer must use HTTPS')
        args.issuer = args.issuer.rstrip('/')
    try:
        if args.access_token_file:
            token = Path(args.access_token_file).read_text().strip()
            expires = token_expiry(token)
        else:
            token, expires = login(args)
            expires -= 10
        credential = {
            'apiVersion': 'client.authentication.k8s.io/v1', 'kind': 'ExecCredential',
            'status': {'token': token, 'expirationTimestamp': datetime.fromtimestamp(
                expires, timezone.utc).isoformat().replace('+00:00', 'Z')},
        }
    except OAuthError as error:
        message = {
            'access_denied': 'Device login was denied. Run kubectl again to retry.',
            'expired_token': 'The device code expired. Run kubectl again for a new code.',
            'invalid_client': 'Keycloak rejected the client credentials. Check the client ID and secret.',
            'saved_client_rejected': 'Keycloak rejected the saved client secret. The saved copy was removed. '
                                     'Run again in an interactive terminal to enter a replacement.',
            'unauthorized_client': 'Keycloak did not allow this login flow. Check the client settings.',
            'invalid_scope': 'Keycloak rejected the requested login scopes.',
            'invalid_request': 'Keycloak rejected the request. Check client policies and the server refresh-event support.',
        }.get(str(error), 'Keycloak rejected the token request. Check the client and login settings.')
        print(message, file=sys.stderr)
        return 1
    except (OSError, URLError, ValueError, Base64Error, KeyError, IndexError, TypeError, OverflowError,
            EOFError, GetPassWarning):
        print('Could not obtain a Datalab API token. Check the token file, client secret, or device login. '
              'Set DATALAB_ACCESS_TOKEN_FILE or DATALAB_CLIENT_SECRET_FILE, or use an interactive terminal. '
              'For a new login, use --force-login.', file=sys.stderr)
        return 1
    print(json.dumps(credential))
    return 0


if __name__ == '__main__':
    sys.exit(main())
