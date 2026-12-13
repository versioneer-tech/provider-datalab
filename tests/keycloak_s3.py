# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check shared export scopes with two Datalabs and a separate login client."""

from copy import deepcopy
from pathlib import Path
from urllib.parse import urlencode

import yaml

from render import environment, render


def export_resources(args):
    env = environment()
    env['data'].update(packageR={'enabled': False}, registry={'enabled': False})
    env['data']['iam'].update(realm='test-refresh', s3ExportsScopeRef={'name': 'demo-s3-exports', 'namespace': 'workspace'})
    labs = {}
    for name in ('demo-joe', 'demo-jim'):
        source = {'apiVersion': 'versioneer.at/v1', 'kind': 'Datalab',
                  'metadata': {'name': name, 'namespace': 'workspace'},
                  'spec': {'users': [], 'vclusters': {'vc0': {}}, 's3': {'exports': {
                      export: {'source': {'bucket': name + '-bucket', 'prefix': export + '/'}}
                      for export in ('shared', 'imagery')}}}}
        source['spec']['s3']['exports']['public'] = {
            'public': True, 'source': {'bucket': name + '-bucket', 'prefix': 'public/'}}
        desired = render(args, env, source, [])
        assert {value['spec']['forProvider']['name'] for value in desired.values()
                if value['kind'] == 'Role' and value['spec']['forProvider']['name'].startswith('s3_')} == {
                    's3_shared', 's3_imagery'}
        assert not any(value['kind'] == 'ClientScope' and value['spec']['forProvider']['name'].endswith(':s3_public')
                       for value in desired.values())
        bindings = {key: value for key, value in desired.items()
                    if key.startswith(('keycloak-s3-export-role-', 'keycloak-s3-export-claims-'))}
        assert len(bindings) == 3
        assert not any(value['kind'] == 'ClientScope' and value['spec']['forProvider']['name'] == 's3_exports'
                       for value in desired.values()), 'A Datalab owns the platform scope'
        observed = deepcopy(list(desired.values()))
        for value in observed:
            value['status'] = {'conditions': [{'type': kind, 'status': 'True'} for kind in ('Ready', 'Synced')]}
            if value['metadata']['annotations']['crossplane.io/composition-resource-name'] in bindings:
                value['status'] = {}
        pending = render(args, env, source, observed)
        assert next(value['spec']['forProvider']['standardTokenExchangeEnabled'] for value in pending.values()
                    if value['kind'] == 'Client'), 'Pending export bindings blocked native exchange'
        source['spec']['s3']['exports'] = {}
        removed = render(args, env, source, [])
        assert not bindings.keys() & removed.keys(), 'Removed exports retained shared bindings'
        labs[name] = {key: value for key, value in desired.items()
                      if value['kind'] in ('Client', 'Role') or key in bindings}
    resources = [value for lab in labs.values() for value in lab.values()]
    identities = [(value['kind'], value['metadata']['name']) for value in resources]
    assert len(identities) == len(set(identities)), 'Datalab bindings have colliding names'
    print('PASS export bindings have separate owners and names; pending bindings preserve native exchange', flush=True)
    return labs


