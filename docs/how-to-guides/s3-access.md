# S3 client access

The read-only S3 endpoint is experimental.

## Enable the endpoint

Set `httpRoute.enableS3: true` in the selected
[EnvironmentConfig](installation.md#identity-and-endpoints), with Gateway
Data exposure configured under [Service addresses](installation.md#service-addresses).
Then declare at least one export in the Datalab. For example:

```yaml
spec:
  s3:
    exports:
      all:
        source:
          bucket: satellite-data
          prefix: ""
```

This adds the S3 endpoint to that Data-enabled Datalab's browser hostname.
With omitted or empty exports, the provider creates no S3 server or endpoint.
`all` is an ordinary export name. This example exposes only `satellite-data`,
through virtual bucket `all`. An empty prefix selects the whole source bucket.

Use a Gateway API controller that supports HTTPRoute header regular
expressions, such as Contour. Add a ReferenceGrant if its certificate Secret
is in another namespace. With S3 disabled, Data requests use the browser service.
The [network policies](https://github.com/versioneer-tech/provider-datalab/blob/main/SECURITY.md#service-policies)
must permit access from the Gateway and access to object storage and IAM.

## S3 access to s-jane

The [Jane example](https://github.com/versioneer-tech/provider-datalab/blob/main/examples/base/003-lab.yaml)
creates the Datalab `s-jane` and selects `datalab-custom`. Add the explicit
export above to that Datalab. With the example
EnvironmentConfig, its endpoint is `https://s-jane.lab.acme.com` and its issuer
is `https://identity.acme.com/realms/acme`. Replace these example DNS names
with your environment's values.

The endpoint uses a Keycloak access token as `AWS_SESSION_TOKEN` and
`<datalab>.s3.<profile>` for both AWS signing values. It reads data through the
configured object-storage credentials.

| Credential field | Value |
| --- | --- |
| `AccessKeyId` | `s-jane.s3.all` |
| `SecretAccessKey` | `s-jane.s3.all` |
| `SessionToken` | Keycloak JWT access token |
| `Expiration` | Token expiry |

The signing values are public tenant identifiers. They do not grant access
without a valid JWT. The token must include `s-jane` in `aud`, with `ws_api`
and `s3_all` under `resource_access.s-jane.roles` for export `all`. Workspace
roles alone do not grant S3 reads. The helper requests `s-jane:s3_all`.
The export and upstream storage policy limit which objects the client can read.
Missing or invalid tokens cannot use a browser cookie or an unsigned request
as a fallback.

The generated Datalab client always adds its own audience. Other
OAuth clients must emit the same audience and tenant roles. Service-account
tokens do not need a verified email address.

The following Bash commands use the
[credential helper](https://github.com/versioneer-tech/provider-datalab/blob/main/tests/s3/s3-credentials.py)
from the repository root. It uses the client credentials grant with `s-jane`
as the client ID. At the prompt, enter `clientSecret` from the Secret referenced
by the client's `status.oauth2[].secretRef`. The commands read virtual bucket
`all` with path-style requests.

Set the client secret for either method:

```bash
CLIENT_SECRET="$(python3 -c 'import getpass; print(getpass.getpass("CLIENT_SECRET: "))')"
export CLIENT_SECRET
```

### Manual token retrieval

```bash
export AWS_ACCESS_KEY_ID=s-jane.s3.all AWS_SECRET_ACCESS_KEY=s-jane.s3.all
export AWS_ENDPOINT_URL=https://s-jane.lab.acme.com
export AWS_DEFAULT_REGION=us-east-1
export AWS_PROFILE=s-jane
aws configure set s3.addressing_style path --profile s-jane

credentials="$(python3 tests/s3/s3-credentials.py \
  --tenant s-jane \
  --issuer https://identity.acme.com/realms/acme)"
AWS_SESSION_TOKEN="$(printf '%s' "$credentials" | \
  python3 -c 'import json, sys; print(json.load(sys.stdin)["SessionToken"])')"
export AWS_SESSION_TOKEN
unset credentials

aws s3 ls s3://all/
```

Run the token retrieval command again after the token expires, or use automatic
renewal below.

### Automatic token renewal with credential_process

Clear the manual AWS settings so that the CLI uses the profile's credential
process. The CLI obtains new credentials when needed, using the helper's
`Expiration` value.

```bash
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
unset AWS_CONFIG_FILE AWS_PROFILE AWS_ENDPOINT_URL
unset AWS_DEFAULT_REGION AWS_REGION

export AWS_PROFILE=s-jane

aws configure set region us-east-1 --profile s-jane
aws configure set endpoint_url https://s-jane.lab.acme.com --profile s-jane
aws configure set s3.addressing_style path --profile s-jane
aws configure set credential_process \
  "python3 \"$PWD/tests/s3/s3-credentials.py\" --tenant s-jane --issuer https://identity.acme.com/realms/acme" \
  --profile s-jane

aws s3 ls s3://all/
```

Keep `CLIENT_SECRET` available in the environment of the AWS CLI or SDK
process. If you move the repository, update the helper's absolute path in the
profile.

The endpoint supports list, HEAD, GET, and byte-range GET requests. It remains
read only even when the Data browser has write permissions. Writes and
presigned S3 URLs are rejected. packageR download and share links use the
browser route.

## Virtual exports

Declare named views in the Datalab. Each view maps one virtual bucket to a
backend bucket and prefix:

```yaml
spec:
  users: [joe]
  s3:
    exports:
      project-a:
        source:
          bucket: satellite-data
          prefix: processed/2026/region-a/
```

For Datalab `s-joe`, request the optional scope `s-joe:s3_project-a`. The
resulting token needs `ws_api` and `s3_project-a`. Select the view with these
signing values:

```text
AWS_ACCESS_KEY_ID=s-joe.s3.project-a
AWS_SECRET_ACCESS_KEY=s-joe.s3.project-a
AWS_SESSION_TOKEN=<Keycloak access token>
```

Read `s3://project-a/tile.tif` to retrieve backend object
`s3://satellite-data/processed/2026/region-a/tile.tif`. The physical prefix
does not appear in the virtual object key. The credential helper accepts
`--export project-a` to request that scope and return the matching signing
values.

Declare at most 20 exports. Names use 3-40 lowercase letters, digits, or hyphens,
start with a letter, and end with a letter or digit. Every export needs a source,
including `all`. A prefix must be empty or end in `/`; leading slashes, empty
path segments, and `.` or `..` segments are rejected. An export source cannot
change in place. Use a new export name for another bucket or prefix.
Do not reuse deleted names while old tokens or cached views can remain.

`status.s3` publishes the proxy URL and each profile's role, scope, signing
identifier, virtual bucket, and readiness. It contains no access tokens.
