# Provider Datalab

Provider Datalab creates team workspaces on Kubernetes. A `Datalab` resource
lists team members and requests virtual clusters, persistent volumes, and
data services. The platform operator supplies identity, storage, and network
settings through EnvironmentConfig resources.

The setup and Datalab configuration steps are for platform operators with
host API access. Application steps use a virtual cluster profile.

The host claim namespace (`workspace` in the examples) holds Datalab resources
and connection Secrets. Each Datalab gets a host service namespace with its
name, such as `s-joe`; this is also called its runtime namespace. Application
namespaces such as `demo` belong to a virtual cluster. Change the Datalab
through the host API and install applications through the virtual API.

| What you want to do | Start here |
| --- | --- |
| Set up the platform | [Installation](how-to-guides/installation.md) |
| Create your first workspace | [Create a workspace](how-to-guides/create-workspace.md) |
| Run Kubernetes workloads | [Virtual clusters](how-to-guides/vcluster.md) |
| Add databases and data services | [Managed services](how-to-guides/usage_concepts.md) |
| Use persistent storage and backups | [Volumes](how-to-guides/volumes.md) |
| Connect an application to a database or service | [Connections](how-to-guides/connections.md) |
| Use S3 clients | [S3 access](how-to-guides/s3-access.md) |
| Set up login or token exchange | [Authentication](how-to-guides/authentication.md) |
| Find resource fields and status | [API reference](reference-guides/api.md) |

Platform operators should also read the
[security boundaries](https://github.com/versioneer-tech/provider-datalab/blob/main/SECURITY.md#deployment-boundary).
For source changes, use the repository's
[development instructions](https://github.com/versioneer-tech/provider-datalab/blob/main/README.md#development).