def verify_s3_exports(call, claims, admin, labs):
    base = '/admin/realms/test-refresh'

    def request(path, body=None, method=None):
        status, value = call(base + path, token=admin, body=body,
                             method=method or ('POST' if body is not None else 'GET'))
        assert status in (200, 201, 204), (method, path, status)
        return value

    bootstrap = list(yaml.safe_load_all(Path('examples/s3-export-scope.yaml').read_text()))
    scope = next(value['spec']['forProvider'] for value in bootstrap if value['kind'] == 'ClientScope')
    assert scope['includeInTokenScope'] is True
    mapper = next(value['spec']['forProvider'] for value in bootstrap if value['kind'] == 'ProtocolMapper')
    fields = ('name', 'protocol', 'protocolMapper', 'config')
    request('/client-scopes', {'name': scope['name'], 'protocol': 'openid-connect',
                              'attributes': {'include.in.token.scope': 'true'},
                              'protocolMappers': [{key: mapper[key] for key in fields}]})
    scopes = request('/client-scopes')
    shared = [value for value in scopes if value['name'] == 's3_exports']
    assert len(shared) == 1
    shared_path = '/client-scopes/' + shared[0]['id']
    assert not any(value['name'] == 's3_exports' for value in request('/default-default-client-scopes'))
    clients, roles, mappers = {}, {}, {}
    for name, resources in labs.items():
        request('/clients', {'clientId': name, 'protocol': 'openid-connect', 'publicClient': True,
                             'fullScopeAllowed': False, 'protocolMappers': []})
        clients[name] = request('/clients?' + urlencode({'clientId': name}))[0]['id']
        client_path = '/clients/' + clients[name]
        roles[name] = {}
        role_names = {value['metadata']['name']: value['spec']['forProvider']['name']
                      for value in resources.values() if value['kind'] == 'Role'}
        for role in [*role_names.values(), 's3_undeclared', 's3_public']:
            request(client_path + '/roles', {'name': role})
            roles[name][role] = request(client_path + '/roles/' + role)
        mappers[name] = []
        for value in resources.values():
            config = value['spec']['forProvider']
            if value['kind'] == 'RoleMapper':
                role = role_names[config['roleIdRef']['name']]
                request(shared_path + '/scope-mappings/clients/' + clients[name], [roles[name][role]])
            elif value['kind'] == 'ProtocolMapper':
                request(shared_path + '/protocol-mappers/models', {key: config[key] for key in fields})
                mappers[name].append(config['name'])

    app = 'demo-export-consumer'
    request('/clients', {'clientId': app, 'protocol': 'openid-connect', 'publicClient': True,
                         'directAccessGrantsEnabled': True, 'fullScopeAllowed': False,
                         'defaultClientScopes': ['basic'], 'optionalClientScopes': ['s3_exports'], 'protocolMappers': []})
    consumer = request('/clients?' + urlencode({'clientId': app}))[0]
    consumer_path = '/clients/' + consumer['id']
    assert consumer['fullScopeAllowed'] is False
    request(consumer_path + '/roles', {'name': 'reader'})
    reader = request(consumer_path + '/roles/reader')
    request('/client-scopes', {'name': 'app_access', 'protocol': 'openid-connect', 'protocolMappers': [
        {'name': 'app-audience', 'protocol': 'openid-connect', 'protocolMapper': 'oidc-audience-mapper',
         'config': {'included.custom.audience': 'demo-api', 'access.token.claim': 'true'}},
        {'name': 'app-roles', 'protocol': 'openid-connect', 'protocolMapper': 'oidc-usermodel-client-role-mapper',
         'config': {'usermodel.clientRoleMapping.clientId': app, 'claim.name': 'resource_access.' + app + '.roles',
                    'access.token.claim': 'true', 'multivalued': 'true', 'jsonType.label': 'String'}}]})
    extra = next(value['id'] for value in request('/client-scopes') if value['name'] == 'app_access')
    request('/client-scopes/' + extra + '/scope-mappings/clients/' + consumer['id'], [reader])
    request(consumer_path + '/optional-client-scopes/' + extra, method='PUT')
    users = {}
    for name in ('joe', 'john', 'jim', 'jane'):
        username = name
        request('/users', {'username': username, 'enabled': True, 'emailVerified': True,
                           'firstName': name.title(), 'lastName': 'Export', 'email': username + '@example.test',
                           'credentials': [{'type': 'password', 'value': 'demo-password', 'temporary': False}]})
        users[name] = request('/users?' + urlencode({'username': username}))[0]['id']

    def grant(user, client, names):
        request('/users/' + users[user] + '/role-mappings/clients/' + clients[client],
                [roles[client][name] for name in names])

    grant('joe', 'demo-joe', ['s3_shared', 's3_undeclared', 's3_public', 'ws_admin', 'vclusters_vc0_cluster-admin'])
    grant('joe', 'demo-jim', ['s3_imagery', 'ws_api'])
    grant('jim', 'demo-joe', ['s3_shared'])
    request('/users/' + users['joe'] + '/role-mappings/clients/' + consumer['id'], [reader])
    request('/groups', {'name': 'demo-export-group'})
    group = next(value['id'] for value in request('/groups') if value['name'] == 'demo-export-group')
    request('/groups/' + group + '/role-mappings/clients/' + clients['demo-joe'], [roles['demo-joe']['s3_shared']])
    request('/users/' + users['john'] + '/groups/' + group, method='PUT')
    request('/roles', {'name': 'demo-export-composite', 'composite': True})
    composite = request('/roles/demo-export-composite')
    request('/roles/demo-export-composite/composites', [roles['demo-jim']['s3_imagery']])
    request('/users/' + users['john'] + '/role-mappings/realm', [composite])

    def login(user, selected):
        status, result = call('/realms/test-refresh/protocol/openid-connect/token', {
            'grant_type': 'password', 'client_id': app, 'username': user,
            'password': 'demo-password', 'scope': 'openid ' + selected})
        assert status == 200, (user, selected, status)
        return claims(result['access_token'])

    def check(user, selected, expected):
        token = login(user, selected)
        actual = {name: set(value['roles']) for name, value in token.get('resource_access', {}).items()}
        assert actual == expected, (user, selected, actual)
        audience = token.get('aud', [])
        audience = {audience} if isinstance(audience, str) else set(audience)
        assert audience & labs.keys() == expected.keys() & labs.keys(), (user, audience)
        if expected.keys() & labs.keys():
            assert 's3_exports' in token['scope'].split()
        return audience

    both = {'demo-joe': {'s3_shared'}, 'demo-jim': {'s3_imagery'}}
    for user in users:
        check(user, '', {})
    check('joe', 's3_exports', both)
    check('john', 's3_exports', both)
    check('jim', 's3_exports', {'demo-joe': {'s3_shared'}})
    check('jane', 's3_exports', {})
    assert not request('/users/' + users['jane'] + '/role-mappings/clients/' + clients['demo-joe'])
    assert not request('/users/' + users['jane'] + '/role-mappings/clients/' + clients['demo-jim'])
    grant('jane', 'demo-joe', ['ws_access', 'ws_admin'])
    grant('jane', 'demo-jim', ['ws_api'])
    check('jane', 's3_exports', {})
    baseline = check('joe', 'app_access', {app: {'reader'}})
    combined = check('joe', 'app_access s3_exports', {**both, app: {'reader'}})
    assert baseline <= combined and 'demo-api' in combined, 'Export scope removed another scope audience'
    print('PASS s3_exports selects held declared roles, including group and composite grants, with conditional audiences', flush=True)
    print('PASS s3_exports preserves other scope roles and audiences and grants no roles', flush=True)
    print('PASS public exports, unrelated roles, and workspace-only users add no export claims', flush=True)
    for value in request(shared_path + '/protocol-mappers/models'):
        if value['name'] in mappers['demo-joe']:
            request(shared_path + '/protocol-mappers/models/' + value['id'], method='DELETE')
    request('/clients/' + clients['demo-joe'], method='DELETE')
    check('joe', 's3_exports', {'demo-jim': {'s3_imagery'}})
    assert request(shared_path)['name'] == 's3_exports'
    print('PASS removing one Datalab preserves the shared scope and the other Datalab bindings', flush=True)
