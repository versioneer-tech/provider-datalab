# S3 client access

Joe owns the workspace `test-raster-joe`. John is not a member, but needs to
read Joe's shared imagery. Joe exposes it as `shared-rasters`, a read-only
S3 export. John can read this export with a Keycloak token, without receiving
storage credentials or gaining access to Joe's private data.

Start with an existing [workspace](create-workspace.md). Ask the operator to
confirm that its storage credentials can read the source bucket and to configure
the endpoint and role assignments. S3 clients use the endpoint and an access token.

All `s3_*` export roles are read-only.
For writes, use storage credentials:

- Admins and members of Joe's workspace use that workspace's credentials.
- Admins and members of a different workspace use its credentials when Joe
  grants that workspace access to his bucket.

A bucket grant can be read-only, read-write, or write-only. A read-only grant
does not permit writes. These storage permissions are separate from John's
export role.

## Enable the endpoint

The operator sets `httpRoute.enableS3: true` in the selected
[EnvironmentConfig](installation.md#identity-and-endpoints), with Gateway
Data exposure configured under [Service addresses](installation.md#service-addresses).
The Datalab must declare at least one export, as shown below. With omitted
or empty exports, the provider creates no S3 server or endpoint.

Use a Gateway API controller that supports HTTPRoute header regular
expressions, such as Contour. Add a ReferenceGrant if its certificate Secret
is in another namespace. The
[network policies](https://github.com/versioneer-tech/provider-datalab/blob/main/SECURITY.md#service-policies)
must permit access from the Gateway and access to object storage and IAM.

The S3 endpoint shares the Data browser's hostname. With S3 disabled, Data
requests use the browser service.

## Virtual exports

An export maps a virtual S3 bucket to a storage bucket and prefix. In Joe's
workspace, expose the `imagery/` prefix from `test-raster-joe-shared`:

```yaml
apiVersion: versioneer.at/v1
kind: Datalab
metadata:
  name: test-raster-joe
  namespace: workspace
spec:
  users: [joe]
  s3:
    exports:
      shared-rasters:
        source:
          bucket: test-raster-joe-shared
          prefix: imagery/
```

Merge the export into the existing Datalab manifest and apply it through the
host API. Check `status.s3.profiles` and wait for the export to report `ready: true`
before connecting a client.

The client reads `s3://shared-rasters/scene.tif`. The gateway retrieves
`s3://test-raster-joe-shared/imagery/scene.tif` with the workspace's storage
credentials. The physical prefix does not appear in the client's object key.

`status.s3` publishes the endpoint and each export's role, scope, signing
identifier, virtual bucket, and readiness. It contains no access tokens.
For this export, the role is `s3_shared-rasters` and the optional scope is
`test-raster-joe:s3_shared-rasters`.

Declare at most 20 exports. Names use 3–40 lowercase letters, digits, or
hyphens, start with a letter, and end with a letter or digit. Every export
needs a source, including an export named `all`. An empty prefix selects
the whole source bucket. A non-empty prefix must end in `/`; leading slashes,
empty path segments, and `.` or `..` segments are rejected.

An export source cannot change in place. Use a new export name for another
bucket or prefix. Do not reuse deleted names while old tokens or cached
views can remain.

## Read an export

In Keycloak, assign John the role `s3_shared-rasters` under the client
`test-raster-joe`. This gives him read access to that export. It does not
make him a member of Joe's workspace. See [Authentication](authentication.md)
for login and scope configuration.

Use these settings in an S3 client:

| Setting | Value in this example |
| --- | --- |
| Endpoint | `https://test-raster-joe.lab.acme.com` |
| Access key ID | `test-raster-joe.s3.shared-rasters` |
| Secret access key | `test-raster-joe.s3.shared-rasters` |
| Session token | Keycloak access token with the export role |

The two signing values are public identifiers. The access token must contain
the Datalab in `aud` and `s3_shared-rasters` under
`resource_access.test-raster-joe.roles`. Request scope
`test-raster-joe:s3_shared-rasters` when using the Datalab client.
The endpoint supports list, HEAD, GET, and byte-range GET
requests. Writes and presigned S3 URLs are rejected, even when the Data
browser permits writes. packageR download and share links use the browser route.

The token permits only exports whose roles it contains. After access is
revoked, an issued token can still work until it expires; see
[login lifetime](authentication.md#login-lifetime).

### Manual token retrieval

The following Bash commands use the workspace's service account and the
[credential helper](https://github.com/versioneer-tech/provider-datalab/blob/main/tests/s3/s3-credentials.py)
from the repository root. The helper uses the workspace's OAuth client
secret to obtain read-only export tokens. At the prompt, enter `clientSecret`
from the Secret listed in the Datalab's `status.oauth2[].secretRef`.
John's browser login is shown [below](#view-and-process-the-raster).

These commands use example DNS names. Replace the endpoint and issuer with
your workspace's published values. They require Bash, Python 3, and the AWS CLI.
Run them from the repository root, where `tests/s3/s3-credentials.py` is available.

```bash
CLIENT_SECRET="$(python3 -c 'import getpass; print(getpass.getpass("CLIENT_SECRET: "))')"
export CLIENT_SECRET
export AWS_ACCESS_KEY_ID=test-raster-joe.s3.shared-rasters
export AWS_SECRET_ACCESS_KEY=test-raster-joe.s3.shared-rasters
export AWS_ENDPOINT_URL=https://test-raster-joe.lab.acme.com
export AWS_DEFAULT_REGION=us-east-1
export AWS_PROFILE=test-raster-joe
aws configure set s3.addressing_style path --profile test-raster-joe

credentials="$(python3 tests/s3/s3-credentials.py \
  --tenant test-raster-joe --export shared-rasters \
  --issuer https://identity.acme.com/realms/acme)"
AWS_SESSION_TOKEN="$(printf '%s' "$credentials" | \
  python3 -c 'import json, sys; print(json.load(sys.stdin)["SessionToken"])')"
export AWS_SESSION_TOKEN
unset credentials

aws s3 ls s3://shared-rasters/
```

Repeat token retrieval after expiry, or use automatic renewal.

### Automatic token renewal with credential_process

Keep `CLIENT_SECRET` from the preceding example available to the AWS CLI or
SDK. Clear manual AWS settings, then configure the credential process:

```bash
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
unset AWS_CONFIG_FILE AWS_PROFILE AWS_ENDPOINT_URL
unset AWS_DEFAULT_REGION AWS_REGION

export AWS_PROFILE=test-raster-joe
aws configure set region us-east-1 --profile test-raster-joe
aws configure set endpoint_url https://test-raster-joe.lab.acme.com --profile test-raster-joe
aws configure set s3.addressing_style path --profile test-raster-joe
aws configure set credential_process \
  "python3 \"$PWD/tests/s3/s3-credentials.py\" --tenant test-raster-joe --export shared-rasters --issuer https://identity.acme.com/realms/acme" \
  --profile test-raster-joe

aws s3 ls s3://shared-rasters/
```

The CLI obtains a new token when needed, using the helper's `Expiration`
value. If you move the repository, update the helper's path in the profile.

## View and process the raster

The [local Kind walkthrough](https://github.com/versioneer-tech/provider-datalab/blob/main/tests/README.md#s3-access-examples)
prepares Joe's workspace, John's login, and the Vienna imagery. It runs:

1. **EOAPIC STAC catalogue** to list images and their S3 locations.
2. **STAC Auth Proxy** to control which catalogue items John can see.
3. **TiTiler-openEO** to run a process graph and return a GeoTIFF.
4. **TiTiler-STACAPI** to read catalogue items and return map tiles.

The openEO Web Editor has the TiTiler-openEO backend and a process graph for
the May 2026 Vienna RGB scene selected.

1. Open the editor as described in the
   [walkthrough](https://github.com/versioneer-tech/provider-datalab/blob/main/tests/README.md#open-the-web-editor).
2. Select **Log in with OIDC** and sign in as `john`.
3. Select **Data Processing → Run directly**. Save the downloaded GeoTIFF.

![John signed in to the Web Editor with the Vienna process graph.](../imgs/use-cases/john-titiler-openeo.png)

The graph reads the shared image and returns its RGB pixels and map
coordinates. To check the access boundary, change `/shared-rasters/` to
`/private/` in the source URL under **Code** and run it again. The request
must return HTTP `403`. Restore the shared URL afterward.

The example supports synchronous requests. Batch jobs and persistent
services are disabled.

### Use the processing API

Send the [process graph](https://github.com/versioneer-tech/provider-datalab/blob/main/examples/raster-access/john-process.json)
as the JSON body of this TiTiler-openEO request:

```http
POST /result
Authorization: Bearer oidc/oidc/<access-token>
Content-Type: application/json
```

The response contains the GeoTIFF. Through the Web Editor's proxy, the
request path is `/backend/result`.

### View a map tile

TiTiler-STACAPI reads images from the same export. John needs permission to
see the catalogue item through STAC Auth Proxy and to read its S3 export.

![Vienna RGB tile read through John's shared imagery export.](../imgs/use-cases/vienna-rgb-tile.png)

This tile shows the Vienna city centre at zoom 13, using the uploaded May
scene and John's access token.
