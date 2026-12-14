"""Assemble detached forward/inverse isolated-startup packages from pinned bytes.

This is an offline renderer: it neither reads protected records nor writes an
installation. The caller supplies reviewed launcher preimages, reference pins,
and the complete module payload closure.
"""
from hashlib import sha256
from pathlib import Path
import ast
import importlib.util
import re

from uif.handoff_store import decode, digest, wire
from uif.stokowski_foo_held_cutover import HeldReservation
from uif.stokowski_foo_held_settlements import verify_settlements
from uif.stokowski_foo_held_transport import _capture, _failed_row

ROOT = Path(__file__).resolve().parents[2]
# These artifacts supplement both Native launcher overlays. Sites still need
# their independent protected enrollment and control over effect execution.
COMPOSITION = 'uif/stokowski_cloudflare/native_composition.py'
WRITABLE = 'uif/stokowski_writable_author_runtime.py'
ADMISSION = 'uif/stokowski_cloudflare/launcher.py'
BOOTSTRAP = (COMPOSITION, WRITABLE, ADMISSION)
OWNER_MEMBERS = (
    'src/uif/stokowski_foo_isolation_file_switch.py',
    'src/uif/stokowski_foo_isolation_service_owner.py',
    'src/uif/stokowski_foo_isolation_start_owner.py',
    'src/uif/stokowski_foo_isolation_listener.py',
    'src/uif/stokowski_foo_isolation_control.py',
    'src/uif/stokowski_foo_isolation_resume_owner.py',
    'src/uif/stokowski_foo_successor_reservations.py',
    'src/uif/stokowski_foo_successor_journal_inventory.py',
    'src/uif/stokowski_foo_resume_observation.py',
    'src/uif/stokowski_foo_isolation_switch.py',
    'src/uif/stokowski_foo_isolation_site.py',
    'src/uif/stokowski_foo_bootstrap_inventory.py',
    'src/uif/stokowski_foo_bootstrap_journal.py',
    'src/uif/stokowski_foo_isolation_stop_owner.py',
    'src/uif/stokowski_foo_isolation_observer.py',
    'src/uif/stokowski_foo_isolation_transaction.py',
    'src/uif/stokowski_foo_isolation_artifacts.py',
    'src/uif/stokowski_foo_isolation_review.py',
    'src/uif/stokowski_foo_isolation_effective.py',
    'src/uif/stokowski_foo_coupled_isolation.py',
    'src/uif/stokowski_foo_retirement_stores.py',
    'src/uif/stokowski_cloudflare/ordinary_standing_source.py',
    'src/uif/stokowski_foo_release_events.py',
    'src/uif/stokowski_foo_standing_source_publish.py',
    'src/uif/stokowski_foo_held_native_original.py',
    'src/uif/stokowski_foo_held_journal_readback.py',
    'src/uif/stokowski_foo_isolation_roles.py',
    'src/uif/stokowski_foo_isolation_issuer.py',
    'src/uif/stokowski_foo_normal_owner_configuration.py',
    'src/uif/stokowski_cloudflare/ordinary_foo_control_site.py',
    'src/uif/stokowski_foo_held_installer.py',
    'src/uif/stokowski_foo_held_authority_readback.py',
    'src/uif/stokowski_foo_held_journal_owners.py',
    'src/uif/stokowski_foo_held_capture.py',
    'tools/delivery/run_foo_probe_owner.py',
    'tools/delivery/run_foo_normal_source_owner.py',
    'tools/delivery/run_foo_normal_socket_owner.py',
    'tools/delivery/run_foo_effect_observer.py',
    'tools/delivery/run_foo_install_owner.py',
    'src/uif/stokowski_foo_source_maintenance.py',
)
_SPEC = importlib.util.spec_from_file_location(
    'foo_held_renderer', ROOT / 'tools/delivery/render_foo_held_startup.py'
)
_RENDER = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_RENDER)


def _pin(raw):
    if type(raw) is not bytes:
        raise ValueError('Expected package bytes')
    return sha256(raw).hexdigest()


def _custody(value, expected):
    if (type(value) is not dict or digest(value) != expected
            or set(value) != {'failed', 'global_cap', 'projects', 'retrying', 'settling',
                              'uif_cap', 'unavailable'}):
        raise ValueError('Expected authenticated custody inventory')
    failed = value['failed']
    if (type(expected) is not str or not re.fullmatch(r'[0-9a-f]{64}', expected)
            or type(failed) is not dict or value['unavailable'] != ['attempt', 'error']
            or 'attempt' in failed or 'error' in failed or failed.get('status') != 'failed'
            or type(value['retrying']) is not list or not value['retrying']
            or type(value['settling']) is not list
            or [row.get('issue_id') for row in value['retrying']]
               != sorted({row.get('issue_id') for row in value['retrying']})
            or [row.get('issue_id') for row in value['settling']]
               != sorted({row.get('issue_id') for row in value['settling']})):
        raise ValueError('Incomplete held custody inventory')


