# Security policy

## Supported releases

Security fixes apply to the latest stable release of the `versioneer.at/v1` API.
Release candidates are for testing, not supported production use.

## Report a vulnerability

Send private reports to `oss@versioneer.at`. Include the affected release or
commit, reproduction steps, expected and actual behavior, and possible impact.
Do not open a public issue or send credentials, private data, or complete
cluster logs. Maintainers coordinate a fix and disclosure with the reporter.
Response times depend on maintainer availability.

## Build and release checks

CI uses the [local check commands](README.md#checks). Full Tests runs include
file and secret checks, strict documentation, units, all eight integration
profiles and candidate scans. Draft PRs defer
cluster tests. Documentation-only changes run file and documentation checks;
manual and release calls run all checks.

`required_checks` rejects failed, cancelled, missing, or unexpectedly skipped
jobs. Require it in branch rules to block merges; workflow definitions alone
do not establish enforcement. Check jobs have read access. Only publication
jobs receive release or documentation write access.

| Scan | Coverage |
| --- | --- |
| Files | Current source and redacted secret checks, including tests; no full Git history scan. |
| Dependencies | Locked build, documentation, and security-tool Python inputs. Full tests also audit test dependencies and run source govulncheck on the Go admission module. |
| Candidate | Saved Configuration package, source, dependency inventories, and selected Linux AMD64 service, provider/function, DNS, Crossplane, and CloudNativePG images. |

See the [test guide](tests/README.md) for suite coverage.

### Dependency updates and tool installation

[Dependabot](.github/dependabot.yml) checks template images daily, and Actions,
hooks, and the root Python lock monthly. Routine minor/patch updates are grouped
by ecosystem. Majors and digest-only image updates use separate PRs;
Kubernetes minors need a compatibility
review. Supported security-update PRs run independently of this schedule.

The [daily image report](.github/workflows/image-updates.yaml) covers image
defaults and package references outside Dependabot's scope. The weekly tool
report covers fixed tools and platform inputs. Full tests report test-only
image and Go updates and vulnerabilities on use. Test-only findings are
advisory; assess them before using fixtures. Shared runtime images remain in
production scan scope.

Actions and hooks use full SHAs, images use digests, and downloaded tools use
fixed checksums. Python uses the root uv lock and hashed exports. Follow
[dependency maintenance](README.md#maintain-dependencies), review install behavior,
and repeat the relevant checks. Do not apply audit fixes automatically.

### Local candidate checks

After [development setup](README.md#setup), install the scan tools and use a
new directory for each candidate. These commands preserve earlier reports and
use an empty registry configuration for public images:

```bash
uv run --locked python scripts/install-tools.py crane trivy
mkdir -p build
run_dir="$(mktemp -d "$PWD/build/candidate-check.XXXXXX")"
export DOCKER_CONFIG="$run_dir/registry"
mkdir -p "$DOCKER_CONFIG"
uv run --locked python scripts/security.py prepare --version 0.0.0-rc.1 \
  --commit "$(git rev-parse HEAD)" --candidate "$run_dir/candidate" --allow-dirty
uv run --locked python scripts/security.py scan --candidate "$run_dir/candidate" \
  --reports "$run_dir/reports" --allow-dirty
uv run --locked python scripts/security.py verify --candidate "$run_dir/candidate" \
  --reports "$run_dir/reports" --allow-dirty
```

Read `summary.md` for findings and errors. `--allow-dirty` is for local checks;
these candidates cannot be published.

### Candidate and publication

1. Prepare release notes with behavior changes and security fixes. Merge the
   changes with signed commits and wait for their selected checks to pass.
2. From a clean checkout, create and push a tag for that commit with Git.
   Tags have no `v` prefix: `git -c tag.gpgSign=false tag <version> <commit>`.
3. Check publication, release assets, and versioned documentation. Assess any
   failed scan before retrying.

The [release workflow](.github/workflows/tag.yaml) checks default-branch
protection. It reuses full Tests for the exact commit from a default-branch
push, a manual run on that branch, or an earlier release attempt. It waits up
to 90 minutes for active Tests. If no run exists, or only documentation checks
ran, it calls the shared full Tests workflow at the tagged commit. A successful
PR run alone does not qualify. Failures, cancellations, unexpected skips, API
errors, and timeouts block publication without an automatic retry.

After qualification, the workflow rechecks branch protection, builds and scans
the versioned candidate, retrieves the candidate and reports by artifact ID,
and verifies their contents and current exception policy. It publishes the
checked package without rebuilding it and verifies its registry digest.
Release assets include source, inventories, CycloneDX SBOMs, scan results,
and checksums. Documentation follows artifacts. Alpha, beta, and RC releases
are prereleases; only stable releases advance `latest`.

Published documentation uses the release tag for its downloads, package, and
repository file links. Local previews link to `main`. The navigation's current
security-policy link remains current reporting guidance.

The final `required_publication` job rejects incomplete publication, including
unexpected skips. Only valid CI reuse permits skipped full Tests. Candidate
success includes its required scan.

Publication is serialized. Version comparisons prevent older stable releases
from moving release or documentation aliases backward. Partial publication
recovery is not fully automated. Before retrying, inspect the saved candidate
and published assets; an existing GitHub release can stop the retry.

For GPG signing, configure `user.signingkey` and `commit.gpgsign` on the computer
that holds your key. See [commit signing](https://docs.github.com/en/authentication/managing-commit-signature-verification/signing-commits).
CI does not verify commit or tag signatures.

### Scan policy

| Result | Effect |
| --- | --- |
| CRITICAL, with or without a fix | Block unless an active image exception applies |
| HIGH with a fix | Block unless an active image exception applies |
| HIGH without a fix | Report separately; acceptance needs an owner, reason, mitigation where possible, and review date |
| MEDIUM, LOW, UNKNOWN | Retain in reports |
| Unsupported image OS, scanner failure, or missing inventory/report/SBOM | Block |

Production native audit failures and secret findings also block publication.
Maintainers must assess failed daily scans.

### Temporary vulnerability exceptions

The [exception policy](scripts/vulnerability-exceptions.json) lists accepted
image digests, the owner, reason, mitigation, and expiry. Entries with `cves`
accept only those vulnerabilities. Other entries cover findings discovered
in the listed images before expiry. An entry can set its own assessment and
shorter review period. Maintainers must review exceptions before renewal.
Acceptance does not fix vulnerable packages.

### Daily scans and retention

Daily scans cover the latest stable release and the newest RC for a newer
version. Without a stable release, they cover the newest RC. Manual runs can
select older published tags.

Candidates are retained for seven days; reports and SBOMs for 90 days, including
failed scans. Release assets keep the inventories and scan results.

### Coverage and verification limits

Scans exclude operator overrides, disabled optional vCluster components, host
software, Go build-tool modules, and native libraries bundled in build/test
wheels. Scan the platform's actual identity, Gateway, CNI, CSI, and object-storage
images separately. Test fixtures do not verify those deployments.
Checksums identify content, not trusted build origin.

## Deployment boundary

The platform operator supplies identity, storage, and network settings through
[EnvironmentConfig](docs/reference-guides/environmentconfig.md#environmentconfig-values-and-defaults).
Self-service access to create or change Datalabs requires host RBAC permissions
or an authorized platform workflow. Workspace membership and virtual cluster
roles do not automatically grant host API or Keycloak administration permissions.
The host cluster must enforce NetworkPolicy, admission, Pod security, and RBAC.
Virtual clusters share host nodes and the kernel. Virtual workloads can use
the credentials, volumes, permissions, and network access available to their Pods.

A downloaded profile selects an endpoint and namespace; it grants no access.
Caller token roles and Kubernetes RBAC control virtual API access. The platform
team also owns node access, DNS, quotas, cloud IAM, backup, retention, and audit.
Check these controls together before granting access.

| Access | Guidance |
| --- | --- |
| Browser and machine identity | [Authentication](docs/how-to-guides/authentication.md) |
| Virtual APIs and profiles | [Virtual API access](docs/how-to-guides/vcluster-access.md#api-access) |
| Credentials and workloads | [Credential access](#credential-access), [Workload access](#workload-access) |
| Traffic | [Network policies](#network-policies) |
| Files available without sign-in | [Public sharing](docs/how-to-guides/usage_concepts.md#sharing-data-with-the-world) |

## Credential access

Restrict reads of Secrets and provider Object resources. Object specs and
annotations can contain credentials despite status redaction. The supplied
provider-kubernetes runtime uses `--sanitize-secrets`; Crossplane reads source
Secrets through its required-resource API. A virtual administrator can read
all virtual Secrets. A user who can create Pods can usually mount Secrets in
that namespace.

PostgreSQL connections use the administrative `postgres` account. Create
application accounts and grants for workloads that need less access.
CloudNativePG supplies the administrative password. Datalab user passwords
use private entropy at creation and remain in separate Secrets. Reconciliation
and administrative password rotation retain them. Application setup owns
database grants and schemas.

The Datalab OAuth client secret permits service-account token requests. Give
it only to authorized callers. The account has API, private export, and all vcluster profile
roles, including built-in cluster-admin, but neither `ws_access` nor `ws_admin`.
Unscoped tokens contain no workspace permission roles; each optional scope
selects its matching assigned role. See [credential Secrets](docs/how-to-guides/authentication.md#credential-secrets-and-machine-access).

Registry and Valkey passwords are random and retained across reconciliation.
Managed store names share service credentials. Valkey prefixes organize keys;
they do not restrict access. Use separate instances for separate credentials
and data volumes.

## Identity prerequisites

Use Keycloak 26.8.1 or later with Standard Token Exchange V2 and client policies
enabled. Default identity scopes must contain no role grants or role mappers.
Enable the `grant-type`, `client-scopes`, and `reject-request` client-policy
providers and the built-in Role Name and Realm Roles protocol mappers.

The realm must permit the `offline_access` scope and role for CLI device login.
See [Authentication](docs/how-to-guides/authentication.md) for generated roles,
scopes, and login flows.

### Shared S3 export scope

Create one platform-owned `s3_exports` scope per realm. Adapt the realm,
namespace, and provider reference in [the bootstrap manifest](examples/s3-export-scope.yaml).
Apply it after the Keycloak provider configuration:

```bash
kubectl apply -f examples/s3-export-scope.yaml
```

Set its resource name in the EnvironmentConfig:

```yaml
data:
  iam:
    realm: acme
    s3ExportsScopeRef:
      name: acme-s3-exports
      namespace: workspace
```

Each Datalab manages its export bindings and claim mapper. The platform owns
the shared scope and audience mapper, outside Datalab compositions. Omit
`s3ExportsScopeRef` to disable these bindings. Its namespace defaults to the
Datalab's claim namespace.

To publish this login client's identity in export STAC metadata, set
`iam.exportLoginClientId` to its registered client ID. This setting does not
create or configure the client. The client must use the shared scope above.

On a separate login client such as `eoapi`, set `fullScopeAllowed=false` and
link `s3_exports` as an approved default or optional scope. Do not link it to
a Datalab client or make it a realm-wide default. Keycloak selects the
requesting client's own held roles, even with Full Scope Allowed off.

Other effective scopes can add roles and audiences. For export-only Datalab
entries, those scopes and client mappings must select no other Datalab roles.
Keep export roles free of composite members and keep Datalab Role Name
selectors off consumer clients. See the [request example](docs/how-to-guides/authentication.md#s3-exports-through-another-login-client).

## Login clients

Check OAuth state, use PKCE, and authenticate the confidential client when
redeeming an authorization code. Request only the scopes the application needs.
See [Authentication](docs/how-to-guides/authentication.md#oauth-scopes-and-direct-login)
for request parameters.

## Token exchange callers

A service that exchanges tokens for users must:

- Accept full profile scope names, or add the Datalab name to short names.
- Accept only generated permission scopes and apply the service's caller
  authorization policy to each request. Token exchange rejects human workspace
  scopes; assigned API and cluster-admin scopes are permitted.
- Use the original caller access token as `subject_token` and authenticate
  with the Datalab client credentials.
- Check the returned signature, validity, issuer, audiences, subject, requested
  roles, and absence of unexpected permissions.
- Reject missing roles even when the token endpoint returns success.

## Token revocation

Virtual APIs validate JWTs locally. Issued tokens can remain usable until
expiry after role removal, logout, client-secret rotation, or
[source-token revocation](https://www.keycloak.org/securing-apps/token-exchange#_revocation).

To stop access before expiry, remove the profile or its required RBAC binding
through source configuration. Reconciliation then denies all callers using that
profile. Revoke the user's offline Keycloak session to stop CLI refresh;
browser logout does not end offline access. An expired or revoked offline
session requires a new device login. Delegated-token recipients must obtain
a new token when theirs expires.

## Workload access

### Kubernetes access

Namespace profiles receive `view`, `edit`, or `admin` through RoleBindings.
Cluster administrator profiles use `namespace: "*"` and a ClusterRoleBinding.
A context namespace is only a client default. Keep the provider's recovery
kubeconfig under operator control.

Virtual administrators can install controllers and CRDs without host
credentials. Their controllers use virtual ServiceAccounts. The operator
controls which host capabilities are exposed.

RBAC controls `pods/portforward`, not individual ports. Reconnect after Pod
replacement. Direct Pod traffic needs application authentication when required.

### Platform boundary

The host service namespace is the team boundary across a Datalab's virtual
clusters. Host Pod security, network policies, and quotas apply to synced Pods;
virtual namespaces do not create separate host networks.

Host mounts, runtime sockets, broad roles, and privileged containers can grant
access beyond a namespace. Application packages must set images, resource
limits, security contexts, and token mounts for the access they need.

Host admission limits virtual PVCs and named Datalab volumes to
`EnvironmentConfig.data.volumes.storageClasses.allowed`, including classes
created by virtual administrators. Host backup identities are separate from
applications and syncers; see [Volume backup access](#volume-backup-access).

### Volume bindings

The operator installs provider RBAC for host admission policies. A binding
creates static virtual PV and PVC records; vCluster does not sync these records
or allocate another volume. A host MutatingAdmissionPolicy directs Pod mounts
to the named host PVC. It matches the instance's syncer, virtual namespace, and
configured claim name. This requires host Kubernetes 1.36 or later.

Host admission denies syncer changes and deletion of every named host PVC,
including when no binding exists. Virtual admission preserves each bound
claim's control label, static PV reference, and policy owner. If a virtual PVC is replaced,
reconciliation updates the PV's claim UID so the replacement can bind.
The logical records belong to a virtual binding policy, with background
garbage collection. They have no ownership of the host PVC. This permits
virtual cluster removal even when a virtual PVC is still in use.

One named volume can bind to one virtual PVC. Removing a binding or virtual
cluster leaves its host PVC and backup schedule while the volume remains declared.

### Explain access to users

Tell users which services, data, networks, and privileges their workloads can
use. Explain what survives deletion, what is backed up, and who can restore it.
Stopping a Pod or changing network rules does not revoke a leaked credential.
Rotate or revoke it at its source.

## PostgreSQL snapshot access

Install the [snapshot prerequisites](docs/how-to-guides/installation.md#volume-snapshots)
before enabling backups. CloudNativePG manages native `ScheduledBackup`
resources. The provider checks the selected snapshot class and its `Delete`
policy. The default cold snapshot runs daily at 01:00 UTC and stops database
reads and writes during capture. `database.schedule` uses six-field CNPG cron,
including seconds; see [CNPG backups](https://cloudnative-pg.io/docs/1.30/backup/).

The Cluster owns each Backup, which owns its VolumeSnapshots. Deleting a
Backup removes its snapshots. Disabling backups removes the schedule;
platform retention still applies to completed snapshots. Namespace deletion
removes these resources. Storage outside that namespace needs a separate
platform backup policy.

### PostgreSQL retention with Kyverno

CloudNativePG does not prune volume snapshots. Configure platform retention
before use. The [retention example](examples/postgres-retention.yaml) uses Kyverno's
[NamespacedDeletingPolicy](https://kyverno.io/docs/policy-types/deleting-policy/)
to remove completed cold Backups older than seven days. Kubernetes then removes
their owned snapshots. It checks once an hour and does not target other stores.

Use a Kyverno installation that serves `policies.kyverno.io/v1`
`NamespacedDeletingPolicy`. Replace `s-jim`, `postgres-pg0`, and
`postgres-snapshot-pg0` with the Datalab namespace, native cluster name, and
schedule name. Replace the RoleBinding subject with the installed cleanup
controller's ServiceAccount and namespace. This grants additional Backup access
only in the selected namespace. Provider Datalab does not install Kyverno or
this policy.

This policy uses age, not a count or the time of the last successful backup.
Long backup failures can leave no recovery point after seven days. Monitor
failed backups and disable cleanup during recovery. Test the policy with the
platform's Kyverno version before enabling deletion.

## Network policies

Generated policies apply to the Datalab-named host service namespace. Services,
virtual control planes, and synced Pods share this team boundary. The CNI must
enforce NetworkPolicy. Virtual NetworkPolicies are not synced to the host;
configure team access through EnvironmentConfig.

Policies are additive. A deny policy does not override another policy's allow
rule. Check all policies selecting a Pod. Generated same-namespace rules do
not isolate workloads within one team.

PostgreSQL permits the controller in `database.operatorNamespace`, with label
`app.kubernetes.io/name: cloudnative-pg`, on TCP 5432 and 8000. Database Pods
can reach DNS and API ports 443 and 6443. API-port rules have no destination
selector because endpoints can use host networking; restrict addresses through
platform controls when needed.

### Generated namespace policies

| Policy | Created when | Allows |
| --- | --- | --- |
| `deny-ingress` | By default | No ingress by itself; service and explicit internal rules can allow traffic. |
| `allow-namespace-ingress` | By default | Traffic from Pods in the same host service namespace. |
| `deny-egress` | By default | No egress by itself; other policies can allow traffic. |
| `allow-namespace-egress` | By default | Traffic to Pods in the same service namespace. |
| `allow-dns-egress` | External egress, data browser, registry, or vCluster is enabled | DNS to `kube-system` on TCP and UDP port 53. |
| `allow-external-egress` | External egress is enabled | The configured external CIDRs, minus excluded ranges. |
| `allow-internal-egress` | Internal targets are configured | The selected backend Pods and ports in other namespaces. |
| `allow-internal-ingress` | Internal sources are configured | The selected source Pods and ports from other namespaces. Target selectors can limit the receiving Pods. |

The DNS rule lets the data browser and registry resolve storage hosts and lets
workloads resolve their vCluster Service. Same-namespace rules permit access
to the Datalab's virtual API.

### External and internal ranges

Exclude host Pod and Service CIDRs from external egress to protect other teams.
Use explicit internal rules for backends in other namespaces; see
[Network access](#network-access) and the [network reference](docs/reference-guides/environmentconfig.md#network-rules).
With external egress disabled, same-namespace traffic, required service DNS,
and the Datalab's virtual API remain allowed. Standard NetworkPolicy cannot
express ordered deny rules or DNS-name rules.

### Service policies

| Service | Allowed ingress and dependency access |
| --- | --- |
| Data browser | Internal packageR on TCP 8888; permanent access on TCP 4180, or TCP 8083 with declared export shares. |
| S3 | Gateway on TCP 8080. Browser and S3 proxies reach IAM on TCP 8080 in `iam.namespace`. |
| Registry | TCP 5000; the health listener stays private. |
| Virtual API | Gateway on TCP 8443, plus required control-plane and DNS traffic. |
| Named-volume backups | DNS and API TCP 443/6443; no source PVC mount. |

Object-storage traffic follows the Datalab's egress rules. Set `iam.namespace`
to the Keycloak Pod namespace.

Private HTTP bearer requests and S3 exports require a valid JWT with the Datalab
audience and the selected export's `s3_<export>` role on every request. HTTP
browser login uses a separate export session that expires after five minutes;
each request still requires the selected export role. An invalid bearer token
is denied even when a valid browser session exists. Workspace roles alone
grant no data access. `public: true` permits anonymous reads over both
protocols. Each export, including `all`, needs an explicit source; no exports
means no S3 endpoint.
Generated signing values do not replace JWT authorization. Keep rclone on loopback.

Private S3 profile changes update mounted policy and gracefully reload NGINX.
HTTP share or public export changes restart the affected workload. Reconciliation,
projection, and rollout delay enforcement. Issued JWT roles remain until
expiry; requests already authorized can finish within connection timeouts.
Export sources are immutable. Use a new name for a new bucket or prefix, and
do not reuse deleted names while tokens or cached views can remain.
packageR asset URLs can remain usable for up to seven days after authorization,
subject to backend credential expiry. Role or visibility changes do not revoke
URLs already issued. Limit source credentials to the required storage paths.

### Replace or exclude policies

Use `EnvironmentConfig.data.network.excludePolicies` only when another policy
system provides the required controls. Excluding `allow-dns-egress` also
suppresses the data browser's DNS policy.

Use RBAC and admission rules to limit who can change NetworkPolicies or
select privileged and admin settings.

## Network access

Set `network.podCIDRs` and `network.serviceCIDR` to the host cluster's network
ranges. They are excluded from broad external egress so that it does not also
allow access to other Datalab namespaces. Use the cluster configuration for
the Service CIDR. A DNS Service IP alone does not identify the full range.
Pod CIDRs can be listed with:

```bash
kubectl get nodes -o jsonpath='{range .items[*]}{.metadata.name}{"  "}{.spec.podCIDR}{"  "}{.spec.podCIDRs}{"\n"}{end}'
```

Use `0.0.0.0/0` and `::/0` for all external IPv4 and IPv6 destinations,
or list narrower ranges in `network.externalEgressCIDRs`.

For a backend Pod in another namespace, add an `internalEgress` entry:

```yaml
network:
  internalEgress:
  - namespace: minio
    podSelector:
      matchLabels:
        v1.min.io/tenant: default
    ports:
    - protocol: TCP
      port: 443
    - protocol: TCP
      port: 9000
```

Use `network.internalIngress` for inbound traffic. It uses the same fields as
`internalEgress`, with `namespace` and `podSelector` selecting the source:

```yaml
network:
  internalIngress:
  - namespace: operations
    podSelector:
      matchLabels:
        app.kubernetes.io/name: prometheus
    targetPodSelector:
      matchLabels:
        app.kubernetes.io/name: package-r
    ports:
    - protocol: TCP
      port: 8888
```

These rules apply to existing runtime namespaces too. See
[Network policies](#network-policies) for how policies combine,
data browser access, and policy exclusions.

## Volume backup access

`dependencies/rbac.yaml` supplies the read-only
`datalab-volume-snapshot-classes` role. Backup identities can read class metadata
and their source PVC, and manage snapshots in their Datalab namespace. They
cannot delete PVCs or read Secrets. The provider can observe classes and bind
this operator-owned role, but cannot change its rules. Virtual syncers receive
no snapshot permissions.

Backup Pods use projected ServiceAccount tokens and no source-volume mount or
external kubeconfig. The host CNI must permit their DNS and API traffic.

Valkey Jobs can also read the selected Pod and patch the verified snapshot
label. Their backup credential permits `PING`, `INFO`, `BGSAVE`, `CLIENT PAUSE`,
and `CLIENT UNPAUSE`, with no key reads or writes. A Job pauses writes for at
most 11 minutes, saves an RDB file, then captures the PVC. Server replacement
or pause expiry rejects capture. Exit handling and the timeout release writes.
Valkey traffic uses TCP 6379 in the service namespace.

## Health checks

Kubernetes uses startup probes to allow initialization, readiness probes to
remove unavailable Pods from Service endpoints, and liveness probes to restart
an unresponsive process.

| Component | Readiness | Liveness and startup |
| --- | --- | --- |
| Data browser (`package-r`) | HTTP `/health` | HTTP `/health` |
| Browser OAuth proxy | HTTP `/ready` | HTTP `/ping` |
| HTTP export gateway | `/_ready` forwards to the export verifier | Local `/_live` response |
| HTTP export verifier | Gateway forwards `/_ready` to loopback port 4181 | Same local verifier readiness check |
| S3 gateway | `/_ready` checks its OAuth proxy; a deployment with only public exports returns a local response | Local `/_live` response |
| S3 OAuth proxy | Gateway forwards `/_auth/ready` to loopback port 4180 | Gateway forwards `/_auth/ping` |
| S3 rclone | Authenticated S3 listing through its local listener | Local unsigned HTTP request must return `403 Forbidden` |
| Public S3 rclone | Unsigned local S3 listing | Same unsigned listing |
| Registry | `/debug/health` on private port 5001, including the storage driver | TCP port 5000 for liveness; `/debug/health` for startup |
| Valkey | Authenticated local `PING` | Authenticated local `PING`; startup allows ten minutes for data replay |
| Virtual cluster | HTTPS `/readyz` | HTTPS `/healthz` for liveness; `/readyz` for startup |
| PostgreSQL | CloudNativePG instance manager `/readyz` | CloudNativePG instance manager `/healthz` and `/startupz` |
| Crossplane core | HTTP `/readyz` on port 8081 | HTTP `/healthz` on port 8081 |
| Crossplane RBAC manager | HTTP `/metrics` on port 8080 | Same local HTTP listener; this manager has no health endpoint |
| Kubernetes provider | HTTP `/readyz` on port 8081 | HTTP `/healthz` on port 8081 |
| Keycloak provider | HTTP `/metrics` on port 8080 | Same local HTTP listener; this provider has no health endpoint |
| Composition functions | TCP on TLS port 9443 | Same listener; native Kubernetes gRPC probes do not support TLS |

Valkey checks that the mounted ACL matches the configured checksum before startup.

Registry liveness checks the local listener, so an object-storage outage makes
the Pod unready without causing repeated restarts. Its health port is absent
from the Service and public routes. Private rclone liveness stops at local
authentication, before object-storage access. Public rclone probes use an
unsigned listing through its loopback listener.

CloudNativePG and vCluster supply probes for their managed components. The
Crossplane Helm post-renderer adds probes to the core and RBAC manager; it needs
Python with PyYAML. The provider runtime configs set probes for providers and functions. Backup,
cleanup, and initialization tasks exit when complete; Jobs use deadlines and
completion status instead of liveness probes.
