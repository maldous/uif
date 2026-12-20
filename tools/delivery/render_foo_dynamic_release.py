#!/usr/bin/env python3
"""Stage exact Foo overlays and their rollback bytes; never install or run them.

Input JSON contains independently recorded pins and exact source locations.
The current protected launcher is the template, rather than a dated snapshot.
No credentials, account identities, originals or database records are generated.
"""
import argparse
import ast
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import sys


def digest(raw):
    return sha256(raw).hexdigest()


def pinned(path, expected):
    raw = Path(path).read_bytes()
    if not re.fullmatch('[0-9a-f]{64}', expected) or digest(raw) != expected:
        raise ValueError('Release input differs from independently recorded pin: ' + str(path))
    return raw


def once(text, before, after):
    if text.count(before) != 1:
        raise ValueError('Selected launcher has an unknown or ambiguous release anchor')
    return text.replace(before, after, 1)


def selected_site(launcher):
    found = []
    for node in ast.walk(ast.parse(launcher)):
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name) and node.targets[0].id == '_mixed_site'):
            call = node.value
            if (not isinstance(call, ast.Call) or not isinstance(call.func, ast.Name)
                    or call.func.id != '_module_bytes' or call.keywords or len(call.args) != 2
                    or not all(isinstance(v, ast.Constant) and type(v.value) is str for v in call.args)):
                raise ValueError('Selected Assess call is not literal')
            found.append(tuple(v.value for v in call.args))
    if len(found) != 1 or not re.fullmatch('ordinary_assessment_site[.][a-z0-9_-]+[.]py', found[0][0]):
        raise ValueError('Expected one literal selected Assess module')
    return found[0]


def _rebind_adapter(text, relative, prior, successor):
    """Update only recognized explicit adapter assertions, never arbitrary literals."""
    name = Path(relative).stem
    if relative.startswith('stokowski_cloudflare/') and name in {
            'native_composition', 'remote_authority', 'remote_source', 'native', 'turn', 'launcher'}:
        anchor = f'("{name}", {prior!r})'
        text = once(text, anchor, f'("{name}", {successor!r})')
        if name == 'launcher':
            text = once(text, f'!= "{prior}"):', f'!= "{successor}"):')
    # Refuse a remaining known preimage rather than silently bypass its assertion.
    if prior != successor and prior in text:
        raise ValueError('Unresolved launcher protection pin for ' + relative)
    return text


def stage_declarations(record):
    if type(record) is not dict or set(record) != {'schema','states'} or record['schema']!='uif.native-stage-policies/1':
        raise ValueError('Unknown owner stage declaration schema')
    result=record['states']
    if type(result) is not dict or not result:
        raise ValueError('Empty owner stage declarations')
    for name,policy in result.items():
        if (not re.fullmatch('[a-zA-Z0-9_.:-]+',name) or type(policy) is not dict
                or set(policy) != {'role','required_capabilities','legacy'}
                or policy['role'] not in {'assess','author','review','publish'} or policy['legacy'] is not False
                or type(policy['required_capabilities']) is not list
                or any(type(cap) is not str or not re.fullmatch('[a-zA-Z0-9_.:-]+',cap) for cap in policy['required_capabilities'])
                or len(set(policy['required_capabilities']))!=len(policy['required_capabilities'])):
            raise ValueError('Invalid owner stage declaration')
    return result


def render_uif_cap(payload):
    """Add only the supported UIF project cap, retaining all other source bytes."""
    def unique(pairs):
        value={}
        for key,item in pairs:
            if key in value: raise ValueError('Duplicate workflow key')
            value[key]=item
        return value
    before=json.loads(payload,object_pairs_hook=unique)
    projects=before.get('projects')
    if type(projects) is not list or len([p for p in projects if p.get('name')=='UIF'])!=1:
        raise ValueError('Expected exactly one actual UIF project')
    project=next(p for p in projects if p['name']=='UIF')
    if 'max_concurrent' in project:
        if project['max_concurrent']==1 and type(project['max_concurrent']) is int: return payload
        raise ValueError('Existing UIF cap requires separately reviewed replacement')
    text=payload.decode()
    pattern=re.compile(r'^(?P<indent> +)"name": "UIF",$',re.MULTILINE)
    text,count=pattern.subn(lambda m:m.group(0)+'\n'+m['indent']+'"max_concurrent": 1,',text)
    if count!=1:raise ValueError('Unknown UIF project source anchor')
    after=json.loads(text,object_pairs_hook=unique)
    selected=next(p for p in after['projects'] if p['name']=='UIF')
    if selected.pop('max_concurrent')!=1 or after!=before:
        raise ValueError('Workflow cap changed unrelated configuration')
    return text.encode()


