# Provider Datalab

Provider Datalab creates team workspaces on Kubernetes. A workspace can include
virtual Kubernetes clusters, persistent volumes, PostgreSQL, Valkey, a data
browser, and an OCI registry.

The platform operator declares the workspace with a `Datalab` resource and
supplies shared identity, storage, and network settings through EnvironmentConfig.
Application owners deploy software through a virtual cluster's Kubernetes API.
Named volumes and managed services belong to the workspace and can remain when
an application stops or a virtual cluster is removed. Their guides explain
deletion and backup rules.

**Set up the platform:** Read [How a Datalab fits together](overview.md), then
follow Installation and Create a workspace. These tasks need host API access.

**Use an existing workspace:** Start with
[virtual cluster access](how-to-guides/vcluster-access.md). The platform operator
supplies the profile and credentials for your access method. For a first
workload, follow [the volume tutorial](tutorials/first-workload.md).

| What you want to do | Start here |
| --- | --- |
| Set up the platform | [Installation](how-to-guides/installation.md) |
| Create your first workspace | [Create a workspace](how-to-guides/create-workspace.md) |
| Configure virtual clusters | [Virtual cluster setup](how-to-guides/vcluster.md) |
| Run Kubernetes workloads | [Access a virtual cluster](how-to-guides/vcluster-access.md) |
| Add databases and data services | [Managed services](how-to-guides/usage_concepts.md) |
| Use persistent storage and backups | [Volumes](how-to-guides/volumes.md) |
| Connect an application to a database or service | [Connections](how-to-guides/connections.md) |
| Use S3 clients | [S3 access](how-to-guides/s3-access.md) |
| Set up login or token exchange | [Authentication](how-to-guides/authentication.md) |
| Find resource fields and status | [API reference](reference-guides/api.md) |
| Look up shared platform settings | [EnvironmentConfig reference](reference-guides/environmentconfig.md) |

Platform operators should also read the
[security boundaries](https://github.com/versioneer-tech/provider-datalab/blob/main/SECURITY.md#deployment-boundary).
For source changes, use the repository's
[development instructions](https://github.com/versioneer-tech/provider-datalab/blob/main/README.md#development).
