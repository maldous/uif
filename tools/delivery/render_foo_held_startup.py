"""Render the same reviewed held-startup support into both Native launchers.

No installation, selection, service control, profile creation or owner evidence.
Inputs are the already-reviewed direction-specific launcher bytes and pins.
The existing coupled renderer still owns all other module and service changes.
"""
import ast
from hashlib import sha256
from pathlib import Path
import re


MEMBERS = (
    'uif/stokowski_foo_held_startup.py',
    'uif/stokowski_foo_held_settlements.py',
    'uif/stokowski_foo_held_activity.py',
    'uif/stokowski_foo_held_loop.py',
    'uif/stokowski_foo_held_transport.py',
    'uif/stokowski_foo_normal_startup.py',
    'uif/stokowski_foo_configured_normal_launcher.py',
    'uif/stokowski_foo_probe_site.py',
    'uif/stokowski_foo_independent_observers.py',
    'uif/stokowski_foo_independent_probe_service.py',
    'uif/stokowski_foo_install_notice.py',
    'uif/stokowski_foo_held_cutover.py',
    'uif/stokowski_foo_admission_publication_transport.py',
    'uif/stokowski_cloudflare/ordinary_owner_transport.py',
    'uif/stokowski_foo_production_readbacks.py',
    'uif/stokowski_foo_independent_health.py',
    'uif/quota_handoff.py',
    'uif/handoff_store.py',
    'uif/effect_authority.py',
    'uif/stokowski_foo_held_checkpoint.py',
    'uif/stokowski_foo_isolated_hold.py',
    'uif/stokowski_foo_writer_barrier.py',
    'uif/stokowski_cloudflare/retained_retry_holds.py',
    'uif/stokowski_cloudflare/retained_failed_holds.py',
    'uif/stokowski_foo_accounting_owner.py',
    'uif/stokowski_foo_effect_feed.py',
)

ISOLATED_STARTUP = 'uif/stokowski_foo_isolated_startup.py'
ISOLATED_MEMBERS = MEMBERS + (ISOLATED_STARTUP, 'uif/stokowski_author_admission_record.py')


def _pin(value):
    if type(value) is not str or not re.fullmatch('[0-9a-f]{64}', value):
        raise ValueError('Expected reviewed digest')
    return value


def _reference(ref):
    if type(ref) is not dict or set(ref) != {'path', 'sha256'}:
        raise ValueError('Expected a protected record reference')
    path = ref['path']
    if (type(path) is not str or not path.startswith('/') or path.startswith('//')
            or path == '/' or '..' in Path(path).parts or str(Path(path)) != path):
        raise ValueError('Invalid protected record path')
    return path, _pin(ref['sha256'])


def _render(launcher, pin, previous, profile, checkpoint, members, *, isolated_direction=None):
    if type(launcher) is not bytes or sha256(launcher).hexdigest() != _pin(pin):
        raise ValueError('Unverified launcher input')
    source = launcher.decode()
    tree = ast.parse(source)
    nodes = list(ast.walk(tree))
    imports = [n for n in nodes if isinstance(n, ast.ImportFrom) and
               ast.unparse(n) == 'from uif.stokowski_cloudflare.retained_retry_holds import bind_retained_startup']
    assignments = [n for n in nodes if isinstance(n, ast.Assign) and
                   any(isinstance(t, ast.Name) and t.id == '_restore_retained_startup' for t in n.targets)]
    calls = [n for n in nodes if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
             and n.func.id == '_restore_retained_startup']
    if (len(imports) != 1 or len(assignments) != 1 or len(calls) != 1
            or ast.unparse(calls[0]) != '_restore_retained_startup(owner)'):
        raise ValueError('Unexpected retained startup hook')
    old, assignment = imports[0], assignments[0]
    if (old.end_lineno + 1 != assignment.lineno or old.col_offset != assignment.col_offset
            or ast.unparse(assignment) != f'_restore_retained_startup = bind_retained_startup({previous[0]!r}, {previous[1]!r})'):
        raise ValueError('Retained startup predecessor differs')
    lines = source.splitlines(keepends=True)
    indent = ' ' * old.col_offset
    if isolated_direction is None:
        replacement = [
            indent + 'from uif.stokowski_foo_held_startup import bind_verified_held_startup\n',
            indent + f'_restore_retained_startup = bind_verified_held_startup({profile[0]!r}, {profile[1]!r},\n',
            indent + f'    checkpoint_path={checkpoint[0]!r}, checkpoint_sha256={checkpoint[1]!r})\n',
        ]
    else:
        if isolated_direction not in ('forward', 'rollback'):
            raise ValueError('Invalid isolated direction')
        replacement = [
            indent + 'from uif.stokowski_foo_isolated_startup import bind_verified_isolated_startup\n',
            indent + f'_restore_retained_startup = bind_verified_isolated_startup({profile[0]!r}, {profile[1]!r},\n',
            indent + f'    checkpoint_path={checkpoint[0]!r}, checkpoint_sha256={checkpoint[1]!r},\n',
            indent + f'    direction={isolated_direction!r})\n',
        ]
    lines[old.lineno-1:assignment.end_lineno] = replacement
    anchor = '    _StartupSys.path.insert(0, str(_Site))\n'
    if lines.count(anchor) != 1:
        raise ValueError('Missing or ambiguous commissioned import boundary')
    checks = [f'    for _HeldName, _HeldPin in {members!r}:\n',
              '        if _StartupHash.sha256(_CRaw(_Site / _HeldName, 4*1024*1024)).hexdigest() != _HeldPin:\n',
              '            raise SystemExit(78)\n']
    index = lines.index(anchor)
    lines[index:index] = checks
    result = ''.join(lines).encode()
    compile(result, '<offline held startup>', 'exec', dont_inherit=True)
    return result