def bind_workflow_pin(launcher,before,after,path):
    text=launcher.decode();matches=[]
    for node in ast.walk(ast.parse(text)):
        if (isinstance(node,ast.Compare) and len(node.ops)==1 and isinstance(node.ops[0],ast.NotEq)
                and len(node.comparators)==1 and isinstance(node.comparators[0],ast.Constant)):
            left=ast.unparse(node.left)
            if '_CHash.sha256(_CRaw(Path(' in left and repr(path) in left:
                matches.append(node)
    if len(matches)!=1 or matches[0].comparators[0].value!=digest(before):
        raise ValueError('Actual protected workflow pin differs')
    node=matches[0];segment=ast.get_source_segment(text,node)
    literal=ast.get_source_segment(text,node.comparators[0])
    return once(text,segment,segment.replace(literal,repr(digest(after)),1)).encode()


def preserve_selected_site(payload, expected, modules):
    """Preserve the real optional-provider site; rebind only explicit package checks.

    Unlike the v8 migration, this never replays an older owner-site renderer.
    Each changed pin is checked against the exact installed predecessor member.
    """
    if digest(payload)!=expected or len(payload)>128*1024:
        raise ValueError('Selected optional-provider site pin differs')
    source=payload.decode()
    if not re.match(r'# Rendered optional-provider successor; predecessor sha256: [0-9a-f]{64}\n',source):
        raise ValueError('Expected already selected optional-provider site')
    if any(token in source for token in ('OWNER_CREDENTIAL_EPOCH','OWNER_OPENAI_ORG','OWNER_OPENAI_PROJECT')):
        raise ValueError('Redacted historical owner source is not selected input')
    tree=ast.parse(source)
    entries=[node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name=='install_assessment']
    if len(entries)!=1 or not {'project_scope','native_stage_policies','author_runtime'}<=set(
            argument.arg for argument in entries[0].args.kwonlyargs):
        raise ValueError('Unknown selected optional-provider startup contract')
    aliases={'provider_pool.py':'_pool','stokowski_mixed_routing.py':'_mixed',
             'stokowski_foo_openai_assess_feed.py':'_openai_feed',
             'stokowski_foo_stock_catalogue.py':'_stock_catalogue',
             'stokowski_native_assess_recovery.py':'_assess_recovery'}
    for name,alias in aliases.items():
        if name not in modules or modules[name][0]==modules[name][1]:
            continue
        before,after=modules[name]
        if before is None:
            raise ValueError('Selected site rebind requires actual installed module preimage')
        expected_left=f'_hash.sha256(Path({alias}.__file__).read_bytes()).hexdigest()'
        matches=[node for node in ast.walk(ast.parse(source)) if isinstance(node,ast.Compare)
                 and len(node.ops)==1 and isinstance(node.ops[0],ast.NotEq)
                 and ast.unparse(node.left)==expected_left]
        if (len(matches)!=1 or not isinstance(matches[0].comparators[0],ast.Constant)
                or matches[0].comparators[0].value!=digest(before)):
            raise ValueError('Selected package protection pin differs: '+name)
        node=matches[0];segment=ast.get_source_segment(source,node)
        prior_literal=ast.get_source_segment(source,node.comparators[0])
        source=once(source,segment,segment.replace(prior_literal,repr(digest(after)),1))
    compile(source,'<selected optional-provider successor>','exec')
    return source.encode()