def _protected(raw, reference, label):
    if type(raw) is not bytes or len(raw) > 1024 * 1024:
        raise ValueError('Invalid ' + label + ' payload')
    value = decode(raw, limit=1024 * 1024)
    if wire(value) != raw or digest(value) != reference['sha256']:
        raise ValueError('Changed ' + label + ' payload')
    return value


def _pair(direction, profile_raw, profile_ref, checkpoint_raw, checkpoint_ref, custody,
          reservations, operation_sha256):
    profile = _protected(profile_raw, profile_ref, 'profile')
    checkpoint = _protected(checkpoint_raw, checkpoint_ref, 'checkpoint')
    if (type(profile) is not dict or set(profile) != {'schema', 'project', 'checkpoint_sha256',
            'paused_projects', 'retrying', 'failed', 'direction'}
            or profile.get('schema') != 'uif.native-isolated-startup/1'
            or profile.get('direction') != direction or profile.get('project') != 'UIF'
            or profile.get('checkpoint_sha256') != checkpoint_ref['sha256']
            or type(profile.get('paused_projects')) is not list
            or profile['paused_projects'] != sorted(custody['projects'])
            or type(profile.get('failed')) is not list
            or len(profile['failed']) != 1 or type(profile.get('retrying')) is not list):
        raise ValueError('Invalid isolated profile')
    hold, retries = _capture({'failed': profile['failed'][0], 'retrying': profile['retrying']}, direction)
    failed = _failed_row(hold)
    retry_rows = [dict(issue_id=row['issue_id'], issue_identifier=row['issue_identifier'],
                       attempt=row['attempt'], error=row['error']) for row in profile['retrying']]
    if ({key: failed[key] for key in custody['failed']} != custody['failed']
            or retry_rows != custody['retrying']):
        raise ValueError('Profile differs from custody')
    checkpoint_fields = {'schema', 'operation_sha256', 'native_unit', 'native_uid', 'installer_unit',
        'socket', 'project', 'failed_sha256', 'retrying_sha256', 'settlements_sha256',
        'settlements', 'settlement_originals', 'predecessor_invocation'}
    if (type(checkpoint) is not dict or set(checkpoint) != checkpoint_fields
            or checkpoint.get('schema') != 'uif.foo-held-startup-checkpoint/2'
            or checkpoint.get('operation_sha256') != operation_sha256 or checkpoint.get('project') != 'UIF'
            or type(checkpoint.get('native_unit')) is not str or type(checkpoint.get('installer_unit')) is not str
            or type(checkpoint['native_uid']) is not int or checkpoint['native_uid'] <= 0
            or type(checkpoint['predecessor_invocation']) is not str
            or not re.fullmatch('[0-9a-f]{32}', checkpoint['predecessor_invocation'])
            or checkpoint['native_unit'] == checkpoint['installer_unit']
            or type(checkpoint.get('socket')) is not str or not checkpoint['socket'].startswith('/')
            or '..' in Path(checkpoint['socket']).parts
            or checkpoint.get('failed_sha256') != digest([profile['failed'][0]])
            or checkpoint.get('retrying_sha256') != digest(profile['retrying'])
            or checkpoint.get('settlements_sha256') != digest(checkpoint.get('settlements'))):
        raise ValueError('Invalid isolated checkpoint')
    rows, originals = checkpoint.get('settlements'), checkpoint.get('settlement_originals')
    parsed = tuple(HeldReservation(**row) if type(row) is dict else None for row in reservations)
    if not parsed or any(row is None for row in parsed):
        raise ValueError('Invalid measured reservations')
    try:
        verify_settlements(rows, originals, parsed)
    except Exception as exc:
        raise ValueError('Settlement custody differs') from exc
    by_issue = {row['issue_id']: row for row in rows}
    for observed in custody['settling']:
        row = by_issue.get(observed.get('issue_id'))
        if (row is None or row['issue_identifier'] != observed.get('issue_identifier')
                or row['status'] != observed.get('status')
                or digest(row['session_id']) != observed.get('session_sha256')):
            raise ValueError('Settlement session custody differs')
    if set(by_issue) != {row['issue_id'] for row in custody['settling']}:
        raise ValueError('Settlement membership differs')
    failed_reservation = HeldReservation(failed['fence_sha256'], failed['claim_sha256'],
                                         failed['journal_sha256'], failed['replay_fence_sha256'])
    if failed_reservation not in parsed:
        raise ValueError('Failed reservation differs')
    return profile, checkpoint


