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

CI uses the [local check commands](CONTRIBUTING.md#checks). Full Tests runs include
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
image and Go updates and vulnerabilities on use. Assess advisory findings
before using fixtures. Incomplete inventories and scanner errors fail the
required check. Shared runtime images remain in production scan scope.

Actions and hooks use full SHAs, images use digests, and downloaded tools use
fixed checksums. Python uses the root uv lock and hashed exports. Follow
[dependency maintenance](CONTRIBUTING.md#maintain-dependencies), review install behavior,
and repeat the relevant checks. Do not apply audit fixes automatically.

### Local candidate checks

Use the [candidate check procedure](CONTRIBUTING.md#local-candidate-checks)
to build, scan, and verify a local package.

### Candidate and publication

Follow the [release procedure](CONTRIBUTING.md#candidate-and-publication).
CI does not verify commit or tag signatures.

### Scan policy

CRITICAL and HIGH findings block release until fixed or covered by a current
risk acceptance. All findings stay in the reports.

Secret findings, failed checks, and missing required inventories, reports, or
SBOMs also block release. An image OS that Trivy reports as end of support
blocks release unless the exact image digest and OS family and version have a
reviewed acceptance.

Keep temporary risk acceptances in
[vulnerability-exceptions.json](scripts/vulnerability-exceptions.json).
Record the acceptance date and reviewer email. Give a reason when deferring
an available fix. Acceptance is limited to the reviewed severity and exact
image or dependency inventory. For an image OS acceptance, add
`end_of_life_os` with the exact `family` and `version` from the Trivy report.
An OS-only entry can omit `severity` and `advisories`. Vulnerability checks
and required OS package inventories still apply.

Review entries periodically against the current candidate and supported
releases. Remove entries when none of those scans needs them.

### Daily scans and retention

Daily scans cover the latest stable release and the newest RC for a newer
version. Without a stable release, they cover the newest RC. Manual runs can
select older published tags. Scans verify the Git tag and registry digest
against the saved release evidence. Registry tags without visible release
evidence fail the evidence check and leave the published-release scans running.

The release maintainer owns assessment of failed scheduled scans. Review the
affected release, image digests, and findings in the saved reports and
coordinate fixes or risk review through `oss@versioneer.at`.

Candidates are retained for seven days; reports and SBOMs for 90 days, including
failed scans. Release assets keep the inventories and scan results.

### Coverage and verification limits

Scans exclude operator overrides, disabled optional vCluster components, host
software, Go build-tool modules, and native libraries bundled in build/test
wheels. The NFS fixture's Ganesha binary comes from the pinned test image and
has limited vulnerability coverage because its publisher builds it from source.
Scan the platform's actual identity, Gateway, CNI, CSI, and object-storage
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
Caller token roles and Kubernetes RBAC control virtual cluster access. The platform
team also owns node access, DNS, quotas, cloud IAM, backup, retention, and audit.
Check these controls together before granting access.

| Access | Guidance |
| --- | --- |
| Browser and machine identity | [Authentication](docs/how-to-guides/authentication.md) |
| Virtual clusters and connection profiles | [Virtual cluster access](docs/how-to-guides/vcluster-access.md#api-access) |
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

Default identity scopes must contain no role grants or role mappers. Follow
[realm setup](docs/how-to-guides/installation.md#identity-prerequisites)
for required Keycloak features, scopes, and mappers.

### Shared S3 export scope

The shared scope must select only declared private-export roles for its login
clients. Follow [shared scope setup](docs/how-to-guides/installation.md#shared-s3-export-scope)
for the platform-owned scope, client settings, and audience requirements.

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

Each virtual cluster's Kubernetes API validates JWTs locally. Issued tokens can
remain usable until expiry after role removal, logout, client-secret rotation, or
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

Cold snapshots stop reads and writes during capture. Snapshot ownership and
namespace deletion can remove recovery points. See
[PostgreSQL backups](docs/how-to-guides/usage_concepts.md#postgresql-snapshot-access)
for ownership and retention limits.

### PostgreSQL retention with Kyverno

The [retention procedure](docs/how-to-guides/usage_concepts.md#postgresql-retention-with-kyverno)
provides the platform cleanup example and its required permissions.

## Network policies

The CNI must enforce NetworkPolicy at the Datalab service namespace boundary.
Generated rules permit same-namespace traffic; virtual namespaces do not create
separate host networks. Policies are additive. Restrict changes through RBAC
and admission, and exclude generated policies only when another system supplies
the required controls.

<a id="generated-namespace-policies"></a>
<a id="external-and-internal-ranges"></a>
<a id="replace-or-exclude-policies"></a>

See the [generated policy reference](docs/reference-guides/environmentconfig.md#network-policies)
for namespace rules, service ports, and exclusions.

### Service policies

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

## Network access

Configure [host ranges and cross-namespace access](docs/reference-guides/environmentconfig.md#network-access)
so broad external egress excludes other teams' Pod and Service addresses.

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

See the [health-check reference](docs/reference-guides/health-checks.md) for
component probes, endpoints, and failure behavior. Keep private health listeners
outside public Services and routes.