def selected_scopes(launcher):
    """Read only literal scope projections from the already selected launcher."""
    project=[];stock=[]
    for node in ast.walk(ast.parse(launcher)):
        if (isinstance(node,ast.Assign) and len(node.targets)==1 and isinstance(node.targets[0],ast.Name)
                and node.targets[0].id=='_assessment_options' and isinstance(node.value,ast.Dict)):
            for key,value in zip(node.value.keys,node.value.values):
                if isinstance(key,ast.Constant) and key.value=='project_scope':
                    project.append(ast.literal_eval(value))
        if (isinstance(node,ast.Call) and isinstance(node.func,ast.Subscript)
                and isinstance(node.func.value,ast.Name) and node.func.value.id=='_dedicated'
                and isinstance(node.func.slice,ast.Constant) and node.func.slice.value=='build_assessor'):
            value=node.args[1] if len(node.args)==2 else None
            if (not isinstance(value,ast.Call) or ast.unparse(value.func)!='__import__("types").SimpleNamespace'
                    and ast.unparse(value.func)!="__import__('types').SimpleNamespace"
                    or value.args or len(value.keywords)!=1 or value.keywords[0].arg is not None):
                raise ValueError('Unknown selected independent stock scope projection')
            stock.append(ast.literal_eval(value.keywords[0].value))
    if len(project)!=1 or len(stock)!=1 or project[0]!=stock[0]:
        raise ValueError('Selected project/stock scope projections differ or are ambiguous')
    return project[0]


def metadata(path):
    info=path.lstat()
    try: acl=os.getxattr(path,'system.posix_acl_access',follow_symlinks=False).hex()
    except OSError as exc:
        import errno
        if exc.errno not in (errno.ENODATA,errno.ENOTSUP): raise
        acl=None
    return {'uid':info.st_uid,'gid':info.st_gid,'mode':stat.S_IMODE(info.st_mode),'acl':acl}