def _bootstrap(launcher, preimage, selected):
    """Bind the cooperating admission and writable entry modules before any site imports."""
    for name in BOOTSTRAP:
        pair = selected[name]
        if (type(pair) is not tuple or len(pair) != 2 or _pin(pair[0]) != pair[1]
                or not 0 < len(pair[0]) <= 4 * 1024 * 1024):
            raise ValueError('Unverified bootstrap module')
        compile(pair[0], name, 'exec', dont_inherit=True)
    nodes = tuple(ast.walk(ast.parse(launcher)))
    loops = [n for n in nodes if isinstance(n, ast.For)
             and ast.unparse(n.target) == '(_Name, _Pin)' and isinstance(n.iter, ast.Tuple)]
    replacements = []
    for label, name in (('native_composition', COMPOSITION), ('launcher', ADMISSION)):
        entries = [item.elts[1] for loop in loops for item in loop.iter.elts
                   if isinstance(item, ast.Tuple) and len(item.elts) == 2
                   and isinstance(item.elts[0], ast.Constant) and item.elts[0].value == label]
        if (len(entries) != 1 or not isinstance(entries[0], ast.Constant)
                or entries[0].value != preimage[name][1]):
            raise ValueError('Native module predecessor differs: ' + label)
        replacements.append((entries[0], name))
    admission = [node.comparators[0] for node in nodes if isinstance(node, ast.Compare)
                 and len(node.ops) == 1 and isinstance(node.ops[0], ast.NotEq)
                 and ast.unparse(node.left) ==
                 '_GuardedHash.sha256(_GuardedPath(_GuardedAdmission.__file__).read_bytes()).hexdigest()']
    if (len(admission) != 1 or not isinstance(admission[0], ast.Constant)
            or admission[0].value != preimage[ADMISSION][1]
            or sum(isinstance(n, ast.Constant) and n.value == preimage[ADMISSION][1] for n in nodes) != 2):
        raise ValueError('Native admission predecessor differs')
    replacements.append((admission[0], ADMISSION))
    lines = launcher.splitlines(keepends=True)
    for pin, name in sorted(replacements, key=lambda pair: (pair[0].lineno, pair[0].col_offset), reverse=True):
        if pin.lineno != pin.end_lineno:
            raise ValueError('Invalid native bootstrap pin')
        line = lines[pin.lineno - 1]
        lines[pin.lineno - 1] = line[:pin.col_offset] + repr(selected[name][1]).encode() + line[pin.end_col_offset:]
    anchor = b'    _StartupSys.path.insert(0, str(_Site))\n'
    if lines.count(anchor) != 1:
        raise ValueError('Ambiguous bootstrap boundary')
    pins = tuple((name, selected[name][1]) for name in BOOTSTRAP)
    lines.insert(lines.index(anchor), (
        f'    for _EntryName, _EntryPin in {pins!r}:\n'
        '        if _StartupHash.sha256(_CRaw(_Site / _EntryName, 4*1024*1024)).hexdigest() != _EntryPin:\n'
        '            raise SystemExit(78)\n').encode())
    result = b''.join(lines)
    compile(result, '<offline isolated bootstrap>', 'exec', dont_inherit=True)
    return result


