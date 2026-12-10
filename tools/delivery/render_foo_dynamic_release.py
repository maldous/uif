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


def render(launcher, selection, predecessor_site, successor_site, *, site_name,
           modules=None, stock_scope=None):
    """Return immutable forward/rollback members plus per-effect hashes.

    modules maps package-relative filenames to (installed bytes or None, successor).
    stock_scope is an existing independently pinned scope record or None. It grants
    no account/claim: the installed stock helper still verifies the live binding.
    """
    modules = modules or {}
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
    text = once(text, stock_call, stock_replacement)
    output = {}
    effects = []
    stage = record['stage']
    if not re.fullmatch('/opt/uif-stokowski/[a-z0-9.-]+', stage):
        raise ValueError('Unexpected commissioned stage')

    def member(key, target, before, after):
        output['forward/' + key] = after
        if before is not None:
            output['rollback/' + key] = before
        effects.append({'member': key, 'target': target,
                        'before_sha256': digest(before) if before is not None else None,
                        'after_sha256': digest(after), 'rollback': 'restore-preimage' if before is not None else 'retain-unselected'})

    for relative, (before, after) in sorted(modules.items()):
        if (not re.fullmatch('[a-zA-Z0-9_/]+[.]py', relative)
                or '..' in Path(relative).parts or relative.startswith('/')):
            raise ValueError('Unsafe package member')
        compile(after, relative, 'exec')
        if before is not None and before != after:
            text = _rebind_adapter(text, relative, digest(before), digest(after))
        member('package/' + relative, stage + '/venv/lib/python3.12/site-packages/uif/' + relative, before, after)
    compile(text, 'launch.py', 'exec')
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
                'stock_scope': 'existing-pinned-scope' if stock_scope is not None else 'route-held-missing-independent-scope',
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
    successor_site = render_site(inputs['assess_predecessor'], digest(inputs['assess_predecessor']), successor_sources=sources)
    scope = json.loads(pinned(**cfg['stock_scope'])) if cfg.get('stock_scope') else None
    out = render(inputs['launcher'], inputs['selection'], inputs['assess_predecessor'], successor_site,
                 site_name=cfg.get('site_name', 'ordinary_assessment_site.optional-v9.py'), modules=modules, stock_scope=scope)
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