def render(launcher, selection, predecessor_site, successor_site, *, site_name,
           modules=None, stock_scope=None, policies=None, metadata_by_target=None, normal_with_assess=False,
           delivery_owner_source=None, delivery_owner_sha256=None, project_scope=None, preconfigured=False, workflow=None):
    """Return immutable forward/rollback members plus per-effect hashes.

    modules maps package-relative filenames to (installed bytes or None, successor).
    stock_scope is an existing independently pinned scope record or None. It grants
    no account/claim: the installed stock helper still verifies the live binding.
    """
    modules = modules or {}
    metadata_by_target = metadata_by_target or {}
    record = json.loads(selection)
    if (record.get('schema') != 'uif.stokowski-commissioned-normal/1'
            or record.get('unit') != 'stokowski-foo.service' or record.get('mode') != 'normal'
            or record.get('launcher_sha256') != digest(launcher)):
        raise ValueError('Exact commissioned launcher and selection do not match')
    if not re.fullmatch('ordinary_assessment_site[.][a-z0-9_-]+[.]py', site_name):
        raise ValueError('Unsafe successor Assess basename')
    text = launcher.decode()
    prior_name, prior_pin = selected_site(text)
    if digest(predecessor_site) != prior_pin or site_name == prior_name:
        raise ValueError('Selected Assess preimage differs or successor overwrites predecessor')
    # Change only the selected load. Earlier baseline loads remain exact originals.
    call = re.compile(r"_mixed_site = _module_bytes\((['\"])" + re.escape(prior_name)
                      + r"\1, (['\"])" + prior_pin + r"\2\)")
    text, count = call.subn("_mixed_site = _module_bytes(" + repr(site_name) + ", "
                          + repr(digest(successor_site)) + ")", text)
    if count != 1:
        raise ValueError('Unknown selected Assess expression')
    if type(preconfigured) is not bool:
        raise ValueError('Explicit selected-site mode required')
    identity=project_scope if project_scope is not None else stock_scope
    if preconfigured:
        selected_identity=selected_scopes(text)
        if identity is not None and selected_identity!=identity:
            raise ValueError('Independent scope differs from selected predecessor')
        if stock_scope is not None and selected_identity!=stock_scope:
            raise ValueError('Stock scope differs from selected predecessor')
        identity=selected_identity
    if identity is not None:
        if (type(identity) is not dict or set(identity)!={'workspace_id','project_id','repository'}
                or identity['repository']!='maldous/uif'
                or any(type(v) is not str or not v for v in identity.values())
                or stock_scope is not None and identity!=stock_scope):
            raise ValueError('Independent project scope and stock predecessor scope differ')
        if not preconfigured:
            text=once(text,'_assessment_options = {"composition": _RemoteComposition}',
                      '_assessment_options = {"composition": _RemoteComposition, "project_scope": '+repr(identity)+'}')
    stock_call = '_RemoteComposition.managed_codex, _lineage["existing_lineage"](), max_turn_seconds=60)'
    if stock_scope is None:
        # A subscription identity is not a project scope. Only this route is held.
        stock_replacement = ('_RemoteComposition.managed_codex, '
            '(_ for _ in ()).throw(ValueError("stock_project_scope_unavailable")), max_turn_seconds=60)')
    else:
        if (type(stock_scope) is not dict or set(stock_scope) != {'workspace_id', 'project_id', 'repository'}
                or stock_scope['repository'] != 'maldous/uif'
                or any(type(v) is not str or not v for v in stock_scope.values())):
            raise ValueError('Expected existing enrolled stock project scope')
        stock_replacement = ('_RemoteComposition.managed_codex, '
            '__import__("types").SimpleNamespace(**' + repr(stock_scope) + '), max_turn_seconds=60)')
    if not preconfigured:
        text = once(text, stock_call, stock_replacement)
    if type(normal_with_assess) is not bool:
        raise ValueError('Explicit normal lifecycle selection required')
    if normal_with_assess:
        text=once(text,'**_launch_options, assess_only=True, **_author_options,',
                  '**_launch_options, assess_only=False, allow_assess_admission=True, **_author_options,')
    if policies is not None:
        declarations=stage_declarations(policies)
        before='        _enrolled = _site["install_assessment"](\n'
        mapping=', '.join(repr(name)+': _StagePolicy('+repr(p['role'])+', frozenset('+repr(p['required_capabilities'])+'), False)'
                          for name,p in sorted(declarations.items()))
        text=once(text,before,'        from uif.stokowski_native_provider_runner import NativeStagePolicy as _StagePolicy\n'
                  +'        _assessment_options["native_stage_policies"] = {'+mapping+'}\n'+before)
    output = {}
    effects = []
    stage = record['stage']
    if not re.fullmatch('/opt/uif-stokowski/[a-z0-9.-]+', stage):
        raise ValueError('Unexpected commissioned stage')

    def member(key, target, before, after):
        output['forward/' + key] = after
        if before is not None:
            output['rollback/' + key] = before
        prior_meta=metadata_by_target.get(target) if before is not None else None
        next_meta=prior_meta if before is not None else {'uid':0,'gid':1000 if key.startswith('assess/') else 0,
                                                       'mode':0o440 if key.startswith('assess/') else 0o444,'acl':None}
        effects.append({'member': key, 'target': target, 'before_metadata':prior_meta,'after_metadata':next_meta,
                        'before_sha256': digest(before) if before is not None else None,
                        'after_sha256': digest(after), 'rollback': 'restore-preimage' if before is not None else 'restore-verified-absence'})

    for relative, (before, after) in sorted(modules.items()):
        if (not re.fullmatch('[a-zA-Z0-9_/]+[.]py', relative)
                or '..' in Path(relative).parts or relative.startswith('/')):
            raise ValueError('Unsafe package member')
        compile(after, relative, 'exec')
        if before is not None and before != after:
            text = _rebind_adapter(text, relative, digest(before), digest(after))
        member('package/' + relative, stage + '/venv/lib/python3.12/site-packages/uif/' + relative, before, after)
    compile(text, 'launch.py', 'exec')
    if (delivery_owner_source is None)!=(delivery_owner_sha256 is None):
        raise ValueError('Both independent delivery owner source and pin required')
    if delivery_owner_source is not None:
        if (type(delivery_owner_source) is not bytes or len(delivery_owner_source)>90000
                or digest(delivery_owner_source)!=delivery_owner_sha256):
            raise ValueError('Delivery owner source differs from its reviewed pin')
        tree=ast.parse(delivery_owner_source)
        factories=[node for node in tree.body if isinstance(node,ast.FunctionDef)
                   and node.name=='build_foo_delivery_ports']
        if len(factories)!=1:
            raise ValueError('Expected one enrolled delivery owner factory')
        before='    if author_runtime is None:\n'
        loader=f'''    # Selected independent delivery owner; no account/credential is invented.
    from hashlib import sha256 as _DeliveryHash
    from uif.stokowski_foo_delivery_site import FooDeliveryPorts as _FooDeliveryPorts
    _delivery_source = {delivery_owner_source!r}
    if _DeliveryHash(_delivery_source).hexdigest() != {delivery_owner_sha256!r}:
        raise ValueError("Enrolled delivery owner source pin changed")
    _delivery_owner = {{"__name__": "_uif_enrolled_delivery_owner"}}
    exec(compile(_delivery_source, "<enrolled Foo delivery owner>", "exec"), _delivery_owner)
    _delivery_ports = _delivery_owner["build_foo_delivery_ports"](
        composition=composition, orchestration=orchestrator, publication=publication, release=release)
    if type(_delivery_ports) is not _FooDeliveryPorts:
        raise ValueError("Enrolled delivery owner returned invalid typed ports")
    release = replace(release, delivery_ports=_delivery_ports)
'''
        successor_site=once(successor_site.decode(),before,loader+before).encode()
        # The outer selected load is bound to the final complete owner site.
        text=once(text,repr(digest(successor_site.replace(loader.encode(),b'',1))),repr(digest(successor_site)))
    compile(successor_site, site_name, 'exec')
    result = text.encode()
    if workflow is not None:
        before_workflow,after_workflow=workflow
        if render_uif_cap(before_workflow)!=after_workflow:
            raise ValueError('Workflow successor is not the exact supported one-slot cap')
        result=bind_workflow_pin(result,before_workflow,after_workflow,stage+'/workflow/workflow.yaml')
        member('workflow/workflow.yaml',stage+'/workflow/workflow.yaml',before_workflow,after_workflow)
    selected = dict(record, launcher_sha256=digest(result))
    member('launch.py', stage + '/launch.py', launcher, result)
    member('selection.json', '/var/lib/uif-stokowski/commissioned-normal/selection.json', selection,
           json.dumps(selected, sort_keys=True, separators=(',', ':')).encode())
    member('assess/' + site_name, '/opt/uif-stokowski/uif1359-local-maintenance-7d054c2/' + site_name,
           None, successor_site)
    output['rollback/selected-assess-predecessor.py'] = predecessor_site
    manifest = {'schema': 'uif.foo-dynamic-release/1', 'effects': effects,
                'selected_site_predecessor': {'name': prior_name, 'sha256': prior_pin},
                'stock_scope': ('preserved-selected-scope' if preconfigured else 'existing-pinned-scope' if stock_scope is not None else 'route-held-missing-independent-scope'),
                'preconfigured_selected_site':preconfigured,
                'uif_max_concurrent':1 if workflow is not None else None,
                'requires_coupled_installer':workflow is not None,
                'normal_with_assess':normal_with_assess,
                'release_kind':'normal-target' if normal_with_assess else 'paused-assess-incremental',
                'full_delivery_ready':False,
                'missing_legitimate_owners':((['writable-author-owner-site'] if '_author_site_pin = None' in text else [])
                    + (['independent-delivery-owner-package'] if delivery_owner_source is None else [])) if normal_with_assess else [],
                'delivery_owner_sha256':delivery_owner_sha256,
                'stage_declarations_sha256': digest(json.dumps(policies,sort_keys=True,separators=(',', ':')).encode()) if policies is not None else None,
                'project_scope_sha256': digest(json.dumps(identity, sort_keys=True, separators=(',', ':')).encode()) if identity is not None else None,
                'stock_scope_sha256': digest(json.dumps(stock_scope, sort_keys=True, separators=(',', ':')).encode()) if stock_scope is not None else None,
                'state_effects': False, 'installed': False,
                'preservation': 'no database, held original, pause, enrollment, credential or service-unit mutation'}
    output['manifest.json'] = json.dumps(manifest, sort_keys=True, indent=2).encode()
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inputs', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    cfg = json.loads(args.inputs.read_bytes())
    inputs = {key: pinned(**cfg[key]) for key in ('launcher', 'selection', 'assess_predecessor')}
    modules = {}
    for entry in cfg.get('modules', []):
        relative = entry['relative']
        if relative in modules:
            raise ValueError('Duplicate release member')
        installed = entry.get('installed')
        before = pinned(**installed) if installed is not None else None
        if installed is None and Path(entry['target']).exists():
            raise ValueError('New member target already exists')
        modules[relative] = (before, pinned(**entry['successor']))
    # Render from protected bytes, binding only the supported internal module pins.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
    from uif.stokowski_assessment_site_release import render_site
    sources = {Path(k).name: pair[1] for k, pair in modules.items() if Path(k).name in {
        'provider_pool.py', 'stokowski_mixed_routing.py', 'stokowski_foo_openai_assess_feed.py',
        'stokowski_foo_stock_catalogue.py', 'stokowski_native_assess_recovery.py'}}
    mode=cfg.get('assess_transform','v8-migration')
    if mode not in {'v8-migration','preserve-selected'}:
        raise ValueError('Unknown selected Assess transformation')
    preconfigured=mode=='preserve-selected'
    successor_site=(preserve_selected_site(inputs['assess_predecessor'],digest(inputs['assess_predecessor']),modules)
                    if preconfigured else render_site(inputs['assess_predecessor'], digest(inputs['assess_predecessor']), successor_sources=sources))
    delivery_source=pinned(**cfg['delivery_owner']) if cfg.get('delivery_owner') else None
    scope = json.loads(pinned(**cfg['stock_scope'])) if cfg.get('stock_scope') else None
    project_scope=json.loads(pinned(**cfg['project_scope'])) if cfg.get('project_scope') else scope
    policies=json.loads(pinned(**cfg['stage_declarations'])) if cfg.get('stage_declarations') else None
    workflow=None
    if 'uif_max_concurrent' in cfg:
        if cfg['uif_max_concurrent']!=1 or type(cfg['uif_max_concurrent']) is not int or 'workflow' not in cfg:
            raise ValueError('Only independently pinned UIF one-slot workflow is supported')
        before_workflow=pinned(**cfg['workflow']);workflow=(before_workflow,render_uif_cap(before_workflow))
    target_paths=[Path(cfg['launcher']['path']),Path(cfg['selection']['path'])]
    if workflow is not None:target_paths.append(Path(cfg['workflow']['path']))
    target_paths.extend(Path(e['target']) for e in cfg.get('modules',[]) if e.get('installed') is not None)
    metadata_by_target={str(p):metadata(p) for p in target_paths}
    out = render(inputs['launcher'], inputs['selection'], inputs['assess_predecessor'], successor_site,
                 site_name=cfg.get('site_name', 'ordinary_assessment_site.normal-v10.py' if preconfigured else 'ordinary_assessment_site.optional-v9.py'), modules=modules, stock_scope=scope,
                 policies=policies,metadata_by_target=metadata_by_target,normal_with_assess=cfg.get('normal_with_assess',False),
                 delivery_owner_source=delivery_source,delivery_owner_sha256=digest(delivery_source) if delivery_source is not None else None,project_scope=project_scope,preconfigured=preconfigured,workflow=workflow)
    # Create-only private stage, never writes the source/target paths.
    args.output.mkdir(mode=0o700)
    for relative, raw in out.items():
        target = args.output / relative
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(raw)
    print(json.dumps({'status': 'staged-not-installed', 'manifest_sha256': digest(out['manifest.json']),
                      'output': str(args.output)}, sort_keys=True))


if __name__ == '__main__':
    main()