def assemble(*, forward, inverse, previous, forward_bootstrap, inverse_bootstrap, forward_profile, forward_checkpoint,
             inverse_profile, inverse_checkpoint, module_pins, module_payloads,
             source_commit, original_operation, custody, custody_sha256, owner_payloads, owner_pins,
             forward_profile_payload, forward_checkpoint_payload,
             inverse_profile_payload, inverse_checkpoint_payload, reservations,
             operation_sha256, reservation_custody_sha256):
    """Return package files and a detached manifest for one original operation."""
    if type(source_commit) is not str or not re.fullmatch(r'[0-9a-f]{40}', source_commit):
        raise ValueError('Expected reviewed source commit')
    if type(original_operation) is not str or not re.fullmatch(r'[A-Za-z0-9-]{8,128}', original_operation):
        raise ValueError('Expected original operation')
    _custody(custody, custody_sha256)
    if (operation_sha256 != sha256(original_operation.encode()).hexdigest()
            or type(reservations) not in (list, tuple) or not reservations
            or [row['fence_sha256'] for row in reservations]
               != sorted({row['fence_sha256'] for row in reservations})
            or reservation_custody_sha256 != digest(dict(
                projects=tuple(sorted(custody['projects'])), reservations=reservations))):
        raise ValueError('Reservation custody differs')
    forward_records = _pair('forward', forward_profile_payload, forward_profile, forward_checkpoint_payload,
                            forward_checkpoint, custody, reservations, operation_sha256)
    inverse_records = _pair('rollback', inverse_profile_payload, inverse_profile, inverse_checkpoint_payload,
                            inverse_checkpoint, custody, reservations, operation_sha256)
    _, forward_checkpoint_record = forward_records
    _, inverse_checkpoint_record = inverse_records
    shared = ('native_unit', 'native_uid', 'installer_unit', 'predecessor_invocation')
    if (any(forward_checkpoint_record[key] != inverse_checkpoint_record[key] for key in shared)
            or forward_checkpoint_record['socket'] == inverse_checkpoint_record['socket']
            or forward_records[0]['retrying'] != inverse_records[0]['retrying']
            or forward_checkpoint_record['settlements'] != inverse_checkpoint_record['settlements']
            or forward_checkpoint_record['settlement_originals'] != inverse_checkpoint_record['settlement_originals']):
        raise ValueError('Direction checkpoint binding differs')
    launchers = _RENDER.render_isolated_pair(
        forward=forward, inverse=inverse, previous=previous,
        forward_profile=forward_profile, forward_checkpoint=forward_checkpoint,
        inverse_profile=inverse_profile, inverse_checkpoint=inverse_checkpoint,
        module_pins=module_pins, module_payloads=module_payloads,
    )
    if (type(owner_payloads) is not dict or type(owner_pins) is not dict
            or set(owner_payloads) != set(OWNER_MEMBERS) or set(owner_pins) != set(OWNER_MEMBERS)):
        raise ValueError('Incomplete isolated owner files')
    for name, raw in owner_payloads.items():
        if _pin(raw) != owner_pins[name] or not 0 < len(raw) <= 4 * 1024 * 1024:
            raise ValueError('Changed owner artifact')
        compile(raw, name, 'exec', dont_inherit=True)
    direction_files = {}
    if any(type(pair) is not dict or set(pair) != set(BOOTSTRAP)
           for pair in (forward_bootstrap, inverse_bootstrap)):
        raise ValueError('Bootstrap pair incomplete')
    for direction, pair in (('inverse', inverse_bootstrap), ('forward', forward_bootstrap)):
        key = direction + '/launch.py'
        launchers[key] = _bootstrap(launchers[key], inverse_bootstrap, pair)
        for name in BOOTSTRAP:
            direction_files[direction + '/venv/lib/python3.12/site-packages/' + name] = pair[name][0]
    files = {
        **direction_files,
        **{'owners/' + name: raw for name, raw in owner_payloads.items()},
        'forward/launch.py': launchers['forward/launch.py'],
        'inverse/launch.py': launchers['inverse/launch.py'],
        'forward/profile.json': forward_profile_payload,
        'forward/checkpoint.json': forward_checkpoint_payload,
        'inverse/profile.json': inverse_profile_payload,
        'inverse/checkpoint.json': inverse_checkpoint_payload,
        **{f'venv/lib/python3.12/site-packages/{name}': module_payloads[name]
           for name in _RENDER.ISOLATED_MEMBERS},
    }
    manifest = {
        'schema': 'uif.foo-isolated-launch-package/2',
        'base_commit': source_commit,
        'payload_sha256': digest({name: _pin(raw) for name, raw in files.items()}),
        'original_operation': original_operation,
        'operation_sha256': operation_sha256,
        'custody_sha256': custody_sha256,
        'reservation_custody_sha256': reservation_custody_sha256,
        'previous': previous,
        'forward': {'profile': forward_profile, 'checkpoint': forward_checkpoint,
                    'launcher_sha256': _pin(files['forward/launch.py'])},
        'inverse': {'profile': inverse_profile, 'checkpoint': inverse_checkpoint,
                    'launcher_sha256': _pin(files['inverse/launch.py'])},
        'files': {name: _pin(raw) for name, raw in sorted(files.items())},
    }
    if any(manifest['files'][name] != _pin(raw) for name, raw in files.items()):
        raise ValueError('Package closure changed')
    return files, manifest


