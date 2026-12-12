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


def rebind_selected_author_site(text, *, predecessor, predecessor_sha256,
                                successor, successor_sha256):
    """Select one pinned Author site without changing incumbent bytes."""
    pattern = r"ordinary_author_runtime_site[.][a-z0-9_-]+[.]py"
    if (not all(type(v) is str and re.fullmatch(pattern, v) for v in (predecessor, successor))
            or predecessor == successor
            or not all(type(v) is str and re.fullmatch(r"[0-9a-f]{64}", v)
                       for v in (predecessor_sha256, successor_sha256))):
        raise ValueError("Expected distinct pinned Author site basenames")
    tree = ast.parse(text)
    def assigned(name):
        return [node.value for node in ast.walk(tree) if isinstance(node, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == name for t in node.targets)]
    pins = assigned("_author_site_pin")
    sites = assigned("_author_site")
    if (len(pins) != 1 or not isinstance(pins[0], ast.Constant) or pins[0].value != predecessor_sha256
            or len(sites) != 1 or not isinstance(sites[0], ast.Call)):
        raise ValueError("Selected Author owner does not match the recorded predecessor")
    site = sites[0]
    if (not isinstance(site.func, ast.Name) or site.func.id != "_module_bytes"
            or site.keywords or len(site.args) != 2
            or not isinstance(site.args[0], ast.Constant) or site.args[0].value != predecessor
            or not isinstance(site.args[1], ast.Name) or site.args[1].id != "_author_site_pin"):
        raise ValueError("Unknown selected Author module load")
    load_span = ast.get_source_segment(text, site)
    text = once(text, "_author_site_pin = " + ast.get_source_segment(text, pins[0]),
                "_author_site_pin = " + repr(successor_sha256))
    return once(text, load_span,
                "_module_bytes(" + repr(successor) + ", _author_site_pin)")


def rebind_selected_native_role(text, *, predecessor, predecessor_sha256,
                                successor, successor_sha256):
    """Swap the independently reviewed Native site while preserving its role manifest."""
    for path, pin in ((predecessor, predecessor_sha256), (successor, successor_sha256)):
        if (type(path) is not str or not re.fullmatch(r'/[A-Za-z0-9_./-]+[.]py', path)
                or '..' in Path(path).parts or type(pin) is not str
                or not re.fullmatch(r'[0-9a-f]{64}', pin)):
            raise ValueError('Expected exact Native site path and pin')
    if predecessor == successor:
        raise ValueError('Successor Native site must not overwrite its predecessor')
    calls = [node for node in ast.walk(ast.parse(text)) if isinstance(node, ast.Call)
             and isinstance(node.func, ast.Name) and node.func.id == 'serve_selected_native_role']
    if len(calls) != 1:
        raise ValueError('Expected one selected Native role call')
    call = calls[0]
    packed = [kv.value for kv in call.keywords if kv.arg is None]
    if call.args or len(packed) != 1 or len(call.keywords) != 2 or not isinstance(packed[0], ast.Dict):
        raise ValueError('Unknown selected Native role call')
    data = ast.literal_eval(packed[0])
    if (type(data) is not dict or set(data) != {
            'manifest', 'manifest_sha256', 'site', 'site_sha256', 'recovery_interval'}
            or len(packed[0].keys) != len(data)
            or (data['site'], data['site_sha256']) != (predecessor, predecessor_sha256)):
        raise ValueError('Selected Native owner does not match the recorded predecessor')
    span = ast.get_source_segment(text, packed[0])
    data.update(site=successor, site_sha256=successor_sha256)
    return once(text, span, repr(data))


