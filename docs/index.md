# Provider Datalab

Provider Datalab gives teams a Kubernetes workspace with identity, networking,
and storage configured by the platform. Application owners can deploy their
own software and controllers through their virtual cluster's Kubernetes API.

A virtual machine provides an operating system to work with; a hosted
JupyterLab session provides a prepared application environment. Provider
Datalab exposes Kubernetes as the application interface, while the platform
operator manages the shared infrastructure.

A workspace can include virtual Kubernetes clusters, persistent volumes,
PostgreSQL, Valkey, a data browser, and an OCI registry.

For self-service, workspace owners request these resources through a `Datalab`
resource, using host API access or a GitOps workflow authorized by the platform.
The platform operator manages shared settings through `EnvironmentConfig`.
Named volumes and managed databases live outside the application's virtual
cluster and can remain when that cluster is removed. See [Volumes](how-to-guides/volumes.md)
and [Managed services](how-to-guides/usage_concepts.md) for deletion and
backup behavior.

**Set up the platform:** Read [How a Datalab fits together](overview.md), then
follow [Installation](how-to-guides/installation.md).

**Use an existing workspace:** Follow
[virtual cluster access](how-to-guides/vcluster-access.md) for profile downloads
and authentication. Continue with
[Connect applications to workspace services](how-to-guides/additional_services.md).

| What you want to do | Start here |
| --- | --- |
| Set up the platform | [Installation](how-to-guides/installation.md) |
| Create your first workspace | [Create a workspace](how-to-guides/create-workspace.md) |
| Configure virtual clusters | [Virtual cluster setup](how-to-guides/vcluster.md) |
| Run Kubernetes workloads | [Access a virtual cluster](how-to-guides/vcluster-access.md) |
| Add databases and data services | [Managed services](how-to-guides/usage_concepts.md) |
| Use persistent storage and backups | [Volumes](how-to-guides/volumes.md) |
| Connect an application to a database or service | [Connections](how-to-guides/connections.md) |
| Share files, a STAC catalog, or S3 data | [S3 exports](how-to-guides/s3-exports.md) |
| Set up login or token exchange | [Authentication](how-to-guides/authentication.md) |
| Find resource fields and status | [API reference](reference-guides/api.md) |
| Look up shared platform settings | [EnvironmentConfig reference](reference-guides/environmentconfig.md) |

Platform operators should also read the
[security boundaries](https://github.com/versioneer-tech/provider-datalab/blob/main/SECURITY.md#deployment-boundary).
For source changes, use the repository's
[development instructions](https://github.com/versioneer-tech/provider-datalab/blob/main/CONTRIBUTING.md#development).
