# Health checks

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
Python with PyYAML. The provider runtime configs set probes for providers and
functions. Backup, cleanup, and initialization tasks exit when complete;
Jobs use deadlines and completion status instead of liveness probes.
