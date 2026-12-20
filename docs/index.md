# Provider Datalab

A team defines its Kubernetes workspace in one `Datalab` resource. Joe's team
processes satellite images of Vienna in one virtual cluster and tests a new
pipeline in another. They can replace either cluster and keep the named
volumes and PostgreSQL database declared in the workspace.

[![Joe's Datalab keeps volumes and databases separate from two replaceable virtual clusters. John reads only the Vienna export from object storage.](imgs/datalab.svg)](imgs/datalab.svg)

Each virtual cluster has its own Kubernetes API for applications and
controllers. The [Datalab](overview.md) defines the team's network and trust
boundary. Every member can administer all its virtual clusters. Use separate
Datalabs for separate trust groups.

John needs the team's latest image of Vienna. Joe uploads `vienna-rgb.tif` to
object storage. A [read-only export](how-to-guides/s3-exports.md) lets John
download the image without joining the team or receiving its storage credentials.

## Where to start

- **Platform operators** [install Provider Datalab](how-to-guides/installation.md)
  as a Crossplane Configuration package on the host cluster.
- **Workspace owners** [create a Datalab](how-to-guides/create-workspace.md)
  through the host API or an authorized GitOps workflow.
- **Team members** can [browse files](how-to-guides/usage_concepts.md#data-and-sharing)
  or [connect to a virtual cluster](how-to-guides/vcluster-access.md) if the workspace has one.

## A volume that outlives its cluster

In this excerpt from [Joe's first workload](tutorials/first-workload.md#1-declare-the-workspace-through-the-host-api),
`spec.volumes` declares the workspace volume `demo`. The binding under `vc0`
lets a Pod in that cluster mount it.

```yaml
spec:
  users: [joe]
  volumes:
    demo:
      storage: 2Gi
  vclusters:
    vc0:
      volumeBindings:
      - name: demo
        target: {namespace: demo, name: demo}
```

If Joe removes `vc0` and keeps `spec.volumes.demo`, he can
[bind the same volume](how-to-guides/volumes.md#bind-to-a-virtual-cluster)
to a new cluster. Volumes that applications create themselves have a
[separate lifecycle](overview.md#resource-lifecycle).

## Workspace tasks and reference

| What you want to do | Start here |
| --- | --- |
| Configure virtual clusters | [Virtual cluster setup](how-to-guides/vcluster.md) |
| Save a satellite image and read it from a replacement Pod | [Run your first workload](tutorials/first-workload.md) |
| Add databases and data services | [Managed services](how-to-guides/usage_concepts.md) |
| Use persistent storage and backups | [Volumes](how-to-guides/volumes.md) |
| Give an application access to a service | [Secret bindings](how-to-guides/connections.md#bind-a-connection) and [application examples](how-to-guides/additional_services.md) |
| Share files, a STAC catalog, or S3 data | [S3 exports](how-to-guides/s3-exports.md) |
| Set up login or token exchange | [Authentication](how-to-guides/authentication.md) |
| Find resource fields and status | [API reference](reference-guides/api.md) |
| Look up shared platform settings | [EnvironmentConfig reference](reference-guides/environmentconfig.md) |
| Troubleshoot provisioning or access | [Check provisioning](how-to-guides/usage_concepts.md#check-provisioning) |

Platform operators should also read the
[security boundaries](https://github.com/versioneer-tech/provider-datalab/blob/main/SECURITY.md#deployment-boundary).
For source changes, use the repository's
[development instructions](https://github.com/versioneer-tech/provider-datalab/blob/main/CONTRIBUTING.md#development).