def render_pair(*, forward, inverse, previous, profile, checkpoint, module_pins, module_payloads):
    """Render two (bytes, digest) inputs against one protected checkpoint.

    A launcher may be common to two different selected releases. The coupled
    manifest verifies their distinct identities and full transitive closures.
    This step independently pins the shared recovery payloads in each launcher.
    Direction-specific adapter pins, including remote_authority, stay in the
    commissioned launcher's existing adapter loop.
    """
    references = tuple(map(_reference, (previous, profile, checkpoint)))
    if any(len(set(items)) != 3 for items in zip(*references)):
        raise ValueError('Retained profile and checkpoint references overlap')
    if (type(module_pins) is not dict or set(module_pins) != set(MEMBERS)
            or type(module_payloads) is not dict or set(module_payloads) != set(MEMBERS)):
        raise ValueError('Incomplete held module coverage')
    members = tuple((name, _pin(module_pins[name])) for name in MEMBERS)
    for name, pin in members:
        payload = module_payloads[name]
        if (type(payload) is not bytes or not 0 < len(payload) <= 4*1024*1024
                or sha256(payload).hexdigest() != pin):
            raise ValueError('Unverified held module: ' + name)
        compile(payload, name, 'exec', dont_inherit=True)
    return {name + '/launch.py': _render(raw, pin, *references, members)
            for name, (raw, pin) in (('forward', forward), ('inverse', inverse))}


def render_isolated_pair(*, forward, inverse, previous, forward_profile,
                         forward_checkpoint, inverse_profile, inverse_checkpoint,
                         module_pins, module_payloads):
    """Render direction-bound unavailable-hold recovery launchers offline.

    The two profile/checkpoint pairs are deliberately independent.  This does
    not select a release or create a predecessor; it only replaces the exact
    reviewed retained-startup hook already present in supplied launcher bytes.
    """
    prior = _reference(previous)
    forward_refs = tuple(map(_reference, (forward_profile, forward_checkpoint)))
    inverse_refs = tuple(map(_reference, (inverse_profile, inverse_checkpoint)))
    references = (prior, *forward_refs, *inverse_refs)
    if any(len(set(items)) != len(references) for items in zip(*references)):
        raise ValueError('Isolated profile and checkpoint references overlap')
    if (type(module_pins) is not dict or set(module_pins) != set(ISOLATED_MEMBERS)
            or type(module_payloads) is not dict or set(module_payloads) != set(ISOLATED_MEMBERS)):
        raise ValueError('Incomplete isolated module coverage')
    members = tuple((name, _pin(module_pins[name])) for name in ISOLATED_MEMBERS)
    for name, pin in members:
        payload = module_payloads[name]
        if (type(payload) is not bytes or not 0 < len(payload) <= 4*1024*1024
                or sha256(payload).hexdigest() != pin):
            raise ValueError('Unverified isolated module: ' + name)
        compile(payload, name, 'exec', dont_inherit=True)
    directions = (
        ('forward', 'forward', forward, forward_refs),
        ('inverse', 'rollback', inverse, inverse_refs),
    )
    return {name + '/launch.py': _render(raw, pin, prior, *refs, members,
                                          isolated_direction=direction)
            for name, direction, (raw, pin), refs in directions}