def replace_selected_canary_filter(text, *, project, ready_aliases, selection_module_sha256):
    """Replace only the known outer tracker filter in the pinned predecessor."""
    from uuid import UUID
    if (not re.fullmatch(r'[a-f0-9]{64}', selection_module_sha256)
            or project != 'UIF' or type(ready_aliases) is not tuple
            or any(type(alias) is not str or not alias or alias != alias.strip() for alias in ready_aliases)):
        raise ValueError("Expected commissioned normal intake selection")
    tree = ast.parse(text)
    def known(nodes):
        if len(nodes) != 5:
            return False
        a, b, c, d, _ = map(ast.unparse, nodes)
        return (a == "import stokowski.linear as _CanaryLinear"
            and re.fullmatch(r"_scope_path = Path\('/[a-zA-Z0-9_./-]+/stokowski_native_intake_scope[.]py'\)", b)
            and re.fullmatch(r"if _CHash[.]sha256\(_CRaw\(_scope_path, 131072\)\)[.]hexdigest\(\) != '[a-f0-9]{64}':\n    raise ValueError\('Canary Native stage-scope module differs'\)", c)
            and d == "from uif.stokowski_native_intake_scope import install_native_intake_scope as _CanaryScope"
            and isinstance(nodes[-1], ast.Expr) and isinstance(nodes[-1].value, ast.Call)
            and isinstance(nodes[-1].value.func, ast.Name) and nodes[-1].value.func.id == "_CanaryScope")
    blocks = [node.body[i:i+5] for node in ast.walk(tree) if isinstance(node, ast.With)
              for i in range(len(node.body)) if known(node.body[i:i+5])]
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
             and isinstance(node.func, ast.Name) and node.func.id == "_CanaryScope"]
    if len(blocks) != 1 or len(calls) != 1:
        raise ValueError("Expected exactly one known selected canary intake block")
    call = calls[0]
    details = {kw.arg: ast.literal_eval(kw.value) for kw in call.keywords}
    if ([ast.unparse(arg) for arg in call.args] != ["orchestrator", "_CanaryLinear"]
            or len(call.keywords) != 2 or set(details) != {"project", "issues"}
            or details["project"] != project or type(details["issues"]) is not tuple
            or not details["issues"] or any(type(k) is not str or str(UUID(k)) != k for k in details["issues"])):
        raise ValueError("Unexpected selected canary intake arguments")
    first, last = blocks[0][0], blocks[0][-1]
    lines = text.splitlines(keepends=True)
    indent = " " * first.col_offset
    lines[first.lineno - 1:last.end_lineno] = [
        indent + "from uif.stokowski_foo_issue_selection import preserve_foo_startup_custody\n",
        indent + f"preserve_foo_startup_custody(orchestrator, {project!r})\n",
    ]
    text = "".join(lines)
    config = [node for node in ast.walk(ast.parse(text)) if isinstance(node, ast.Call)
              and isinstance(node.func, ast.Name) and node.func.id == "configure"
              and any(kw.arg == "ordinary_owner_admission" for kw in node.keywords)]
    if len(config) != 1 or any(kw.arg == "fresh_issue_selection" for kw in config[0].keywords):
        raise ValueError("Unknown selected Native admission configure call")
    node = config[0]
    before = ast.get_source_segment(text, node)
    source_path = ast.literal_eval(blocks[0][1].value.args[0])
    source_path = str(Path(source_path).with_name("stokowski_foo_issue_selection.py"))
    pad = " " * node.col_offset
    preface = (
        f"_fresh_intake_source = Path({source_path!r})\n{pad}"
        f"if _CHash.sha256(_CRaw(_fresh_intake_source, 131072)).hexdigest() != {selection_module_sha256!r}:\n"
        f"{pad}    raise ValueError('Selected Native intake module differs')\n{pad}"
        "from uif.stokowski_foo_issue_selection import FooFreshIssueSelection\n"
        f"{pad}"
    )
    after = before[:-1].rstrip().rstrip(',') + (
        f", fresh_issue_selection=FooFreshIssueSelection({project!r}, {ready_aliases!r}))"
    )
    result = once(text, before, preface + after)
    compile(result, '<normal native intake selection>', 'exec')
    return result


def _rebind_adapter(text, relative, prior, successor):
    """Update only recognized explicit adapter assertions, never arbitrary literals."""
    name = Path(relative).stem
    if relative.startswith('stokowski_cloudflare/') and name in {
            'native_composition', 'remote_authority', 'remote_source', 'native', 'turn', 'launcher'}:
        anchor = f'("{name}", {prior!r})'
        text = once(text, anchor, f'("{name}", {successor!r})')
        if name == 'launcher':
            text = once(text, f'!= "{prior}"):', f'!= "{successor}"):')
    if relative == 'stokowski_foo_author_runtime.py' and prior in text:
        anchor = f'if _CHash.sha256(_CRaw(_bridge_path, 131072)).hexdigest() != {prior!r}:'
        text = once(text, anchor, anchor.replace(prior, successor))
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


