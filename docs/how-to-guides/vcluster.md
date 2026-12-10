# Use a Datalab virtual cluster

Start with an existing [workspace](create-workspace.md). Ask the operator to
complete the [platform settings](#platform-settings), including Gateway and
storage setup. The examples use Datalab `s-joe`, instance `vc0`, and domain
`lab.acme.com`; replace them with your platform's values.

Declare each virtual Kubernetes cluster under `spec.vclusters`. Merge this
request into the existing Datalab manifest and apply it through the host API:

```yaml
apiVersion: versioneer.at/v1
kind: Datalab
metadata:
  name: s-joe
  namespace: workspace
spec:
  users: [joe]
  vclusters:
    vc0:
      storage: 5Gi
      groups:
      - name: namespace-demo
        namespace: demo
        role: edit
```

Each entry creates one control plane in the Datalab-named service namespace. Add
`vc1` alongside `vc0` to create another cluster. An empty map creates none.

Use one Datalab per team and add virtual clusters as needed. Configure
explicit service Secret bindings for application namespaces. See
[connection bindings](connections.md#bind-a-connection).

Application owners install controllers and CRDs through the virtual API with
virtual cluster administration credentials. See [Volumes](volumes.md)
to bind Datalab-owned host storage into a virtual namespace.

## API access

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

### Roles and profiles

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

### Download a profile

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
`namespace-demo` profile from the example above. Use Bash with `kubectl`,
`jq`, `base64`, and Python 3 installed. Set the host context used to read
Datalab metadata and download Secrets:

```bash
set -euo pipefail
umask 077
host_context=your-host-context
```

Replace `your-host-context` with the platform context. Download commands use
that context explicitly. Commands with `--kubeconfig` connect to the virtual
cluster. If you cannot read the host Datalab or its Secrets, obtain the files
from the platform operator and continue with the local steps.

| Case | Local kubeconfig file | Credential supplied by the caller |
| --- | --- | --- |
| Human device login | `s-joe-vc0.kubeconfig` | Datalab OAuth client secret; browser login identifies the user |
| Delegated access | `s-joe-vc0-namespace-demo.kubeconfig` | An exchanged user access token for the selected profile |

The download commands require a ready profile and resolve its Secret from status.

### Human access

This case logs in as your Keycloak user. The client secret authenticates
the Datalab client; your user identity and assigned roles control API access.

#### 1. Download the profile with device login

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

#### 2. Download the OAuth client secret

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
a prompted secret after successful authentication. See [Reuse the login](#5-reuse-the-login)
to disable this storage. A valid cached access token needs no secret.

#### 3. Start kubectl and approve the device login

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

#### 4. Select another assigned user role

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

#### 5. Reuse the login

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

#### Human login lifetime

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

### Delegated access

This case uses an access token issued for a human user and passed to another
caller. The recipient needs the selected kubeconfig and token, with no client
secret or browser login.

#### 1. Obtain a token for the selected profile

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

#### 2. Download the selected profile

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

The platform operator can supply this file if the recipient has no host
access. The profile uses `--token-only`: it cannot start device login or make
refresh requests.

#### 3. Set the token file and run kubectl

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

#### Delegated token lifetime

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

### Machine access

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

## Secret bindings

Use [connection bindings](connections.md#bind-a-connection) to copy selected
service or custom credentials into a virtual namespace.

## Volume bindings

Use `spec.vclusters.<instance>.volumeBindings` to mount a named Datalab volume
from a virtual workload. The provider creates the target virtual namespace and
PVC; applications mount that PVC through the virtual API. See
[Bind to a virtual cluster](volumes.md#bind-to-a-virtual-cluster) for the XR and Pod example.

The host PVC and its backups remain when the virtual PVC, binding, or cluster
is removed, while its `spec.volumes` entry remains. Application-owned PVCs created
directly through the virtual API keep their own lifecycle and backup requirements.

## Platform settings

The platform operator merges these values into the Datalab's EnvironmentConfig.
Disable `ingress.enabled` if it is already enabled; public services use one
exposure method at a time:

```yaml
data:
  iam:
    issuerURL: https://identity.acme.com/realms/acme
  ingress:
    domain: lab.acme.com
  httpRoute:
    enabled: true
    parentName: default
    parentNamespace: contour
    sectionName: workspaces-https
    httpSectionName: workspaces-http
  vcluster:
    storage: 5Gi
  volumes:
    storageClasses:
      allowed: [sbs-default]
      default: sbs-default
```

For a private issuer CA, set `vcluster.issuerCA`. An optional HTTPS
`vcluster.discoveryURL` can provide separate discovery routing with the same
issuer. For a private Gateway CA, set `ingress.certificateAuthority`.

### Host requirements

Apply `dependencies/rbac.yaml`. It grants Job permissions to the Kubernetes
provider and Pod and Job read access to Crossplane. The host must serve
`ValidatingAdmissionPolicy` and `ValidatingAdmissionPolicyBinding` in
`admissionregistration.k8s.io/v1`. Volume bindings also require Kubernetes 1.36
or later, serving `MutatingAdmissionPolicy` and `MutatingAdmissionPolicyBinding`
in the same API version. See the
[Kubernetes policy reference](https://kubernetes.io/docs/reference/access-authn-authz/mutating-admission-policy/).
The Gateway must support HTTPRoute prefix
rewriting, BackendTLSPolicy, and Kubernetes streaming requests.
`vcluster.backendTLS.apiVersion` defaults to
`gateway.networking.k8s.io/v1`; set it to the version served by your platform.

Set `network.serviceCIDR` and `network.podCIDRs` to the host ranges. Virtual
workloads follow the environment's network policy. Managed databases in the
same runtime namespace are reachable through their generated connection
endpoints. Cross-namespace backends need an approved `network.internalEgress`
rule. Virtual clusters share the host namespace and node kernel; their RBAC
boundaries apply to their virtual APIs.

### Storage and control-plane resources

The `vcluster` EnvironmentConfig section supplies defaults for all declared
instances. `spec.vclusters.<name>.storage` overrides the control-plane PVC size.
`vcluster.storageClassName` selects its class from `volumes.storageClasses.allowed`.
If omitted, it uses the named-volume default class. The allowed classes are
also exposed to virtual workloads. A host admission policy enforces this list
for each syncer.
Control-plane, workload, database, and volume PVCs share the
`overallQuota.storage` limit. All Pod CPU and memory requests and limits
count against the same [host namespace quota](installation.md#resource-quotas-and-container-defaults),
across every virtual namespace and cluster in the Datalab.

Set `vcluster.resources.requests` and `vcluster.resources.limits` in the
EnvironmentConfig to change control-plane resources. Both the native vCluster
configuration and the host StatefulSet use these values. Each supplied field
overrides its [resource default](installation.md#storage-and-managed-stores).

### Placement and hibernation

Set Pod placement in the Datalab's EnvironmentConfig. Selectors and tolerations
are empty by default. This example keeps control planes and cleanup Jobs on
general nodes and sends all synced workloads to a separate worker pool:

```yaml
apiVersion: apiextensions.crossplane.io/v1beta1
kind: EnvironmentConfig
metadata:
  name: datalab-custom
  labels:
    datalabs.versioneer.at/name: datalab-custom
data:
  vcluster:
    scheduling:
      controlPlane:
        nodeSelector:
          pool: general
        tolerations: []
      workloads:
        nodeSelector:
          pool: vcluster
        enforceTolerations:
        - dedicated=vcluster:NoSchedule
```

Use labels that match your node pools. For this example, set the worker pool's
label to `pool=vcluster` and its taint to `dedicated=vcluster:NoSchedule`.
`controlPlane.tolerations` accepts Kubernetes toleration objects.
`workloads.enforceTolerations` accepts `key[=value]:effect` strings. vCluster adds
the configured selectors and tolerations and keeps compatible workload settings.
Workload placement includes CoreDNS and application controllers installed in
the virtual cluster.

A host admission policy enforces placement for each instance's syncer account.
It rejects direct `nodeName` assignment, another scheduler, and missing required
selectors or tolerations. New placement applies when Pods are created. Hibernate
and resume an instance to replace its existing workload Pods.

Configure worker-pool autoscaling separately, with a minimum of zero nodes.
Pending synced Pods can trigger scale-up from zero. Keep the general pool
available for control planes and cleanup Jobs. All instances that use the
worker pool must hibernate before it can reach zero.

#### Hibernate and resume

Set `spec.vclusters.<name>.hibernated` to `true` in the host Datalab manifest:

```yaml
spec:
  vclusters:
    vc0:
      hibernated: true
```

The provider scales the control plane to zero, waits for its Pod to terminate,
then removes that instance's synced host Pods, including Pending and system
Pods. Other instances and shared services continue to run.

The virtual API is unavailable and its connections report `ready: false`.
The provider defers changes that need the virtual API, including individual
virtual resource removals. Controller definitions, PVCs, storage retention
policies, and connection names remain. You can remove a hibernated instance or
its Datalab.

Set `hibernated` to `false`, its default, to resume with the same control-plane
PVC. After the API is ready, Deployments,
StatefulSets, and installed application controllers recreate their Pods.
Standalone Pod recovery is not supported. Resume must be requested through
the host Datalab; there is no
inactivity timer or wake on traffic.

Check `status.vclusters` for each instance. Its `observedGeneration` must match
the Datalab's `metadata.generation`:

| Phase | Meaning |
| --- | --- |
| `Starting` | Waiting for the control plane. |
| `Running` | Control plane ready. Connection readiness also checks routes and access. |
| `Hibernating` | Control-plane shutdown or host Pod cleanup is in progress. |
| `Hibernated` | Cleanup confirmed that the control plane and synced host Pods are gone. |
| `Resuming` | Old cleanup Jobs must stop before the control plane can restart. |
| `Failed` | Cleanup failed. Inspect the Job named in `cleanupJob` and its Pod logs. |

Reserve quota for cleanup Jobs: each requests 20m CPU and 32Mi memory, with
limits of 100m CPU and 128Mi memory. A Job can retry three times within a
30-minute deadline. After a failure, correct the cause, resume the instance,
then request hibernation again.

## Datalab STAC catalog

The [STAC workload example](https://github.com/versioneer-tech/provider-datalab/blob/main/examples/vcluster/stac-fastapi.yaml)
runs `stac-fastapi-pgstac` in virtual namespace `demo`. Its PostgreSQL database
is a Datalab-managed service on the host. Add this request alongside `vclusters`:

```yaml
stores:
  pg0:
    type: postgres
    names: [catalog]
    storage: 5Gi
```

[PgSTAC](https://stac-utils.github.io/pgstac/pgstac/) requires PostGIS and schema
initialization. The example setup Job uses the generated PostgreSQL credentials
from the separate PostgreSQL connection. It creates a separate `catalog` login with the
`pgstac_ingest` role. The API uses that login and the standard
[PostgreSQL settings](https://stac-utils.github.io/stac-fastapi-pgstac/settings/):
`PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD`, and `PGDATABASE`.

PostgreSQL needs DNS and access to the host Kubernetes API for its controller.
See [network access](https://github.com/versioneer-tech/provider-datalab/blob/main/SECURITY.md#network-access)
when the platform denies external egress.

The example expects `catalog-postgres-admin` and `catalog-postgres` Secrets in
virtual namespace `demo`. The administrator Secret uses `host`, `port`, `user`, and
`password`. The API Secret uses the PostgreSQL environment variable names above.
Use an operator-approved [Secret binding](connections.md#bind-a-connection)
with `type: postgres`, `name: pg0`, and target `demo/catalog-postgres-admin`
for setup. Ask the operator to supply `catalog-postgres` with `PGHOST`, `PGPORT`,
`PGUSER: catalog`, `PGDATABASE: catalog`, and a generated `PGPASSWORD`.
The setup Job uses that password when it creates the `catalog` login.
Obtain a catalog image from the platform operator, or use the
[build instructions](https://github.com/versioneer-tech/provider-datalab/blob/main/tests/README.md#stac-example-image).
Replace `__CATALOG_IMAGE__` with its reference. Apply only the Job document from
the example first: save it as `catalog-initialize.yaml`, and save the Deployment
and Service documents as `catalog.yaml`. Run setup and wait for it to complete:

```bash
kubectl --kubeconfig ./s-joe-vc0.kubeconfig apply -f catalog-initialize.yaml
kubectl --kubeconfig ./s-joe-vc0.kubeconfig -n demo \
  wait job/catalog-initialize --for=condition=Complete --timeout=5m
```

Then apply the application and wait for its API:

```bash
kubectl --kubeconfig ./s-joe-vc0.kubeconfig apply -f catalog.yaml
kubectl --kubeconfig ./s-joe-vc0.kubeconfig -n demo \
  rollout status deployment/catalog --timeout=5m
```

Remove the administrator binding after it completes so the provider removes its
managed copy. A direct Secret deletion would be reconciled.

Connect to the catalog through the generated profile:

```bash
kubectl --kubeconfig ./s-joe-vc0.kubeconfig -n demo \
  port-forward service/catalog 8080:8080
```

The catalog is available at `http://localhost:8080`. The example enables STAC
transactions so a client can add collections and items. Its catalog records
remain in PostgreSQL when the API Pod restarts.

## Removal

Removing a group removes its role and binding after reconciliation while
retaining its virtual namespace data. Removing an instance removes its runtime
and control-plane PVC. Other instances, databases, the registry, and the shared
namespace remain. Deletion follows the host StorageClass retention policy.
Named host volumes and their backups remain while declared in `spec.volumes`.
Back up control-plane and database volumes before removing an instance or Datalab.

For access revocation, see [Token revocation](https://github.com/versioneer-tech/provider-datalab/blob/main/SECURITY.md#token-revocation).
