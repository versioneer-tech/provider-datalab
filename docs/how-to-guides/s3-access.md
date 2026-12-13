# S3 client access

John needs to read imagery from Joe's workspace without receiving its storage
credentials. Joe declares a read-only export named `vienna`, backed by a selected
bucket and prefix. John uses an S3 client with a token containing that export's role.

Joe can declare the export himself with self-service access to update his
Datalab. Shared Gateway and login settings are platform setup. Granting John's
role also requires Keycloak role-mapping permission: Joe can do this if that
permission is delegated to him, or the platform operator can do it for him.
John obtains a token through the configured login application or a service
performing user-token exchange. The service-account examples at the end are
for workspace automation; they are not John's login procedure.

Start with an existing [workspace](create-workspace.md). Check that its storage
credentials can read the source bucket, then configure the endpoint and role
assignments below. S3 clients use the endpoint and an access token.

All `s3_*` export roles are read-only.
For writes, use storage credentials:

- Admins and members of Joe's workspace use that workspace's credentials.
- Admins and members of a different workspace use its credentials when Joe
  grants that workspace access to his bucket.

A bucket grant can be read-only, read-write, or write-only. A read-only grant
does not permit writes. These storage permissions are separate from John's
export role. Manage them through the storage backend or
[Provider Storage](https://provider-storage.versioneer.at/).

## Configure an export

### Enable the endpoint

Set `httpRoute.enableS3: true` in the selected
[EnvironmentConfig](../reference-guides/environmentconfig.md#identity-and-endpoints), with Gateway
browser exposure configured under [Service addresses](installation.md#service-addresses).
The Datalab must declare at least one export, as shown below. With omitted
or empty exports, the provider creates no S3 server or endpoint.

Use a Gateway API controller that supports HTTPRoute header regular
expressions, such as Contour. Add a ReferenceGrant if its certificate Secret
is in another namespace. The
[network policies](https://github.com/versioneer-tech/provider-datalab/blob/main/SECURITY.md#service-policies)
must permit access from the Gateway and access to object storage and IAM.

The S3 endpoint shares the data browser's hostname. With S3 disabled, requests
use the browser service.

### Virtual exports

An export maps a virtual S3 bucket to a storage bucket and prefix. In Joe's
workspace, expose the `s2-l2a/2026/vienna/` prefix from `s-joe-bucket`:

```yaml
apiVersion: versioneer.at/v1
kind: Datalab
metadata:
  name: s-joe
  namespace: workspace
spec:
  users: [joe]
  s3:
    exports:
      vienna:
        source:
          bucket: s-joe-bucket
          prefix: s2-l2a/2026/vienna/
```

Merge the export into the existing Datalab manifest and apply it through the
host API. Check `status.s3.profiles` and wait for the export to report `ready: true`
before connecting a client.

The client reads `s3://vienna/scene.tif`. The gateway retrieves
`s3://s-joe-bucket/s2-l2a/2026/vienna/scene.tif` with the workspace's storage
credentials. The physical prefix does not appear in the client's object key.

`status.s3` publishes the endpoint and each export's role, scope, signing
identifier, virtual bucket, and readiness. It contains no access tokens.
For this export, the role is `s3_vienna` and the optional scope is
`s-joe:s3_vienna`.

Declare at most 20 exports. Names use 3–40 lowercase letters, digits, or
hyphens, start with a letter, and end with a letter or digit. Every export
needs a source, including an export named `all`. An empty prefix selects
the whole source bucket. A non-empty prefix must end in `/`; leading slashes,
empty path segments, and `.` or `..` segments are rejected.

An export source cannot change in place. Use a new export name for another
bucket or prefix. Do not reuse deleted names while old tokens or cached
views can remain.

### Grant John access

With Keycloak role-mapping permission, assign John the role `s3_vienna` under
the client `s-joe`. This gives him read access to that export. It does not
make him a member of Joe's workspace. See [Authentication](authentication.md)
for login and scope configuration.

Before John starts, configure a login application for the
[shared export scope](authentication.md#s3-exports-through-another-login-client),
or a service that performs [user-token exchange](authentication.md#user-token-exchange).
These components run separately from Provider Datalab. Give John the application's
address and instructions for obtaining his access token.

<a id="read-an-export"></a>

## Read a shared export as John

Use the login application or exchange service configured under
[Grant John access](#grant-john-access) to obtain John's token.

This endpoint authorizes reads with the access token. The access key ID and
secret access key are public signing identifiers, not backend credentials.
Both are `s-joe.s3.vienna`; the session token carries John's access token.

Use these settings in an S3 client:

| Setting | Value in this example |
| --- | --- |
| Endpoint | `https://s-joe.lab.acme.com` |
| Access key ID | `s-joe.s3.vienna` |
| Secret access key | `s-joe.s3.vienna` |
| Session token | Keycloak access token with the export role |

The access token must contain
the Datalab in `aud` and `s3_vienna` under
`resource_access.s-joe.roles`. Choose the scope for the token's login flow:

- For a request authenticated by Datalab client `s-joe`, use `s-joe:s3_vienna`.
  This applies to its direct login, service account, and user-token exchange.
- For a separate login client with the shared export scope configured, use
  `openid s3_exports`. See [Read as John](#read-as-john).

The endpoint supports list, HEAD, GET, and byte-range GET
requests. Writes and presigned S3 URLs are rejected, even when the data
browser permits writes. packageR download and share links use the browser route.

The token permits only exports whose roles it contains. After access is
revoked, an issued token can still work until it expires; see
[login lifetime](authentication.md#login-lifetime).

Use Bash with Python 3 and the AWS CLI. Replace the example DNS names with
the published endpoint and issuer. Set the export's public signing values
and endpoint:

```bash
export AWS_ACCESS_KEY_ID=s-joe.s3.vienna
export AWS_SECRET_ACCESS_KEY=s-joe.s3.vienna
export AWS_ENDPOINT_URL=https://s-joe.lab.acme.com
export AWS_DEFAULT_REGION=eu-central-1
export AWS_PROFILE=s-joe
aws configure set s3.addressing_style path --profile s-joe
```

### Read as John

Use the login application configured for the
[shared export scope](authentication.md#s3-exports-through-another-login-client).
Sign in as John and request `openid s3_exports`. A platform service can instead use
[token exchange](authentication.md#user-token-exchange) with John's user token
and scope `s-joe:s3_vienna`. John receives the resulting access token; Joe's
client secret stays with the platform service.

Paste that access token at the prompt, then list the export:

```bash
AWS_SESSION_TOKEN="$(python3 -c 'import getpass; print(getpass.getpass("Access token: "))')"
export AWS_SESSION_TOKEN
aws s3 ls s3://vienna/
```

Read a known object, such as `scene.tif`, to check the data path:

```bash
aws s3 cp s3://vienna/scene.tif ./scene.tif
```

Use an object that exists under the declared source prefix. The downloaded
file must match the source. A plain HTTPS asset link does not supply the S3
signature or access token; a catalogue or processing service must arrange
those when it reads a protected export. Use a
[public share](usage_concepts.md#sharing-data-with-the-world) for anonymous downloads.

Obtain a new token from the same application or service after expiry. The
service-account helpers below are for Joe's workspace credentials.

## Automate workspace access with a service account

These commands authenticate the Datalab service account with its client secret.
They do not represent John. The helper selects an export scope and returns
credentials for the AWS CLI.

### Manual token retrieval

Joe runs these Bash commands with his workspace's service account and the
[credential helper](https://github.com/versioneer-tech/provider-datalab/blob/main/tests/s3/s3-credentials.py)
from the repository root. The helper uses the workspace's OAuth client
secret to obtain read-only export tokens. At the prompt, enter `clientSecret`
from the Secret listed in the Datalab's `status.oauth2[].secretRef`.

```bash
CLIENT_SECRET="$(python3 -c 'import getpass; print(getpass.getpass("CLIENT_SECRET: "))')"
export CLIENT_SECRET

credentials="$(python3 tests/s3/s3-credentials.py \
  --tenant s-joe --export vienna \
  --issuer https://identity.acme.com/realms/acme)"
AWS_SESSION_TOKEN="$(printf '%s' "$credentials" | \
  python3 -c 'import json, sys; print(json.load(sys.stdin)["SessionToken"])')"
export AWS_SESSION_TOKEN
unset credentials

aws s3 ls s3://vienna/
```

Repeat token retrieval after expiry, or use automatic renewal.

### Automatic token renewal with credential_process

Keep `CLIENT_SECRET` from the preceding example available to the AWS CLI or
SDK. Clear manual AWS settings, then configure the credential process:

```bash
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
unset AWS_PROFILE AWS_ENDPOINT_URL
unset AWS_DEFAULT_REGION AWS_REGION

export AWS_PROFILE=s-joe
aws configure set region eu-central-1 --profile s-joe
aws configure set endpoint_url https://s-joe.lab.acme.com --profile s-joe
aws configure set s3.addressing_style path --profile s-joe
aws configure set credential_process \
  "python3 \"$PWD/tests/s3/s3-credentials.py\" --tenant s-joe --export vienna --issuer https://identity.acme.com/realms/acme" \
  --profile s-joe

aws s3 ls s3://vienna/
```

The CLI obtains a new token when needed, using the helper's `Expiration`
value. If you move the repository, update the helper's path in the profile.