def _delivery_owner_loader(owner):
    return f'''    # Selected independent delivery owner; no account/credential is invented.
    from hashlib import sha256 as _DeliveryHash
    from uif.stokowski_foo_delivery_site import FooDeliveryPorts as _FooDeliveryPorts
    _delivery_source = {owner!r}
    if _DeliveryHash(_delivery_source).hexdigest() != {digest(owner)!r}:
        raise ValueError("Enrolled delivery owner source pin changed")
    _delivery_owner = {{"__name__": "_uif_enrolled_delivery_owner"}}
    exec(compile(_delivery_source, "<enrolled Foo delivery owner>", "exec"), _delivery_owner)
    _delivery_ports = _delivery_owner["build_foo_delivery_ports"](
        composition=composition, orchestration=orchestrator, publication=publication, release=release)
    if type(_delivery_ports) is not _FooDeliveryPorts:
        raise ValueError("Enrolled delivery owner returned invalid typed ports")
    release = replace(release, delivery_ports=_delivery_ports)
'''


def bind_delivery_owner(site, owner):
    """Replace the exact previous generated loader instead of running two owners."""
    source = site.decode()
    assignments = [node for node in ast.walk(ast.parse(source))
                   if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)
                   and node.id == "_delivery_source"]
    anchor = '    if author_runtime is None:\n'
    replacement = _delivery_owner_loader(owner)
    if not assignments:
        return once(source, anchor, replacement + anchor).encode()
    match = re.findall(r"^    _delivery_source = (.+)$", source, re.MULTILINE)
    if len(assignments) != 1 or len(match) != 1:
        raise ValueError("Unknown incumbent delivery owner loader")
    old_owner = ast.literal_eval(match[0])
    if type(old_owner) is not bytes:
        raise ValueError("Unknown incumbent delivery owner loader")
    return once(source, _delivery_owner_loader(old_owner) + anchor,
                replacement + anchor).encode()


def replace_selected_delivery_mount_guard(text):
    """Replace the known selected guard, not the underlying owner checks."""
    name = "_require_normal_canary_mounts"
    selected = [node for node in ast.walk(ast.parse(text)) if isinstance(node, ast.FunctionDef)
                and node.name == name]
    if not selected:
        return text
    if len(selected) != 1:
        raise ValueError("Ambiguous selected delivery mount guard")
    node = selected[0]
    body = ast.get_source_segment(text, node)
    if ('"_uif_canary_delivery_mount"' not in body or 'ProtectedNativeTerminalPort' not in body
            or '"_roster_mounted"' not in body or 'normal_delivery_ready' not in body):
        raise ValueError("Unknown selected delivery mount guard")
    old = ("    " + body + "\n    " + name + "()\n"
           '    print("UIF normal canary required Author and delivery hooks registered; provider admission still uses live observations", flush=True)')
    new = (
        '    from uif.stokowski_foo_normal_startup import FooNormalLauncherHooks\n'
        '    if _author_runtime is None or getattr(_author_runtime, "_roster_mounted", False) is not True:\n'
        '        raise ValueError("Required normal Author roster did not mount; intake is closed")\n'
        '    for _required in ("author_admission", "bind_author_dispatch", "settle_author_dispatch",\n'
        '                      "continue_author_dispatch", "normal_delivery_ready"):\n'
        '        if not callable(_author_options.get(_required)):\n'
        '            raise ValueError("Required normal Author hook is absent; intake is closed")\n'
        '    _normal_launcher = getattr(_RemoteComposition, "_foo_configured_normal_launcher", None)\n'
        '    if type(_normal_launcher) is not FooNormalLauncherHooks:\n'
        '        raise ValueError("Required normal delivery owner did not mount; intake is closed")\n'
        '    _normal_launcher.verify_startup_hooks(_RemoteComposition)\n'
        '    print("UIF normal Author, Review, Publish and refill hooks registered", flush=True)'
    )
    return once(text, old, new)


