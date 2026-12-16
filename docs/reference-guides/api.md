<!-- Generated from xrd.yaml with scripts/build-api-docs.py. -->

# API Reference

Packages:

- [versioneer.at/v1](#versioneeratv1)

# versioneer.at/v1

Resource Types:

- [Datalab](#datalab)

## Datalab
<sup><sup>[↩ Parent](#versioneeratv1 )</sup></sup>

A Datalab is a tenant-facing, namespaced composite resource. It defines membership, data services, and virtual clusters.

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
      <td><b>apiVersion</b></td>
      <td>string</td>
      <td>versioneer.at/v1</td>
      <td>true</td>
      </tr>
      <tr>
      <td><b>kind</b></td>
      <td>string</td>
      <td>Datalab</td>
      <td>true</td>
      </tr>
      <tr>
      <td><b><a href="https://kubernetes.io/docs/reference/kubernetes-api/definitions/object-meta-v1-meta/">metadata</a></b></td>
      <td>object</td>
      <td>Refer to the Kubernetes API documentation for the fields of the `metadata` field.</td>
      <td>true</td>
      </tr><tr>
        <td><b><a href="#datalabspec">spec</a></b></td>
        <td>object</td>
        <td>
          Desired configuration of the datalab.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b><a href="#datalabstatus">status</a></b></td>
        <td>object</td>
        <td>
          Current observed state of the datalab.<br/>
        </td>
        <td>false</td>
      </tr></tbody>
</table>

### Datalab.spec
<sup><sup>[↩ Parent](#datalab)</sup></sup>

Desired configuration of the datalab.

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b>users</b></td>
        <td>[]string</td>
        <td>
          Existing Keycloak usernames in this Datalab. The first user is an administrator; all listed users receive workspace membership and configured service profiles.<br/>
          <br/>
            <i>Default</i>: []<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>environmentName</b></td>
        <td>string</td>
        <td>
          Optional EnvironmentConfig name. Use a lowercase DNS name with 1 to 63 characters. See the installation guide for selection rules. Minimum length: 1. Maximum length: 63. Pattern: <code>^[a-z0-9]([-a-z0-9]*[a-z0-9])?(\.[a-z0-9]([-a-z0-9]*[a-z0-9])?)*$</code>.<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b><a href="#datalabspecs3">s3</a></b></td>
        <td>object</td>
        <td>
          Read-only exports over HTTP and optional S3. Private exports have separate optional OAuth scopes. Without exports, no S3 server is created.<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b><a href="#datalabspecstoreskey">stores</a></b></td>
        <td>map[string]object</td>
        <td>
          Managed service instances keyed by name. Names below each instance select PostgreSQL databases, or Valkey key prefixes. Maximum entries: 100.<br/>
          <br/>
            <i>Validations</i>:<li>self.all(k, size(k) <= 63 && k.matches('^[a-z]([a-z0-9-]*[a-z0-9])?$')): Instance names must start with a lowercase letter, contain only lowercase letters, digits, or hyphens, end with a letter or digit, and have at most 63 characters.</li>
            <i>Default</i>: map[]<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b><a href="#datalabspecuseroverrideskey">userOverrides</a></b></td>
        <td>map[string]object</td>
        <td>
          Optional per-user override configuration.
<br/>
          <br/>
            <i>Default</i>: map[]<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b><a href="#datalabspecvclusterskey">vclusters</a></b></td>
        <td>map[string]object</td>
        <td>
          Virtual Kubernetes clusters keyed by instance name. Maximum entries: 20.<br/>
          <br/>
            <i>Validations</i>:<li>self.all(k, size(k) <= 63 && k.matches('^[a-z]([a-z0-9-]*[a-z0-9])?$')): Instance names must start with a lowercase letter, contain only lowercase letters, digits, or hyphens, end with a letter or digit, and have at most 63 characters.</li>
            <i>Default</i>: map[]<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b><a href="#datalabspecvolumeskey">volumes</a></b></td>
        <td>map[string]object</td>
        <td>
          Named PVCs with optional CSI snapshots in the Datalab host namespace, independent of virtual clusters. Maximum entries: 50.<br/>
          <br/>
            <i>Validations</i>:<li>self.all(k, size(k) <= 40 && k.matches("^[a-z]([a-z0-9-]*[a-z0-9])?$")): Volume names must start with a lowercase letter, contain only lowercase letters, digits, or hyphens, end with a letter or digit, and have at most 40 characters.</li>
            <i>Default</i>: map[]<br/>
        </td>
        <td>false</td>
      </tr></tbody>
</table>

### Datalab.spec.s3
<sup><sup>[↩ Parent](#datalabspec)</sup></sup>

Read-only exports over HTTP and optional S3. Private exports have separate optional OAuth scopes. Without exports, no S3 server is created.

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b><a href="#datalabspecs3exportskey">exports</a></b></td>
        <td>map[string]object</td>
        <td>
          Export names and their read-only storage sources. Each name identifies an HTTP share and a virtual S3 bucket when the corresponding endpoint is enabled. Maximum entries: 20.<br/>
          <br/>
            <i>Validations</i>:<li>self.all(k, size(k) >= 3 && size(k) <= 40 && k.matches("^[a-z][a-z0-9-]*[a-z0-9]$")): Export names must use 3-40 lowercase letters, digits, or hyphens.</li><li>self.all(k, !(k in ["api", "oauth2", "static", "health", "metrics", "ping", "ready", "login", "share", "shares", "files", "settings"])): Export names must not use a reserved application route name.</li>
            <i>Default</i>: map[]<br/>
        </td>
        <td>false</td>
      </tr></tbody>
</table>

### Datalab.spec.s3.exports[key]
<sup><sup>[↩ Parent](#datalabspecs3)</sup></sup>

One read-only export with a fixed storage source. An export source cannot change. Add a new export name for a different source.

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b><a href="#datalabspecs3exportskeysource">source</a></b></td>
        <td>object</td>
        <td>
          Existing backend bucket and optional object-key prefix.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>catalogName</b></td>
        <td>string</td>
        <td>
          Optional relative path to a Parquet catalog inside the export source. Omit or leave empty to disable the STAC catalog endpoint.<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b>public</b></td>
        <td>boolean</td>
        <td>
          Permit anonymous HTTP and unsigned S3 reads. Private exports require the export role in a valid token.<br/>
          <br/>
            <i>Default</i>: false<br/>
        </td>
        <td>false</td>
      </tr></tbody>
</table>

### Datalab.spec.s3.exports[key].source
<sup><sup>[↩ Parent](#datalabspecs3exportskey)</sup></sup>

Existing backend bucket and optional object-key prefix.

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b>bucket</b></td>
        <td>string</td>
        <td>
          Backend S3 bucket readable with the Datalab storage credentials. Minimum length: 3. Maximum length: 63. Pattern: <code>^[a-z0-9][a-z0-9.-]*[a-z0-9]$</code>.<br/>
          <br/>
            <i>Validations</i>:<li>!self.contains("..") && !self.matches("^[0-9]+[.][0-9]+[.][0-9]+[.][0-9]+$"): Select an S3 bucket name, without consecutive dots or an IP address.</li>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>prefix</b></td>
        <td>string</td>
        <td>
          Backend object-key prefix omitted from client-visible keys. An empty value selects the whole bucket. Maximum length: 1024. Pattern: <code>^([^\\\x00-\x1f\x7f]*)$</code>.<br/>
          <br/>
            <i>Validations</i>:<li>self == "" || (!self.startsWith("/") && self.endsWith("/") && !self.contains("//") && self.split("/").all(p, p != "." && p != "..")): Use an empty prefix or a relative path ending in /, without empty or dot segments.</li>
            <i>Default</i>: <br/>
        </td>
        <td>false</td>
      </tr></tbody>
</table>

### Datalab.spec.stores[key]
<sup><sup>[↩ Parent](#datalabspec)</sup></sup>

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b>storage</b></td>
        <td>string</td>
        <td>
          Data volume size for this managed store, as a Kubernetes quantity such as 1Gi. Pattern: <code>^\+?([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][+-]?[0-9]+|[numkMGTPE]|[KMGTPE]i)?$</code>.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>type</b></td>
        <td>enum</td>
        <td>
          Service type, also used in status.connections.<br/>
          <br/>
            <i>Validations</i>:<li>self == oldSelf: Store type cannot change. Use a new instance name for another service type.</li>
            <i>Enum</i>: postgres, valkey<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>backups</b></td>
        <td>boolean</td>
        <td>
          Enable CSI snapshots. The environment sets the class, schedule, and retention. PostgreSQL pauses the instance; Valkey pauses writes and saves an RDB file. There is no point-in-time recovery.<br/>
          <br/>
            <i>Default</i>: false<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b>names</b></td>
        <td>[]string</td>
        <td>
          PostgreSQL database names, or Valkey key prefixes without the final colon. Defaults to one name, default. PostgreSQL names must produce distinct connection URL keys after lowercasing and replacing punctuation with underscores. Names share the instance credentials; Valkey prefixes are not an access boundary. Minimum items: 1. Maximum items: 100.<br/>
          <br/>
            <i>Default</i>: [default]<br/>
        </td>
        <td>false</td>
      </tr></tbody>
</table>

### Datalab.spec.userOverrides[key]
<sup><sup>[↩ Parent](#datalabspec)</sup></sup>

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b>grantedAt</b></td>
        <td>string</td>
        <td>
          RFC3339 timestamp indicating when the role became active.
<br/>
          <br/>
            <i>Format</i>: date-time<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b>role</b></td>
        <td>enum</td>
        <td>
          Assigned role for the user.<br/>
          <br/>
            <i>Enum</i>: admin, user<br/>
        </td>
        <td>false</td>
      </tr></tbody>
</table>

### Datalab.spec.vclusters[key]
<sup><sup>[↩ Parent](#datalabspec)</sup></sup>

Virtual Kubernetes clusters keyed by instance name.

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b><a href="#datalabspecvclusterskeygroupsindex">groups</a></b></td>
        <td>[]object</td>
        <td>
          Additional profiles granted to Datalab users, administrators, and the workspace service account. Each identity also receives the built-in cluster-admin profile. Optional scopes select each profile role in tokens. Maximum items: 20.<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b>hibernated</b></td>
        <td>boolean</td>
        <td>
          Stop this instance and its synced Pods. Keep its storage. Set false to resume from the host Datalab.<br/>
          <br/>
            <i>Default</i>: false<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b><a href="#datalabspecvclusterskeysecretbindingsindex">secretBindings</a></b></td>
        <td>[]object</td>
        <td>
          Datalab connection Secrets to sync into this virtual cluster. Maximum items: 100.<br/>
          <br/>
            <i>Default</i>: []<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b>storage</b></td>
        <td>string</td>
        <td>
          Control-plane PVC size. The environment default is used when omitted.<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b><a href="#datalabspecvclusterskeyvolumebindingsindex">volumeBindings</a></b></td>
        <td>[]object</td>
        <td>
          Named host volumes to expose as PVCs in this virtual cluster. Requires host mutating admission policies. Maximum items: 50.<br/>
          <br/>
            <i>Default</i>: []<br/>
        </td>
        <td>false</td>
      </tr></tbody>
</table>

### Datalab.spec.vclusters[key].groups[index]
<sup><sup>[↩ Parent](#datalabspecvclusterskey)</sup></sup>

cluster-admin requires namespace '*'; other roles require a namespace. The built-in cluster-admin profile cannot be changed.

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b>name</b></td>
        <td>string</td>
        <td>
          Profile name used for its Keycloak role and connection set. Maximum length: 40. Pattern: <code>^[a-z]([a-z0-9-]*[a-z0-9])?$</code>.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>namespace</b></td>
        <td>string</td>
        <td>
          Virtual namespace to create, or '*' for virtual cluster administration. Maximum length: 63. Pattern: <code>^(\*|[a-z]([a-z0-9-]*[a-z0-9])?)$</code>.<br/>
          <br/>
            <i>Validations</i>:<li>self != "default" && !self.startsWith("kube-"): Select a workload namespace, not a Kubernetes system namespace.</li>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>role</b></td>
        <td>enum</td>
        <td>
          Kubernetes ClusterRole granted to this profile.<br/>
          <br/>
            <i>Enum</i>: view, edit, admin, cluster-admin<br/>
        </td>
        <td>true</td>
      </tr></tbody>
</table>

### Datalab.spec.vclusters[key].secretBindings[index]
<sup><sup>[↩ Parent](#datalabspecvclusterskey)</sup></sup>

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b>name</b></td>
        <td>string</td>
        <td>
          Service instance, primary for storage, or a predefined custom Secret name. Maximum length: 253. Pattern: <code>^[a-z0-9]([-a-z0-9.]*[a-z0-9])?$</code>.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b><a href="#datalabspecvclusterskeysecretbindingsindextarget">target</a></b></td>
        <td>object</td>
        <td>
          Destination Secret in this virtual cluster.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>type</b></td>
        <td>enum</td>
        <td>
          Datalab connection type.<br/>
          <br/>
            <i>Enum</i>: s3, postgres, valkey, registry, custom<br/>
        </td>
        <td>true</td>
      </tr></tbody>
</table>

### Datalab.spec.vclusters[key].secretBindings[index].target
<sup><sup>[↩ Parent](#datalabspecvclusterskeysecretbindingsindex)</sup></sup>

Destination Secret in this virtual cluster.

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b>name</b></td>
        <td>string</td>
        <td>
          Secret name in the virtual namespace. The copy keeps the source data keys. Maximum length: 253. Pattern: <code>^[a-z0-9]([-a-z0-9.]*[a-z0-9])?$</code>.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>namespace</b></td>
        <td>string</td>
        <td>
          Virtual namespace to create for the Secret. Maximum length: 63. Pattern: <code>^[a-z]([a-z0-9-]*[a-z0-9])?$</code>.<br/>
        </td>
        <td>true</td>
      </tr></tbody>
</table>

### Datalab.spec.vclusters[key].volumeBindings[index]
<sup><sup>[↩ Parent](#datalabspecvclusterskey)</sup></sup>

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b>name</b></td>
        <td>string</td>
        <td>
          A name declared in spec.volumes. Maximum length: 40. Pattern: <code>^[a-z]([a-z0-9-]*[a-z0-9])?$</code>.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b><a href="#datalabspecvclusterskeyvolumebindingsindextarget">target</a></b></td>
        <td>object</td>
        <td>
          Virtual PVC backed by the named host volume, without a second storage allocation.<br/>
        </td>
        <td>true</td>
      </tr></tbody>
</table>

### Datalab.spec.vclusters[key].volumeBindings[index].target
<sup><sup>[↩ Parent](#datalabspecvclusterskeyvolumebindingsindex)</sup></sup>

Virtual PVC backed by the named host volume, without a second storage allocation.

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b>name</b></td>
        <td>string</td>
        <td>
          PVC name in the virtual namespace. Maximum length: 63. Pattern: <code>^[a-z]([a-z0-9-]*[a-z0-9])?$</code>.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>namespace</b></td>
        <td>string</td>
        <td>
          Virtual workload namespace to create for the PVC. Maximum length: 63. Pattern: <code>^[a-z]([a-z0-9-]*[a-z0-9])?$</code>.<br/>
          <br/>
            <i>Validations</i>:<li>!self.startsWith("kube-"): A volume binding must use a workload namespace.</li>
        </td>
        <td>true</td>
      </tr></tbody>
</table>

### Datalab.spec.volumes[key]
<sup><sup>[↩ Parent](#datalabspec)</sup></sup>

A volume restore source cannot change after creation.

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b>backups</b></td>
        <td>boolean</td>
        <td>
          Enable scheduled CSI snapshots. The environment sets the class, schedule, and retention.<br/>
          <br/>
            <i>Default</i>: false<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b>restoreFrom</b></td>
        <td>string</td>
        <td>
          Existing VolumeSnapshot in the Datalab host namespace to restore into this new volume. Maximum length: 253. Pattern: <code>^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$</code>.<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b>storage</b></td>
        <td>string</td>
        <td>
          Volume size. Defaults to the platform volume size, or 1Gi. Pattern: <code>^([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][+-]?[0-9]+|[EPTGMK]i|[EPTGMkmun])?$</code>.<br/>
        </td>
        <td>false</td>
      </tr></tbody>
</table>

### Datalab.status
<sup><sup>[↩ Parent](#datalab)</sup></sup>

Current observed state of the datalab.

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b><a href="#datalabstatusconnectionsindex">connections</a></b></td>
        <td>[]object</td>
        <td>
          Connection metadata for services and virtual clusters. Managed service and custom connections are ready when their published Secret in the Datalab namespace matches the available source. Readiness does not confirm delivery into a virtual cluster or caller authorization.<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b><a href="#datalabstatusdata">data</a></b></td>
        <td>object</td>
        <td>
          Workspace data browser availability and address, independent of declared exports.<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b><a href="#datalabstatusexportsindex">exports</a></b></td>
        <td>[]object</td>
        <td>
          Declared exports and their addresses, visibility, and readiness. Readiness checks current resources, not source data, catalog contents, or caller permission.<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b><a href="#datalabstatusoauth2index">oauth2</a></b></td>
        <td>[]object</td>
        <td>
          OAuth2 discovery by client ID. Contains metadata and Secret references only.<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b><a href="#datalabstatusvclustersindex">vclusters</a></b></td>
        <td>[]object</td>
        <td>
          Instance lifecycle state. Hibernated means the control plane and synced host Pods are gone.<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b><a href="#datalabstatusvolumesindex">volumes</a></b></td>
        <td>[]object</td>
        <td>
          Host PVC state and completed snapshot backups for each named volume.<br/>
        </td>
        <td>false</td>
      </tr></tbody>
</table>

### Datalab.status.connections[index]
<sup><sup>[↩ Parent](#datalabstatus)</sup></sup>

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b>name</b></td>
        <td>string</td>
        <td>
          Service instance name, primary for storage or registry, a custom Secret name, or vclusters.&lt;instance&gt;.&lt;group&gt; for a virtual cluster connection profile.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>ready</b></td>
        <td>boolean</td>
        <td>
          Whether this connection's source and required resources are current and ready. This does not confirm caller authorization or delivery into a virtual cluster.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b><a href="#datalabstatusconnectionsindexsecretref">secretRef</a></b></td>
        <td>object</td>
        <td>
          Secret with service credentials or public virtual cluster connection settings. Read its name and namespace from this reference.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>type</b></td>
        <td>enum</td>
        <td>
          Connection service or profile type. Select it together with name.<br/>
          <br/>
            <i>Enum</i>: s3, postgres, valkey, registry, custom, vcluster<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>endpoint</b></td>
        <td>string</td>
        <td>
          Address of the service or the virtual cluster's Kubernetes API. Managed stores can use separate host and port values in their connection Secrets.<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b>group</b></td>
        <td>string</td>
        <td>
          Virtual cluster connection profile name; present for vcluster connections.<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b>instance</b></td>
        <td>string</td>
        <td>
          Virtual cluster instance name; present for vcluster connections.<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b>names</b></td>
        <td>[]string</td>
        <td>
          Logical database names or Valkey key prefixes for a managed store instance.<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b>region</b></td>
        <td>string</td>
        <td>
          S3 region, when configured.<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b>role</b></td>
        <td>string</td>
        <td>
          Kubernetes ClusterRole granted to the virtual cluster connection profile.<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b>targetNamespace</b></td>
        <td>string</td>
        <td>
          Default virtual namespace for the profile, or '*' for cluster administration.<br/>
        </td>
        <td>false</td>
      </tr></tbody>
</table>

### Datalab.status.connections[index].secretRef
<sup><sup>[↩ Parent](#datalabstatusconnectionsindex)</sup></sup>

Secret with service credentials or public virtual cluster connection settings. Read its name and namespace from this reference.

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b>name</b></td>
        <td>string</td>
        <td>
          Connection Secret name; long generated names can be shortened with a hash.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>namespace</b></td>
        <td>string</td>
        <td>
          Namespace that contains the referenced Secret. Storage can refer directly to the configured source namespace.<br/>
        </td>
        <td>true</td>
      </tr></tbody>
</table>

### Datalab.status.data
<sup><sup>[↩ Parent](#datalabstatus)</sup></sup>

Workspace data browser availability and address, independent of declared exports.

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b>enabled</b></td>
        <td>boolean</td>
        <td>
          Whether the selected environment enables the data browser.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>readOnly</b></td>
        <td>boolean</td>
        <td>
          Configured browser read-only mode from packageR.readOnlyMount. Storage IAM can further restrict access.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>ready</b></td>
        <td>boolean</td>
        <td>
          Whether current browser resources and required identity resources report ready. Internal access can be ready without a URL. Does not verify public DNS, TLS, login, or storage permissions.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>url</b></td>
        <td>string</td>
        <td>
          HTTPS browser address when the browser and permanent HTTP routing are enabled. Published during provisioning; check ready before use.<br/>
          <br/>
            <i>Format</i>: uri<br/>
        </td>
        <td>false</td>
      </tr></tbody>
</table>

### Datalab.status.exports[index]
<sup><sup>[↩ Parent](#datalabstatus)</sup></sup>

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b>name</b></td>
        <td>string</td>
        <td>
          Export name from spec.s3.exports.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>public</b></td>
        <td>boolean</td>
        <td>
          Whether the export permits anonymous HTTP and unsigned S3 reads.<br/>
          <br/>
            <i>Default</i>: false<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>ready</b></td>
        <td>boolean</td>
        <td>
          Whether HTTP is ready and, when enabled, S3 is also ready. False when HTTP exposure is disabled.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b><a href="#datalabstatusexportsindexhttp">http</a></b></td>
        <td>object</td>
        <td>
          HTTP share settings. Present only when packageR and permanent HTTP routing are enabled.<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b><a href="#datalabstatusexportsindexs3">s3</a></b></td>
        <td>object</td>
        <td>
          Read-only S3 settings. Present only with packageR and external S3 Gateway routing enabled.<br/>
        </td>
        <td>false</td>
      </tr></tbody>
</table>

### Datalab.status.exports[index].http
<sup><sup>[↩ Parent](#datalabstatusexportsindex)</sup></sup>

HTTP share settings. Present only when packageR and permanent HTTP routing are enabled.

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b>ready</b></td>
        <td>boolean</td>
        <td>
          Whether current HTTP configuration, routing, workload, and required identity resources are ready.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>catalogUrl</b></td>
        <td>string</td>
        <td>
          STAC Collection address. Present only when the export sets a non-empty catalogName. Requires a valid Parquet catalog at that path inside the export source.<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b>shareUrl</b></td>
        <td>string</td>
        <td>
          HTTPS file browser address for this export.<br/>
        </td>
        <td>false</td>
      </tr></tbody>
</table>

### Datalab.status.exports[index].s3
<sup><sup>[↩ Parent](#datalabstatusexportsindex)</sup></sup>

Read-only S3 settings. Present only with packageR and external S3 Gateway routing enabled.

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b>bucket</b></td>
        <td>string</td>
        <td>
          Virtual bucket name. Object keys exclude the backend source prefix.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>endpointUrl</b></td>
        <td>string</td>
        <td>
          HTTPS S3 endpoint shared with the data browser hostname.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>ready</b></td>
        <td>boolean</td>
        <td>
          Whether current S3 configuration, routing, workload, and required identity resources are ready.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>region</b></td>
        <td>string</td>
        <td>
          Storage region, when configured.<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b>signingId</b></td>
        <td>string</td>
        <td>
          Public value used as both the S3 access key ID and secret access key. Private exports only; the caller must also supply an access token as the session token.<br/>
        </td>
        <td>false</td>
      </tr></tbody>
</table>

### Datalab.status.oauth2[index]
<sup><sup>[↩ Parent](#datalabstatus)</sup></sup>

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b>issuerUrl</b></td>
        <td>string</td>
        <td>
          Public OIDC issuer for this Datalab client.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>name</b></td>
        <td>string</td>
        <td>
          OAuth2 client ID.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>ready</b></td>
        <td>boolean</td>
        <td>
          Whether the observed client and source Secret are ready and their credentials match.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b><a href="#datalabstatusoauth2indexsecretref">secretRef</a></b></td>
        <td>object</td>
        <td>
          Source Secret with the Datalab OAuth client credentials. Read permission is required separately.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>type</b></td>
        <td>enum</td>
        <td>
          OAuth credential source type; always client.<br/>
          <br/>
            <i>Enum</i>: client<br/>
        </td>
        <td>true</td>
      </tr></tbody>
</table>

### Datalab.status.oauth2[index].secretRef
<sup><sup>[↩ Parent](#datalabstatusoauth2index)</sup></sup>

Source Secret with the Datalab OAuth client credentials. Read permission is required separately.

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b>name</b></td>
        <td>string</td>
        <td>
          OAuth client credential Secret name.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>namespace</b></td>
        <td>string</td>
        <td>
          Claim namespace that contains the OAuth client credential Secret.<br/>
        </td>
        <td>true</td>
      </tr></tbody>
</table>

### Datalab.status.vclusters[index]
<sup><sup>[↩ Parent](#datalabstatus)</sup></sup>

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b>message</b></td>
        <td>string</td>
        <td>
          Explanation of the current lifecycle phase or cleanup failure.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>name</b></td>
        <td>string</td>
        <td>
          Instance name from spec.vclusters.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>phase</b></td>
        <td>enum</td>
        <td>
          Observed lifecycle phase. Running confirms the control plane; connection readiness also checks routes and access.<br/>
          <br/>
            <i>Enum</i>: Starting, Running, Hibernating, Hibernated, Resuming, Failed<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>cleanupGeneration</b></td>
        <td>integer</td>
        <td>
          Datalab generation associated with the retained cleanup Job.<br/>
          <br/>
            <i>Format</i>: int64<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b>cleanupJob</b></td>
        <td>string</td>
        <td>
          Host Job that removes this instance's synced Pods during hibernation.<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b>observedGeneration</b></td>
        <td>integer</td>
        <td>
          Datalab generation evaluated for this lifecycle state. Compare it with metadata.generation before using the status.<br/>
          <br/>
            <i>Format</i>: int64<br/>
        </td>
        <td>false</td>
      </tr></tbody>
</table>

### Datalab.status.volumes[index]
<sup><sup>[↩ Parent](#datalabstatus)</sup></sup>

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b>name</b></td>
        <td>string</td>
        <td>
          Volume name from spec.volumes.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>phase</b></td>
        <td>enum</td>
        <td>
          Observed host PVC phase. WaitForFirstConsumer storage can remain Pending until a workload mounts it.<br/>
          <br/>
            <i>Enum</i>: Pending, Bound, Lost<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b><a href="#datalabstatusvolumesindexpvcref">pvcRef</a></b></td>
        <td>object</td>
        <td>
          Named host PVC, independent of virtual cluster state.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b><a href="#datalabstatusvolumesindexbackup">backup</a></b></td>
        <td>object</td>
        <td>
          Completed CSI snapshots for the current host PVC. Check failed backup Jobs separately.<br/>
        </td>
        <td>false</td>
      </tr></tbody>
</table>

### Datalab.status.volumes[index].pvcRef
<sup><sup>[↩ Parent](#datalabstatusvolumesindex)</sup></sup>

Named host PVC, independent of virtual cluster state.

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b>name</b></td>
        <td>string</td>
        <td>
          Host PVC name.<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>namespace</b></td>
        <td>string</td>
        <td>
          Datalab service namespace that contains the PVC.<br/>
        </td>
        <td>true</td>
      </tr></tbody>
</table>

### Datalab.status.volumes[index].backup
<sup><sup>[↩ Parent](#datalabstatusvolumesindex)</sup></sup>

Completed CSI snapshots for the current host PVC. Check failed backup Jobs separately.

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b>readySnapshots</b></td>
        <td>integer</td>
        <td>
          Ready snapshots for the current PVC UID, excluding snapshots being deleted.<br/>
          <br/>
            <i>Minimum</i>: 0<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>lastSuccessfulTime</b></td>
        <td>string</td>
        <td>
          Creation time of the latest ready snapshot. Absent until a snapshot is ready.<br/>
          <br/>
            <i>Format</i>: date-time<br/>
        </td>
        <td>false</td>
      </tr></tbody>
</table>
