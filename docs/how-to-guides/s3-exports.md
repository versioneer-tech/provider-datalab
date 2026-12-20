# S3 exports

John needs to read imagery from Joe's workspace without receiving its storage
credentials. Joe declares a read-only export named `vienna`, backed by a selected
bucket and prefix. John can use an HTTP share, a STAC catalog, or an S3
client. Private access requires the export's role.

Joe can declare the export himself with self-service access to update his
Datalab. Shared Gateway and login settings are platform setup. Granting John's
role also requires Keycloak role-mapping permission: Joe can do this if that
permission is delegated to him, or the platform operator can do it for him.
John opens the HTTP share and signs in, or obtains an access token for API and
S3 requests. The service-account examples at the end are for workspace automation.

Start with an existing [workspace](create-workspace.md). Check that its storage
credentials can read the source bucket, then configure the endpoint and role
assignments below. Each entry in `spec.s3.exports` declares the same source
and visibility for HTTP and optional S3 access. Recipients need no workspace
membership.

All `s3_*` export roles are read-only.
For writes, use storage credentials:

- Admins and members of Joe's workspace use that workspace's credentials.
- Admins and members of a different workspace use its credentials when Joe
  grants that workspace access to his bucket.

A bucket grant can be read-only, read-write, or write-only. These storage
permissions are separate from John's export role. Manage them through the storage backend or
[Provider Storage](https://provider-storage.versioneer.at/).

## Configure an export

HTTP access requires packageR and a permanent
[data browser address](installation.md#service-addresses) through Ingress or
Gateway routing. HTTP shares do not require `httpRoute.enableS3`. For S3 clients,
also [enable the S3 endpoint](#enable-the-endpoint).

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
        catalogName: catalog.parquet
        source:
          bucket: s-joe-bucket
          prefix: s2-l2a/2026/vienna/
```

Merge the export into the existing Datalab manifest and apply it through the
host API.

Joe uploads the image from [his first workload](../tutorials/first-workload.md)
to `s3://s-joe-bucket/s2-l2a/2026/vienna/vienna-rgb.tif`.
John reads `s3://vienna/vienna-rgb.tif`. The gateway adds the physical prefix
and uses the workspace's storage credentials to retrieve the image.

Set optional `catalogName` to the relative path of a Parquet catalog inside the
export source, such as `catalog.parquet` or `catalogs/imagery.parquet`. Omit it
or leave it empty for a file share without a STAC catalog endpoint.

Declare at most 20 exports. Names use 3–40 lowercase letters, digits, or
hyphens, start with a letter, and end with a letter or digit. Every export
needs a source, including an export named `all`. An empty prefix selects
the whole source bucket. A non-empty prefix must end in `/`; leading slashes,
empty path segments, and `.` or `..` segments are rejected.
Names reserved for application routes are rejected: `api`, `oauth2`, `static`,
`health`, `metrics`, `ping`, `ready`, `login`, `share`, `shares`, `files`, and
`settings`. Different names can select the same bucket and prefix.

An export source cannot change in place. Use a new export name for another
bucket or prefix. Do not reuse deleted names while old tokens or cached
views can remain.

### Public and protected shares

Exports are private by default. Set `public: true` on an export to permit
anonymous HTTP reads and unsigned S3 reads. Public exports need no Keycloak
role or signing identifier. For an anonymous share, merge this entry into
the existing Datalab manifest and apply it through the host API:

```yaml
spec:
  s3:
    exports:
      public:
        public: true
        source:
          bucket: s-joe-bucket
          prefix: public/
```

This example shares every object under `s3://s-joe-bucket/public/`. A catalog does
not restrict which files can be read. Keep private files outside all public
export sources. Different export names can select the same source; each name
has its own visibility and, when private, its own role.

### Check export status

Check `status.exports` on the Datalab:

```bash
kubectl get datalab s-joe -n workspace -o jsonpath='{.status.exports}'
```

Select the entry by `name` and wait for `http.ready: true` for HTTP access
or `s3.ready: true` for S3 access. The export reports `ready: true` when HTTP
and, if enabled, S3 are ready.

| Field | Use |
| --- | --- |
| `http.shareUrl` | File browser for this export. |
| `http.catalogUrl` | STAC Collection endpoint, present only when `catalogName` is non-empty. |
| `http.ready` | Current HTTP configuration, routing, workload, and required identity resources are ready. |
| `s3.endpointUrl`, `s3.bucket`, `s3.region` | S3 endpoint, virtual bucket, and optional region. |
| `s3.signingId` | Public signing value for private S3 exports; use it as both the access key ID and secret access key. |
| `s3.ready` | Current S3 configuration, routing, workload, and required identity resources are ready. |
| `ready` | HTTP is ready and, when enabled, S3 is also ready. |

HTTP fields are absent when packageR or permanent routing is disabled.
Status contains no access tokens or auth policy. For the private `vienna`
export, the role is `s3_vienna` and the optional scope is `s-joe:s3_vienna`.
Readiness does not check the source data, catalog contents, or the recipient's
permissions. For STAC access, place a valid Parquet catalog at the configured
`catalogName` path inside the export source. See packageR's [catalog format](https://github.com/versioneer-tech/package-r/blob/main/docs/how-to-guides/share-and-preview-data.md#publish-a-stac-compatible-parquet-catalog).

### Grant John access

With Keycloak role-mapping permission, assign John the role `s3_vienna` under
the client `s-joe`. This gives him read access to that export. It does not
make him a member of Joe's workspace. See [Authentication](authentication.md)
for login and scope configuration.

For browser access, John signs in through the share's generated login page.
For API or S3 access, configure a login application for the
[shared export scope](authentication.md#s3-exports-through-another-login-client),
or a service that performs [user-token exchange](authentication.md#user-token-exchange).
These components run separately from Provider Datalab. Give John the application's
address and instructions for obtaining his access token.

## Read an export over HTTP

### Read a public share

Send the recipient the published `http.shareUrl`. For the example above,
`https://s-joe.lab.acme.com/share/public/` lists the shared files without sign-in.
Check it in a browser where you are not signed in. Download a known file and
confirm that it matches the uploaded source. For STAC access, also set
`catalogName: catalog.parquet` on the `public` export and place a valid catalog
at the source root. Then read the STAC Collection:

```bash
curl --fail https://s-joe.lab.acme.com/api/public/catalog/public
```

Replace the example hostname with the published address. Follow the Collection's
`item` links to read STAC Items and their asset links to download files.
When external S3 is enabled, assets also have S3 alternate locations; use
[unsigned S3 requests](#read-a-public-export) for public exports.

### Read a protected share

For Joe's private `vienna` export, [grant John access](#grant-john-access),
then open its `http.shareUrl`. Follow the generated identity sign-in page;
no separate token application is needed for browser access. An existing login
is reused. The browser session requires `s3_vienna`. Export sessions
expire after five minutes. Open the share URL again to renew the session.

Workspace members receive private-export roles automatically. External
recipients need a separate role grant. API tokens must select the role and
contain the Datalab audience, regardless of workspace membership.

For API requests, obtain a token through the configured login application or
exchange service. It must contain audience `s-joe` and role `s3_vienna` under
`resource_access.s-joe.roles`. Send `Authorization: Bearer <access_token>` on
each catalog and asset request. Without a token or valid export session, API
requests return 401. Opening a protected share, catalog, or direct download in
a browser starts login and returns to the complete original path and query
string, including `?presign&followRedirect`. Browser navigation is identified
by `Sec-Fetch-Mode: navigate`, or HTML acceptance when Fetch Metadata is absent.
Requests with explicit authentication credentials do not start login.
Use Bash, Python 3, and curl to read the private Collection:

```bash
EXPORT_TOKEN="$(python3 -c 'import getpass; print(getpass.getpass("Access token: "))')"
curl --fail --header "Authorization: Bearer ${EXPORT_TOKEN}" \
  https://s-joe.lab.acme.com/api/public/catalog/vienna
unset EXPORT_TOKEN
```

The HTTP asset endpoint redirects to a temporary object-storage URL after
authorization. The recipient must be able to reach that endpoint. Send the
bearer token only to the Datalab endpoint; the storage URL supplies its own
authorization. Protecting or removing a share affects new requests after
reconciliation. Previously issued storage URLs can remain usable for up to
seven days, subject to backend credential expiry. See the
[security policy](https://github.com/versioneer-tech/provider-datalab/blob/main/SECURITY.md#service-policies)
for enforcement delays and token expiry limits.

### Use STAC access metadata

Private STAC documents describe bearer authorization and OIDC token sources in
`auth:schemes`. `datalab-identity` gives the Datalab client ID, discovery URL,
and scope `openid s-joe:s3_vienna` for this example. When the platform sets
[`iam.exportLoginClientId`](../reference-guides/environmentconfig.md#identity-and-endpoints),
`platform-identity` describes the existing separate login client with scope
`openid s3_exports`. Clients must support the configured login flow.

When S3 is enabled, metadata also describes the export's S3 endpoint and
alternate asset locations. A private export uses the public signing values
and the caller's access token as the S3 session token. Follow
[S3 client access](#read-an-export) for client settings.
These descriptions contain no client secrets or access tokens and do not
grant permissions or configure a login client.

## Read an export with an S3 client

### Enable the endpoint

Set `httpRoute.enableS3: true` in the selected
[EnvironmentConfig](../reference-guides/environmentconfig.md#identity-and-endpoints), with Gateway
browser exposure configured under [Service addresses](installation.md#service-addresses).
The Datalab must declare at least one [export](#virtual-exports). With omitted
or empty exports, the provider creates no S3 server or endpoint. HTTP shares
remain available when external S3 is disabled.

Use a Gateway API controller that supports HTTPRoute header regular
expressions, such as Contour. Add a ReferenceGrant if its certificate Secret
is in another namespace. The
[network policies](../reference-guides/environmentconfig.md#service-policies)
must permit access from the Gateway and access to object storage and IAM.

The S3 endpoint shares the data browser's hostname. With S3 disabled, requests
use the browser service.

### Read a public export

Use the export's `s3.endpointUrl` and `s3.bucket` for unsigned requests:

```bash
aws --endpoint-url https://s-joe.lab.acme.com --region eu-central-1 \
  --no-sign-request s3 ls s3://public/
```

<a id="read-an-export"></a>

### Read a shared export as John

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

#### Read as John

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

Download Joe's image to an empty directory to check the data path.

```bash
aws s3 cp s3://vienna/vienna-rgb.tif ./vienna-rgb.tif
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