def render(launcher, selection, predecessor_site, successor_site, *, site_name,
           modules=None, stock_scope=None, policies=None, metadata_by_target=None, normal_with_assess=False,
           delivery_owner_source=None, delivery_owner_sha256=None, project_scope=None, preconfigured=False,
           shared_openrouter_review_owner=False, normal_intake=None, native_site=None, author_site=None):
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
    if (type(preconfigured) is not bool or type(shared_openrouter_review_owner) is not bool
            or shared_openrouter_review_owner and not preconfigured):
        raise ValueError('Explicit selected-site mode required')
    if shared_openrouter_review_owner:
        from uif.stokowski_assessment_site_release import bind_shared_openrouter_review_owner
        previous_site_pin = digest(successor_site)
        successor_site = bind_shared_openrouter_review_owner(successor_site)
        text = once(text, repr(previous_site_pin), repr(digest(successor_site)))
        # Reuse the already authenticated lineage module, rather than another
        # pinned descriptor literal or a digest derived from the read bytes.
        before = '        _enrolled = _site["install_assessment"](\n'
        text = once(text, before, '        _assessment_options["review_owner"] = (\n'
                    '            _lineage["REVIEW_CONFIG"], _lineage["REVIEW_CONFIG_DIGEST"])\n' + before)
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
        assess_anchor = '**_launch_options, assess_only=True, **_author_options,'
        normal_anchor = '**_launch_options, assess_only=False, allow_assess_admission=True, **_author_options,'
        anchors = (text.count(assess_anchor), text.count(normal_anchor))
        if anchors == (1, 0):
            text = once(text, assess_anchor, normal_anchor)
        elif not (preconfigured and anchors == (0, 1)):
            raise ValueError('Selected launcher has an unknown or ambiguous release anchor')
        # The selected layout may already use the normal lifecycle. Preserve
        # it verbatim; this does not replace an incumbent canary intake scope.
    if policies is not None:
        declarations=stage_declarations(policies)
        before='        _enrolled = _site["install_assessment"](\n'
        mapping=', '.join(repr(name)+': _StagePolicy('+repr(p['role'])+', frozenset('+repr(p['required_capabilities'])+'), False)'
                          for name,p in sorted(declarations.items()))
        text=once(text,before,'        from uif.stokowski_native_provider_runner import NativeStagePolicy as _StagePolicy\n'
                  +'        _assessment_options["native_stage_policies"] = {'+mapping+'}\n'+before)
    if normal_intake is not None:
        if (not preconfigured or not normal_with_assess or delivery_owner_source is None
                or type(normal_intake) is not dict or set(normal_intake) != {"project", "ready_aliases"}
                or type(normal_intake["ready_aliases"]) is not list
                or not {"stokowski_cloudflare/launcher.py", "stokowski_foo_issue_selection.py"} <= modules.keys()):
            raise ValueError("Normal intake requires reviewed delivery owner and paired Native source")
        text = replace_selected_canary_filter(text, project=normal_intake["project"],
                                              ready_aliases=tuple(normal_intake["ready_aliases"]),
                                              selection_module_sha256=digest(modules["stokowski_foo_issue_selection.py"][1]))
        text = replace_selected_delivery_mount_guard(text)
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
        next_meta=prior_meta if before is not None else {'uid':0,'gid':1000 if key.startswith(('assess/', 'author/')) else 0,
                                                       'mode':0o440 if key.startswith(('assess/', 'author/')) else 0o444,'acl':None}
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
    if native_site is not None:
        if (not preconfigured or not normal_with_assess or type(native_site) is not dict
                or set(native_site) != {'predecessor', 'predecessor_bytes', 'successor', 'successor_bytes'}
                or type(native_site['predecessor_bytes']) is not bytes
                or type(native_site['successor_bytes']) is not bytes):
            raise ValueError('Expected paired Native site artifacts')
        prior, next_site = native_site['predecessor_bytes'], native_site['successor_bytes']
        compile(next_site, native_site['successor'], 'exec')
        text = rebind_selected_native_role(text,
            predecessor=native_site['predecessor'], predecessor_sha256=digest(prior),
            successor=native_site['successor'], successor_sha256=digest(next_site))
        member('native/selected-site.py', native_site['successor'], None, next_site)
        output['rollback/selected-native-predecessor.py'] = prior
    if author_site is not None:
        if (not preconfigured or not normal_with_assess or type(author_site) is not dict
                or set(author_site) != {'predecessor', 'predecessor_bytes', 'successor', 'successor_bytes'}
                or not all(type(author_site[key]) is bytes and 0 < len(author_site[key]) <= 131072
                           for key in ('predecessor_bytes', 'successor_bytes'))):
            raise ValueError('Expected paired Author site artifacts')
        previous, following = (author_site[key] for key in ('predecessor_bytes','successor_bytes'))
        basename = author_site['successor']
        text = rebind_selected_author_site(text, predecessor=author_site['predecessor'],
            predecessor_sha256=digest(previous), successor=basename, successor_sha256=digest(following))
        compile(following, basename, 'exec')
        member('author/' + basename, '/opt/uif-stokowski/uif1359-local-maintenance-7d054c2/' + basename,
               None, following)
        output['rollback/selected-author-predecessor.py'] = previous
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
        previous_site_pin = digest(successor_site)
        successor_site = bind_delivery_owner(successor_site, delivery_owner_source)
        # The outer selected load is bound to the final complete owner site.
        text = once(text, repr(previous_site_pin), repr(digest(successor_site)))
    compile(successor_site, site_name, 'exec')
    result = text.encode()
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
                'shared_openrouter_review_owner':shared_openrouter_review_owner,
                'normal_with_assess':normal_with_assess,
                'release_kind':'normal-target' if normal_with_assess else 'paused-assess-incremental',
                'full_delivery_ready':False,
                 'normal_intake_configured': normal_intake is not None,
                'missing_legitimate_owners':((['writable-author-owner-site'] if '_author_site_pin = None' in text else [])
                    + (['independent-delivery-owner-package'] if delivery_owner_source is None else [])) if normal_with_assess else [],
                'delivery_owner_sha256':delivery_owner_sha256,
                'native_site_sha256': digest(native_site['successor_bytes']) if native_site else None,
                'author_site_sha256': digest(author_site['successor_bytes']) if author_site else None,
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
    target_paths=[Path(cfg['launcher']['path']),Path(cfg['selection']['path'])]
    target_paths.extend(Path(e['target']) for e in cfg.get('modules',[]) if e.get('installed') is not None)
    metadata_by_target={str(p):metadata(p) for p in target_paths}
    native_site = None
    if 'native_site' in cfg:
        prior_native, next_native = (cfg['native_site'][key] for key in ('predecessor', 'successor'))
        target = Path(cfg['native_site']['target'])
        if target.exists() or target.is_symlink():
            raise ValueError('Native site successor target already exists')
        native_site = dict(predecessor=prior_native['path'], predecessor_bytes=pinned(**prior_native),
                           successor=str(target), successor_bytes=pinned(**next_native))
    author_site = None
    if 'author_site' in cfg:
        previous, following = (cfg['author_site'][key] for key in ('predecessor', 'successor'))
        target = Path(cfg['author_site']['target'])
        maintenance = Path('/opt/uif-stokowski/uif1359-local-maintenance-7d054c2')
        if (target.parent != maintenance or Path(previous['path']).parent != maintenance
                or target.exists() or target.is_symlink()):
            raise ValueError('Author successor must be absent in the selected maintenance directory')
        author_site = dict(predecessor=Path(previous['path']).name, predecessor_bytes=pinned(**previous),
                           successor=target.name, successor_bytes=pinned(**following))
    out = render(inputs['launcher'], inputs['selection'], inputs['assess_predecessor'], successor_site,
                 site_name=cfg.get('site_name', 'ordinary_assessment_site.normal-v10.py' if preconfigured else 'ordinary_assessment_site.optional-v9.py'), modules=modules, stock_scope=scope,
                 policies=policies,metadata_by_target=metadata_by_target,normal_with_assess=cfg.get('normal_with_assess',False),
                 delivery_owner_source=delivery_source,delivery_owner_sha256=digest(delivery_source) if delivery_source is not None else None,project_scope=project_scope,preconfigured=preconfigured,
                 shared_openrouter_review_owner=cfg.get('shared_openrouter_review_owner',False),
                 normal_intake=cfg.get('normal_intake'),native_site=native_site,author_site=author_site)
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
