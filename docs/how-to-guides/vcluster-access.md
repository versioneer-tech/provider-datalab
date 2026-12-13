# Access a virtual cluster

You need a connection profile and a supported authentication method. The
profile supplies the API endpoint, CA settings, and credential helper. Your
token supplies the identity and roles used for authorization. Choose one
method below and follow its steps. Start with a ready
[virtual cluster](vcluster.md); this guide downloads its generated connection
files and uses them to connect.

<a id="api-access"></a>

The virtual API for `vc0` is:

```text
https://s-joe.lab.acme.com/.vc0
```

The Gateway removes `/.vc0` and forwards to that instance with backend TLS
validation. Workload Ingress and Gateway synchronization is disabled; use
Kubernetes port forwarding to reach a workload Service.

Choose the access method that matches your caller:

| Caller | Method |
| --- | --- |
| A person using kubectl | [Device login](#human-access); the helper can refresh the login. |
| A person receiving limited access from another service | [Delegated access](#delegated-access) with a short-lived token file. |
| An automated workload | [Machine access](#machine-access) with an explicitly assigned instance role. |

## Roles and profiles

The API validates issuer, Datalab audience, signature, expiry, and configured
roles under `resource_access.<datalab>.roles`. Kubernetes RBAC controls which
operations those roles permit.

| Caller | Virtual API access |
| --- | --- |
| A user in `spec.users` | Every configured profile and each instance's built-in cluster-admin profile |
| A Datalab administrator | Every configured profile and each instance's built-in cluster-admin profile |
| The Datalab service account | Every configured profile and each instance's built-in cluster-admin profile; request its scope |
| An identity with an assigned `vclusters_<instance>_<group>` role | The group's configured namespace and Kubernetes role |

`groups` defines additional profiles with `view`, `edit`, or `admin` access.
The provider grants their client roles to both Datalab groups and the service account. Optional
OAuth scopes select which assigned roles appear in Datalab client tokens.
Roles are specific to an instance. See [token exchange](authentication.md#user-token-exchange)
for a token limited to one selected profile.

A separately named profile can use `namespace: "*"` and `role: cluster-admin`.
It grants cluster-wide access to all Datalab members. The reserved built-in
`cluster-admin` profile is also granted to both groups and the service account.

A downloaded profile selects the endpoint and default namespace. It neither
grants access nor reduces permissions already present in the caller's token.
The `cluster-admin` profile cannot elevate a namespace caller, and a namespace
profile cannot restrict a caller who already has the admin role.

The API requires an instance role. Assigning `ws_admin` alone does not grant
virtual API access.

## Download a profile

Resolve its Secret reference from `status.connections`; do not construct the
name. Each profile Secret contains `kubeconfig`, the Datalab client's public
`client-id`, and `issuer-url`. Public CA certificates can be included. It
contains no client secret, token, private key, or client certificate. The
provider keeps the recovery kubeconfig private.

Connection names use `vclusters.<instance>.<group>`. Profile Secrets use
`<datalab>.vclusters.<instance>.<group>.connection`; long names are shortened
with a hash. These are connection and Secret names; roles in tokens use
`vclusters_<instance>_<group>`.

`ready: true` reports runtime, routing, identity, and RBAC readiness. The
kubeconfig includes a Python 3 credential helper; no separate installation
is needed. Additional profiles read a caller token file. The built-in
`cluster-admin` profile can also log in a user through the device flow.
Caller roles determine access in both cases.

The following cases use Datalab `s-joe`, instance `vc0`, and the additional
`namespace-demo` profile from the [configuration example](vcluster.md). Use Bash with `kubectl`,
`jq`, `base64`, and Python 3 installed. Set the host context used to read
Datalab metadata and download Secrets:

```bash
set -euo pipefail
umask 077
host_context=your-host-context
```

Replace `your-host-context` with a host context that permits reading the
Datalab and the Secrets needed by your selected method. Download commands use
that context explicitly. Commands with `--kubeconfig` connect to the virtual
cluster.

If you are preparing access for Joe and he has no host access, run the download
steps yourself. Transfer the files listed below through your platform's
credential process. Joe then runs the local steps with those files and his
own login or delegated token; he needs no host credentials.

| Case | Local kubeconfig file | Credential supplied by the caller |
| --- | --- | --- |
| Human device login | `s-joe-vc0.kubeconfig` | Datalab OAuth client secret; browser login identifies the user |
| Delegated access | `s-joe-vc0-namespace-demo.kubeconfig` | An exchanged user access token for the selected profile |

The download commands require a ready profile and resolve its Secret from status.

## Human access

Interactive login uses the helper in the built-in `cluster-admin` profile.
It signs in as your Keycloak user; the token must contain the selected role.
Additional downloaded profiles accept a supplied token file and cannot start
device login. Step 4 selects an assigned namespace role through device login.

Your Keycloak user needs the realm `offline_access` role, and the realm must
permit [offline sessions](#human-login-lifetime). Check this before signing in.

### 1. Download the profile with device login

Select the built-in `cluster-admin` profile. Its helper supports device login
even when your user has only an additional namespace role.

```bash
read -r profile_namespace profile_secret < <(
  kubectl --context "${host_context}" -n workspace get datalab s-joe -o json | \
    jq -er '.status.connections[] |
      select(.type == "vcluster" and .instance == "vc0" and
             .group == "cluster-admin" and .ready == true) |
      .secretRef | [.namespace, .name] | @tsv'
)
kubectl --context "${host_context}" -n "${profile_namespace}" \
  get secret "${profile_secret}" -o jsonpath='{.data.kubeconfig}' | \
  base64 --decode > s-joe-vc0.kubeconfig
```

### 2. Download the OAuth client secret

The client secret authenticates the OAuth client during device login. It can
also request service-account tokens for every configured profile, including
cluster administration. Supply it only through the platform's credential
process. A delegated caller receives a profile and selected access token instead.

Resolve the ready client credential reference from `status.oauth2`. Save
only its decoded client secret value in a private file. The helper does not
read a Secret YAML document.

```bash
unset DATALAB_ACCESS_TOKEN_FILE
mkdir -p "$HOME/.config/datalab"
chmod 700 "$HOME/.config/datalab"
export DATALAB_CLIENT_SECRET_FILE="$HOME/.config/datalab/s-joe-client-secret"
read -r oauth_namespace oauth_secret < <(
  kubectl --context "${host_context}" -n workspace get datalab s-joe -o json | \
    jq -er '.status.oauth2[] |
      select(.type == "client" and .ready == true) |
      .secretRef | [.namespace, .name] | @tsv'
)
kubectl --context "${host_context}" -n "${oauth_namespace}" \
  get secret "${oauth_secret}" -o json | \
  jq -er '.data.clientSecret // .data.client_secret' | \
  base64 --decode > "$DATALAB_CLIENT_SECRET_FILE"
chmod 600 "$DATALAB_CLIENT_SECRET_FILE"
```

You can instead obtain that value through the platform's credential process.
If `DATALAB_CLIENT_SECRET_FILE` is unset, the helper uses a saved client secret
or asks for it in an interactive terminal without showing the input. It saves
a prompted secret after successful authentication. See [local credential storage](#login-lifetime-and-local-credential-storage)
to disable this storage. A valid cached access token needs no secret.

### 3. Start kubectl and approve the device login

For a user with `vclusters_vc0_cluster-admin`, run:

```bash
kubectl --kubeconfig ./s-joe-vc0.kubeconfig get namespaces
kubectl --kubeconfig ./s-joe-vc0.kubeconfig auth can-i '*' '*' --all-namespaces
```

On the first command, the helper prints a verification URL and a user code.
Open the URL in a browser, enter the code, and sign in as your Keycloak user.
The browser can run on another device. After approval, kubectl continues.
The authorization check returns `yes` for a user whose token contains the
built-in administrator role and whose binding is ready.

The downloaded administrator profile explicitly requests
`openid offline_access s-joe:vclusters_vc0_cluster-admin`. Its token contains
only that profile role. It does not select human workspace roles, `ws_api`,
other instances, or namespace profiles.

### 4. Select another assigned user role

To use a namespace role through device login, replace the permission scope
in a local copy of the administrator profile:

```bash
kubectl --kubeconfig ./s-joe-vc0.kubeconfig config view --raw -o json | \
  jq '.users[].user.exec.args |= map(
    if . == "s-joe:vclusters_vc0_cluster-admin"
    then "s-joe:vclusters_vc0_namespace-demo" else . end
  )' > s-joe-vc0-human.kubeconfig
kubectl --kubeconfig ./s-joe-vc0-human.kubeconfig -n demo get pods
kubectl --kubeconfig ./s-joe-vc0-human.kubeconfig -n demo auth can-i create deployments
```

JSON is also a valid kubeconfig format. This copy keeps the embedded helper,
endpoint, and CA settings. Add another `--scope` pair only when you need an
additional assigned role. A namespace-only request omits cluster-admin even
when your user holds that wider role.

Later commands reuse cached login and refresh tokens. New device approval
is required when the local login or Keycloak offline session expires. See
[Login lifetime and local credential storage](#login-lifetime-and-local-credential-storage)
for cache controls, forced login, and issuer CA settings.

## Delegated access

This case uses an access token issued for a human user and passed to another
caller. The recipient needs the selected kubeconfig and token, with no client
secret or browser login.

### 1. Obtain a token for the selected profile

The user or platform service follows the
[token exchange request](authentication.md#user-token-exchange), using the user's
access token as `subject_token`. Select scope `s-joe:vclusters_vc0_namespace-demo`
and audience `s-joe` for this example.

The OAuth scope is `s-joe:vclusters_vc0_namespace-demo`; the corresponding
Keycloak client role is `vclusters_vc0_namespace-demo`. Exchange can select
only a role the user holds. Before passing on the result, the issuing service
must check that `resource_access.s-joe.roles` contains that role and omits
administrator and unrelated profile roles. `ws_api` appears only if its own
scope was also requested.
The token keeps the human user's subject. Selecting a kubeconfig alone does
not restrict a token with wider permissions.

Give the recipient the returned JWT access token through a private file.
Keep the client secret, original user token, and refresh token with the user
or service that performs exchange. An ID token cannot replace this access
token.

### 2. Download the selected profile

Using the host context from the download setup, select `namespace-demo`:

```bash
read -r profile_namespace profile_secret < <(
  kubectl --context "${host_context}" -n workspace get datalab s-joe -o json | \
    jq -er '.status.connections[] |
      select(.type == "vcluster" and .instance == "vc0" and
             .group == "namespace-demo" and .ready == true) |
      .secretRef | [.namespace, .name] | @tsv'
)
kubectl --context "${host_context}" -n "${profile_namespace}" \
  get secret "${profile_secret}" -o jsonpath='{.data.kubeconfig}' | \
  base64 --decode > s-joe-vc0-namespace-demo.kubeconfig
```

When preparing delegated access, give the recipient this generated profile
with the exchanged token. The profile uses `--token-only`: it cannot start
device login or make refresh requests.

### 3. Set the token file and run kubectl

Save the received access token as
`~/.config/datalab/s-joe-vc0-namespace-demo.token`. The file must contain only
the JWT, without a JSON wrapper or `Bearer ` prefix. Then run: <!-- markdownlint-disable-line MD038 -->

```bash
unset DATALAB_CLIENT_SECRET_FILE
export DATALAB_ACCESS_TOKEN_FILE="$HOME/.config/datalab/s-joe-vc0-namespace-demo.token"
chmod 600 "$DATALAB_ACCESS_TOKEN_FILE"
kubectl --kubeconfig ./s-joe-vc0-namespace-demo.kubeconfig -n demo get pods
kubectl --kubeconfig ./s-joe-vc0-namespace-demo.kubeconfig -n demo \
  auth can-i create deployments
kubectl --kubeconfig ./s-joe-vc0-namespace-demo.kubeconfig \
  auth can-i create namespaces
```

The example `edit` profile permits Deployment creation in `demo`; namespace
creation is denied. `DATALAB_ACCESS_TOKEN_FILE` contains a file path, not the
token value. The helper reads that file and returns the token to kubectl.
It makes no login or refresh request and does not use the device-login cache.

### Delegated token lifetime

The token's `exp` claim gives its expiry; the exchange response's `expires_in`
gives its remaining lifetime when issued. The helper uses `exp` for
`ExecCredential.expirationTimestamp`. When the token expires, obtain a new
exchange result and replace the token file. The recipient has no refresh token.

For a long-running agent, a trusted user or service must obtain replacements
and update the file. The agent needs only the selected profile and access
token. The token-only helper does not read the login or client-secret caches.
Keep those caches private to the user who performs login.

Issued tokens can retain access after role removal or logout. See
[Token revocation](https://github.com/versioneer-tech/provider-datalab/blob/main/SECURITY.md#token-revocation)
for the controls and their limits.

## Machine access

The provider grants every configured vcluster profile, including built-in
cluster-admin, to the existing Datalab service account. Do not add this account
to a human group. Request the exact profile scope with client credentials;
unscoped machine tokens contain no workspace permission roles. Obtain the
token before using the downloaded profile. Client credentials represent the
service account and do not preserve a human user's identity.

Obtain the Datalab client secret from the source in `status.oauth2` through
the platform's credential tools. The source Secret is
`<datalab>-oauth-client`. Use it to authenticate a token request with these parameters:

```text
grant_type=client_credentials
client_id=s-joe
scope=s-joe:vclusters_vc0_namespace-demo
```

Save the returned access token in a private file and use
`DATALAB_ACCESS_TOKEN_FILE` as shown above. Additional profiles accept only an
access token file. The built-in `cluster-admin` helper uses a client secret for
user device login. Request machine tokens separately as shown above.

## Login lifetime and local credential storage

The helper saves the access token, offline refresh token, and the local
login deadline in:

```text
~/.cache/datalab/oidc/<hash>.json
```

It uses `$XDG_CACHE_HOME/datalab/oidc` when `XDG_CACHE_HOME` is set. Set
`DATALAB_TOKEN_CACHE_DIR` to select another private directory. The directory
has mode `0700`; token files have mode `0600`. The hash separates issuer,
client ID, and scopes. Different scopes can require a separate device login.
Token files contain no client secret.

A prompted client secret is saved separately under `client-secrets/`, with the
same private directory and file modes. It is reused for the same issuer and
client ID, including refresh without a terminal. An explicit secret file or
`--client-secret-env` takes priority and is never copied into this cache.
Add `--no-store-client-secret` to the helper's arguments to disable reading and
saving cached client secrets. It does not remove a previously saved secret.

Later kubectl commands reuse a valid token without a browser prompt. Near
expiry, the helper requests a new token with the cached offline refresh token
and the client secret. It saves the updated token response, including any
replacement refresh token. Refresh keeps the user's current assigned
permissions within the login's requested scopes. If Keycloak rejects the
refresh token with
`invalid_grant`, it starts device login again. There is no background refresh
while kubectl is idle. If you use an explicit secret source, supply that source
again in a new shell when refresh or login is needed.

To sign in as another user, run the standalone helper from this repository:

```bash
python3 scripts/vcluster-credentials.py \
  --issuer https://identity.acme.com/realms/acme --client-id s-joe \
  --scope s-joe:vclusters_vc0_cluster-admin \
  --force-login >/dev/null
```

Use the same issuer, client ID, scopes, cache directory, and secret source as
the downloaded profile. Add the same `--scope` pairs for the modified profile.
For a private issuer CA, add `--issuer-ca /path/to/issuer-ca.pem`. Generated
device-login profiles already contain the configured issuer CA.

### Human login lifetime

CLI device login requests offline access by default. Access tokens stay
short-lived; the CLI obtains replacements without another device prompt while
the offline session remains valid. Refresh does not extend the local login
deadline.

| Limit | Default or setting | Effect on kubectl |
| --- | --- | --- |
| Access token | Realm or client Access Token Lifespan | The helper refreshes it when needed. |
| CLI cached login | 30 days after device approval | The helper starts device login again after this deadline. |
| Client offline idle timeout | Provider sets 30 days | The session can expire if no refresh occurs within this period. |
| Client offline maximum | Provider sets 30 days | Keycloak applies this limit when the realm enables Offline Session Max Limited. |
| Realm offline limits and revocation | Platform settings | Shorter realm limits or revoked offline access can end the login sooner. |

The realm must permit `offline_access`, and the user must have the standard
realm `offline_access` role. Provider Datalab adds the built-in offline scope
to the client's optional scopes. Keycloak normally grants its role through
the realm's default roles. Ordinary SSO Session Idle/Max limits do not govern
an offline session. Check **Realm settings > Sessions** and
**Clients > s-joe > Advanced** for the deployed offline limits. The device
code has a separate approval timeout.

See [Keycloak offline access](https://www.keycloak.org/docs/latest/server_admin/index.html#_offline-access)
and [login lifetime](authentication.md#login-lifetime).
