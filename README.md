# <img src="docs/imgs/logo.png" height="48" alt="Versioneer logo" /> Provider Datalab

[![Tests](https://github.com/versioneer-tech/provider-datalab/actions/workflows/pr.yaml/badge.svg?branch=main&event=push)](https://github.com/versioneer-tech/provider-datalab/actions/workflows/pr.yaml)
[![Package version](https://img.shields.io/github/v/tag/versioneer-tech/provider-datalab?include_prereleases&sort=semver&label=package)](https://github.com/versioneer-tech/provider-datalab/pkgs/container/provider-datalab)
[![License](https://img.shields.io/github/license/versioneer-tech/provider-datalab)](LICENSE)

Provider Datalab supports self-service team workspaces on Kubernetes. A `Datalab` resource
declares users, virtual clusters, persistent volumes, and data services.
Crossplane creates them with the platform's identity, network, and storage settings.
Workspace owners can manage this resource when the platform grants them access.
The platform operator manages the host cluster and shared services.

> [!NOTE]
> The `main` branch uses `versioneer.at/v1`.
> The `legacy` branch maintains the latest `0.12.x` releases, the last series
> with direct Educates support and limited to `pkg.internal/v1beta2`.

## Documentation

Use the [documentation site](https://provider-datalab.versioneer.at/).
Select your installed package version in the documentation site's version menu.
The [overview](docs/overview.md) explains the host and virtual clusters and their
Kubernetes APIs.
Platform operators start with [Installation](docs/how-to-guides/installation.md).
For application access, use [Access a virtual cluster](docs/how-to-guides/vcluster-access.md)
and [Run your first workload](docs/tutorials/first-workload.md).
Use the [API reference](docs/reference-guides/api.md) to look up resource fields.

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