def attach_isolated_sites(files, manifest, *, original_author_site, site_enrollments,
                          native_profiles, install_root):
    """Link reviewed role sites to both launchers without selecting either.

    The return value is a staging inventory. The coupled owner still verifies
    the effective service units, protected profiles and full inverse.
    """
    from uif.stokowski_foo_isolation_site import ROLES, role_enrollment
    spec = importlib.util.spec_from_file_location('isolated_entrypoints',
        ROOT / 'tools/delivery/render_foo_isolated_role_sites.py')
    renderer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(renderer)
    if (manifest['schema'] != 'uif.foo-isolated-launch-package/2'
            or {k:_pin(v) for k,v in files.items()} != manifest['files']
            or digest(manifest['files']) != manifest['payload_sha256']
            or not isinstance(install_root, Path) or not install_root.is_absolute()
            or '..' in install_root.parts or install_root.name != manifest['original_operation']
            or set(site_enrollments) != {'forward','inverse'} or set(native_profiles) != set(site_enrollments)
            or _pin(original_author_site[0]) != original_author_site[1]):
        raise ValueError('Unverified role-site inputs')
    sources = dict(probe='tools/delivery/run_foo_probe_owner.py',
        source='tools/delivery/run_foo_normal_source_owner.py',
        publisher='tools/delivery/run_foo_normal_socket_owner.py',
        custody='tools/delivery/run_foo_normal_socket_owner.py',
        control='src/uif/stokowski_cloudflare/ordinary_foo_control_site.py')
    result = dict(files)
    updated = dict(manifest, schema='uif.foo-isolated-role-package/1')
    for key, direction in (('forward','forward'),('inverse','rollback')):
        entries = site_enrollments[key]
        profile = decode(files[key+'/profile.json'], limit=1024*1024)
        checkpoint = decode(files[key+'/checkpoint.json'], limit=1024*1024)
        if (set(entries) != set(ROLES)
                or len({entry['role_unit'] for entry in entries.values()}) != len(ROLES)
                or len({entry['observer_socket'] for entry in entries.values()}) != len(ROLES)
                or len({entry['installation_sha256'] for entry in entries.values()}) != 1):
            raise ValueError('Incomplete role enrollment')
        for role in ROLES:
            entry = entries[role]
            folder = install_root/key
            if (role_enrollment(**{k:v for k,v in entry.items() if k != 'schema'}) != entry
                    or entry['role'] != role or entry['direction'] != direction
                    or entry['operation_sha256'] != manifest['operation_sha256']
                    or entry['projects'] != profile['paused_projects']
                    or entry['custody_issue_id'] != profile['failed'][0]['issue_id']
                    or entry['installer_unit'] != checkpoint['installer_unit']
                    or entry['observer_socket'] == checkpoint['socket']
                    or entry['handoff_path'] != str(folder/'handoff.json')
                    or (role == 'native' and (entry['role_uid'],entry['role_unit'])
                        != (checkpoint['native_uid'],checkpoint['native_unit']))):
                raise ValueError('Role enrollment differs from startup')
            target = key+'/roles/'+role
            result[target+'.json'] = wire(entry)
            kw = dict(role=role, enrollment_path=str(install_root/(target+'.json')),
                      enrollment_sha256=digest(entry))
            if role == 'native':
                source,pin = original_author_site
                path,profile_pin = _RENDER._reference(native_profiles[key])
                kw.update(profile_path=path, profile_sha256=profile_pin)
            else:
                name = 'owners/'+sources[role]
                source,pin = files[name],manifest['files'][name]
            result[target+'.py'] = renderer.render_service(source,pin,**kw)
        launch = files[key+'/launch.py']
        old = ("    _author_site_pin = " + repr(original_author_site[1]) + "\n").encode()
        site_pin = _pin(result[key+'/roles/native.py'])
        new = ("    _author_site_pin = " + repr(site_pin) + "\n").encode()
        if (launch.count(old) != 1 or launch.count(
                b"_module_bytes('ordinary_author_runtime_site.normal-v1.py', _author_site_pin)") != 1):
            raise ValueError('Native author site predecessor differs')
        result[key+'/launch.py'] = launch.replace(old,new)
        compile(result[key+'/launch.py'],key+'/launch.py','exec',dont_inherit=True)
        updated[key] = dict(manifest[key], launcher_sha256=_pin(result[key+'/launch.py']),
                            author_site_sha256=site_pin, native_profile=native_profiles[key])
    for role in ROLES:
        first, second = (site_enrollments[k][role] for k in ('forward','inverse'))
        if any(first[k] != second[k] for k in first if k not in ('direction','handoff_path','observer_socket')):
            raise ValueError('Inverse role differs')
    updated['files'] = {k:_pin(v) for k,v in sorted(result.items())}
    updated['payload_sha256'] = digest(updated['files'])
    return result, updated
