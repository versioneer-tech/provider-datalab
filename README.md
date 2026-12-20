# <img src="docs/imgs/logo.png" height="48" alt="Versioneer logo" /> Provider Datalab

[![Tests](https://github.com/versioneer-tech/provider-datalab/actions/workflows/pr.yaml/badge.svg?branch=main&event=push)](https://github.com/versioneer-tech/provider-datalab/actions/workflows/pr.yaml)
[![Package version](https://img.shields.io/github/v/tag/versioneer-tech/provider-datalab?include_prereleases&sort=semver&label=package)](https://github.com/versioneer-tech/provider-datalab/pkgs/container/provider-datalab)
[![License](https://img.shields.io/github/license/versioneer-tech/provider-datalab)](LICENSE)

Provider Datalab gives teams a Kubernetes workspace. Teams can install their
own applications and controllers through a virtual cluster's Kubernetes API.
They can replace the cluster and keep the named volumes and managed databases
declared in their `Datalab` resource.

The workspace owner selects members and requests resources. Crossplane sets
up the workspace using the platform operator's identity, network, and storage
settings. Each Datalab is a [trust boundary](docs/overview.md#membership-and-access)
for one team. A [read-only export](docs/how-to-guides/s3-exports.md) lets
others read selected data without joining the team.

![A team can replace its virtual clusters independently of its data and share selected objects with an external reader.](docs/imgs/datalab.svg)

> [!NOTE]
> The `main` branch uses `versioneer.at/v1`.
> The `legacy` branch maintains the latest `0.12.x` releases, the last series
> with direct Educates support and limited to `pkg.internal/v1beta2`.

## Documentation

Select your installed package version on the
[documentation site](https://provider-datalab.versioneer.at/).

- [How a Datalab fits together](docs/overview.md) explains the two Kubernetes
  APIs and what persists when you remove a cluster.
- [Installation](docs/how-to-guides/installation.md) prepares the host platform.
- [Run your first workload](docs/tutorials/first-workload.md) shows how to save
  a satellite image on a workspace volume and read it from a replacement Pod.
  If you have a virtual cluster, start with
  [virtual cluster access](docs/how-to-guides/vcluster-access.md).
- The [API reference](docs/reference-guides/api.md) lists resource fields and status.

<a id="get-started"></a>
<a id="cluster-prerequisites"></a>

After installation, use an existing Keycloak username. The data browser is
enabled by default. Before applying the example, supply its
[input storage Secret](docs/how-to-guides/installation.md#6-supply-storage-credentials)
named `s-joe` in the configured storage namespace. Then
[create a Datalab](docs/how-to-guides/create-workspace.md) in the claim namespace:

```yaml
apiVersion: versioneer.at/v1
kind: Datalab
metadata:
  name: s-joe
  namespace: workspace
spec:
  users: [joe]
```

This example requests no virtual cluster, managed store, or named volume.
Follow [Managed services](docs/how-to-guides/usage_concepts.md) for
services and backups, or [Virtual clusters](docs/how-to-guides/vcluster.md)
for Kubernetes workloads. Complete examples are in [examples/base](examples/base).

<a id="health-checks"></a>

See [Health checks](docs/reference-guides/health-checks.md) for component probes
and [CHANGELOG.md](CHANGELOG.md) for release changes.

## Development

Edit `composition/`, `templates/`, and the embedded scripts. Rebuild
`composition.yaml` after a source change; do not edit that generated file.
The [template guide](templates/README.md) explains the build and resource layout.

<a id="setup"></a>
<a id="build"></a>
<a id="build-and-run"></a>
<a id="checks"></a>
<a id="maintain-dependencies"></a>

Use [CONTRIBUTING.md](CONTRIBUTING.md#development) for setup, build and test
commands, dependency maintenance, and releases.

<a id="security-and-releases"></a>

## Security

See [SECURITY.md](SECURITY.md) for vulnerability reporting, supported releases,
security controls, and limitations.

## License

[Apache License 2.0](LICENSE).
