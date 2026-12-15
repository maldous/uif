"""Read-only concrete startup owners for exact protected paired stage artifacts.

Preflight authenticates declared startup inputs against independent originals
and custody. It never restores Core, publishes a recovery original, selects a
release, starts a listener or claims a fresh post-start epoch. The installed
IsolatedStartupOwners retain their real live selection/identity/start guards.
"""
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
import time

from uif.effect_authority import pinned_sha
from uif.handoff_store import decode, digest, require, wire
from uif.quota_handoff import token
from uif.stokowski_foo_held_checkpoint import _CUSTODY, _pins
from uif.stokowski_foo_held_cutover import HeldOverlayIntent, HeldReservation
from uif.stokowski_foo_held_installer import _port_identity
from uif.stokowski_foo_held_settlements import verify_settlements
from uif.stokowski_foo_held_transport import HeldReadBinding, _capture
from uif.stokowski_foo_isolated_hold import InertUnavailableHold
from uif.stokowski_foo_isolated_startup import IsolatedStartupOwners
from uif.stokowski_foo_isolation_artifacts import LIMIT, ROLES as IMAGE_ROLES, _path, _read
from uif.stokowski_foo_isolation_site import ROLES, role_enrollment


@dataclass(frozen=True)
class PairedStartupOwners:
    forward_owners: IsolatedStartupOwners
    rollback_owners: IsolatedStartupOwners
    preflight: Callable


def bind_successor_settlements(*, intent, read_retained, read_scoped_rows, read_partition,
                               read_admission, workspace_root, native_uid, verify_installer_exclusion):
    """Extend the immutable parent read with independently captured Native rows.

    The retired bootstrap dashboard cannot be queried for later admissions.
    The parent port is the existing operation-bound capture bridge. The scoped
    port reopens the separate pinned pre-stop measurement, never a candidate
    checkpoint. The authenticated partition and admission are read afresh on
    both sides of a switch. No current lease or outcome is inferred here.
    """
    from uif.stokowski_foo_held_settlements import _row_identity
    from uif.stokowski_foo_successor_reservations import SuccessorReservation
    from uif.stokowski_writable_native_admission import WritableNativeAuthorAdmission
    from tools.delivery.read_foo_bootstrap_capture import _files
    ports = (read_retained, read_scoped_rows, read_partition, read_admission, verify_installer_exclusion)
    require(type(intent) is HeldOverlayIntent and type(native_uid) is int and native_uid > 0
            and all(callable(port) for port in ports)
            and len({_port_identity(port) for port in ports}) == len(ports),
            'foo_paired_successor_ports')
    root = _path(str(workspace_root))

    def measure(operation, invocation):
        require(operation == intent.operation_sha256 and invocation == intent.predecessor_invocation
                and verify_installer_exclusion() is True, 'foo_paired_successor_exclusion')
        original, links = read_retained(operation, invocation)
        rows = read_scoped_rows(operation, invocation)
        require(type(rows) is list and rows and type(original) is list and type(links) is list,
                'foo_paired_successor_rows')
        before = wire(rows)
        retained, extra = read_partition()
        require(type(retained) is tuple and type(extra) is tuple
                and all(type(item) is SuccessorReservation for item in extra),
                'foo_paired_successor_partition')
        verify_settlements(original, links, retained)
        added, joined = {}, list(links)
        require(len({item.issue_id for item in extra}) == len({item.operation_id for item in extra})
                == len(extra), 'foo_paired_successor_partition')
        for item in extra:
            added[item.issue_id] = HeldReservation(item.fence_sha256, item.claim_sha256,
                                                     item.journals_sha256, item.replay_fence_sha256)
        claims = {item.issue_id: item for item in extra}
        for row in rows:
            project, issue, name, attempt = _row_identity(row)
            require(project == 'UIF' and row['session_id'] is None, 'foo_paired_successor_rows')
            claim = claims.get(issue)
            require(claim is not None and claim.project == project, 'foo_paired_successor_claim')
            require(claim.operation_id == attempt, 'foo_paired_successor_attempt')
            admission = read_admission(claim)
            require(type(admission) is WritableNativeAuthorAdmission
                    and admission.project == project and admission.issue_identifier == name
                    and admission.assignment.scope.key.issue_id == issue
                    and admission.assignment.attempts == (attempt,)
                    and admission.assignment.scope_sha256 == row['scoped_author_original']['scope_sha256'],
                    'foo_paired_successor_admission')
            require(admission.workspace == root / name
                    and admission.placement_sha256 == row['scoped_author_original']['workspace_sha256']
                    and digest(dict(path=str(admission.workspace), device=admission.workspace_directory[0],
                                    inode=admission.workspace_directory[1])) == row['workspace_sha256'],
                    'foo_paired_successor_workspace')
            joined.append(dict(issue_id=issue, attempt_id=attempt, **asdict(added[issue])))
        complete = sorted(original + rows, key=_row_identity)
        joined.sort(key=lambda link: link['issue_id'])
        verify_settlements(complete, joined, (*retained, *added.values()))
        _files(dict(native_uid=native_uid, workspace_root=str(root)), rows)
        require(before == wire(rows) and verify_installer_exclusion() is True,
                'foo_paired_successor_changed')
        return complete, joined
    def read(operation, invocation):
        from uif.stokowski_diagnostics import record_diagnostic, _SETTLEMENT_CHECKS
        started = time.monotonic()
        try:
            result = measure(operation, invocation)
        except Exception as error:
            code = error.args[0] if len(error.args) == 1 else None
            reason = code if type(code) is str and code in _SETTLEMENT_CHECKS else 'paired_settlement_read_failed'
            record_diagnostic('installer', 'preflight', 'hold', reason, started,
                              operation=intent.operation_sha256, error=error)
            raise
        record_diagnostic('installer', 'preflight', 'verified', 'paired_settlement_read_verified',
                          started, operation=intent.operation_sha256)
        return result
    return read


def bind_paired_startup(*, intent, manifest_path, manifest_sha256, projects,
                       read_surviving_original, read_custody, read_reservations,
                       read_settlements, verify_reviewed_start, verify_installer_exclusion):
    """Bind real owners to immutable staged profile/checkpoint/reader files.

    read_surviving_original(operation,predecessor_invocation,direction) returns
    an independently authenticated InertUnavailableHold (direction is forward
    or rollback). It must never derive proof solely from this staged profile.
    read_custody(issue_uuid) returns the seven actual held custody pins.
    read_reservations() returns independently joined, sorted HeldReservation
    objects. read_settlements(operation,predecessor_invocation) returns the
    independently retained (rows,original_links) lists. No default reader exists.
    verify_reviewed_start has IsolatedStartupOwners' exact seven-argument port:
    (intent,manifest,direction,binding_pin,checkpoint_pin,identity_pair,projects).

    Folder and native/checkpoint/reader locators come from the pinned manifest,
    never from a caller-chosen profile. Owners read staged immutable artifacts;
    those bytes still declare their true installed socket, profile and service
    paths. preflight rechecks both directions without requiring a running
    successor, a seal, selection or fabricated start acknowledgment.
    """
    require(type(intent) is HeldOverlayIntent and type(projects) is tuple and len(projects) == 6
            and 'UIF' in projects and all(token(p) for p in projects)
            and projects == tuple(sorted(set(projects))), 'foo_paired_startup_scope')
    manifest_path = _path(str(manifest_path))
    manifest_sha256 = pinned_sha(manifest_sha256)
    ports = (read_surviving_original,read_custody,read_reservations,read_settlements,
             verify_reviewed_start,verify_installer_exclusion)
    require(all(callable(port) for port in ports)
            and len({_port_identity(port) for port in ports}) == len(ports), 'foo_paired_startup_ports')

    def excluded():
        require(verify_installer_exclusion() is True, 'foo_paired_startup_exclusion')

    def record(raw):
        row = decode(raw,limit=LIMIT)
        require(wire(row) == raw, 'foo_paired_startup_canonical')
        return row

    def manifest():
        excluded()
        value = record(_read(manifest_path,manifest_sha256))
        require(value['schema'] == 'uif.foo-isolation-coupled-artifacts/1'
                and value['installation_sha256'] == intent.installation_sha256
                and value['operation_sha256'] == intent.operation_sha256
                and value['held_intent_sha256'] == digest(asdict(intent))
                and value['custody_sha256'] == intent.custody_sha256
                and set(value['directions']) == {'predecessor','forward','inverse'},
                'foo_paired_startup_manifest')
        return value

    def material(value,key):
        direction = 'forward' if key == 'forward' else 'rollback'
        layout = value['directions'][key]
        release = intent.successor_release_sha256 if key == 'forward' else intent.inverse_release
        require(layout['release_sha256'] == release and set(layout['roles']) == set(IMAGE_ROLES),
                'foo_paired_startup_direction')
        startup_target = _path(layout['roles']['native']['startup'])
        folder = startup_target.parent.parent
        require(startup_target == folder/'roles/native.json' and folder.name == key,
                'foo_paired_startup_folder')
        def member(target):
            row = value['members'][str(target)]
            image = row[key]
            require(image is not None, 'foo_paired_startup_member')
            path = _path(image['artifact']['path'])
            raw = _read(path,pinned_sha(image['artifact']['sha256']),image['custody'])
            return path,image['artifact']['sha256'],record(raw)
        profile_path,profile_pin,profile = member(folder/'profile.json')
        checkpoint_path,checkpoint_pin,checkpoint = member(folder/'checkpoint.json')
        reader_target = folder/'readers/native.json'
        require(str(reader_target) in layout['roles']['native']['readers'], 'foo_paired_startup_reader_member')
        reader_path,reader_pin,reader = member(reader_target)
        require(set(profile) == {'schema','project','checkpoint_sha256','paused_projects','retrying','failed','direction'}
                and profile['schema'] == 'uif.native-isolated-startup/1' and profile['project'] == 'UIF'
                and profile['direction'] == direction and profile['paused_projects'] == list(projects)
                and profile['checkpoint_sha256'] == checkpoint_pin
                and type(profile['failed']) is list and len(profile['failed']) == 1,
                'foo_paired_startup_profile')
        fields = {'schema','operation_sha256','native_unit','native_uid','installer_unit','socket','project',
            'failed_sha256','retrying_sha256','settlements_sha256','settlements','settlement_originals',
            'predecessor_invocation'}
        require(set(checkpoint) == fields and checkpoint['schema'] == 'uif.foo-held-startup-checkpoint/2'
                and checkpoint['project'] == 'UIF' and checkpoint['operation_sha256'] == intent.operation_sha256
                and checkpoint['predecessor_invocation'] == intent.predecessor_invocation
                and digest(profile['failed']) == checkpoint['failed_sha256']
                and digest(profile['retrying']) == checkpoint['retrying_sha256']
                and digest(checkpoint['settlements']) == checkpoint['settlements_sha256'],
                'foo_paired_startup_checkpoint')
        checkpoint_socket = _path(checkpoint['socket'])
        require(checkpoint_socket.suffix == '.sock' and len(bytes(checkpoint_socket)) < 108,
                'foo_paired_startup_checkpoint_socket')
        projected_hold,retries = _capture(dict(failed=profile['failed'][0],retrying=profile['retrying']),direction)
        require(reader['schema'] == 'uif.foo-isolated-readers/3' and reader['isolated_direction'] == direction
                and reader['installation_sha256'] == intent.installation_sha256
                and reader['operation_sha256'] == intent.operation_sha256 and reader['release_sha256'] == release
                and reader['continuation_sha256'] == checkpoint_pin
                and (checkpoint['native_unit'],checkpoint['native_uid'],checkpoint['installer_unit'])
                    == (reader['destination']['unit'],reader['native_uid'],reader['installer_unit']),
                'foo_paired_startup_reader')
        role_units,role_sockets = [],[]
        transport_sockets = {_path(reader['native_socket']),_path(reader['probe_socket'])}
        require(checkpoint_socket not in transport_sockets, 'foo_paired_startup_checkpoint_socket')
        for role in ROLES:
            target = _path(layout['roles'][role]['startup'])
            require(target == folder/'roles'/(role+'.json'), 'foo_paired_startup_role_path')
            _,_,site = member(target)
            require(site.get('schema') == 'uif.foo-isolation-site/1'
                    and site == role_enrollment(**{k:v for k,v in site.items() if k != 'schema'})
                    and site['role'] == role and site['direction'] == direction
                    and site['projects'] == list(projects)
                    and site['operation_sha256'] == intent.operation_sha256
                    and site['installation_sha256'] == intent.installation_sha256
                    and site['installer_unit'] == reader['installer_unit']
                    and site['handoff_path'] == str(folder/'handoff.json')
                    and site['custody_issue_id'] == projected_hold.reservation.issue_id,
                    'foo_paired_startup_role')
            if role == 'native':
                require((site['role_unit'],site['role_uid']) ==
                        (reader['destination']['unit'],reader['native_uid']), 'foo_paired_startup_role_identity')
            elif role == 'probe':
                require((site['role_unit'],site['role_uid']) == (reader['probe_unit'],0),
                        'foo_paired_startup_role_identity')
            else:
                require(site['role_unit'] not in (reader['destination']['unit'],reader['probe_unit'],
                        reader['installer_unit'],reader['delivery_installer_unit']),
                        'foo_paired_startup_role_identity')
            endpoint = _path(site['observer_socket'])
            require(endpoint not in transport_sockets | {checkpoint_socket}, 'foo_paired_startup_role_socket')
            role_units.append(site['role_unit'])
            role_sockets.append(endpoint)
        require(len(set(role_units)) == len(ROLES) and len(set(role_sockets)) == len(ROLES),
                'foo_paired_startup_role_pair')
        excluded()
        return dict(folder=folder,profile_path=profile_path,profile_pin=profile_pin,profile=profile,
                    checkpoint_path=checkpoint_path,checkpoint_pin=checkpoint_pin,checkpoint=checkpoint,
                    reader_path=reader_path,reader_pin=reader_pin,reader=reader,
                    projected_hold=projected_hold,retries=retries)

    initial = manifest()
    stages = {key:material(initial,key) for key in ('forward','inverse')}
    require(stages['forward']['folder'].parent == stages['inverse']['folder'].parent
            and stages['forward']['reader_pin'] != stages['inverse']['reader_pin']
            and stages['forward']['checkpoint_pin'] != stages['inverse']['checkpoint_pin']
            and stages['forward']['checkpoint']['socket'] != stages['inverse']['checkpoint']['socket'],
            'foo_paired_startup_pair')
    owners = {}

    def reservations():
        rows = read_reservations()
        require(type(rows) is tuple and rows and all(type(r) is HeldReservation for r in rows)
                and tuple(r.fence_sha256 for r in rows) == tuple(sorted({r.fence_sha256 for r in rows}))
                and digest(dict(projects=projects,reservations=[asdict(r) for r in rows])) == intent.custody_sha256,
                'foo_paired_startup_reservations')
        return rows

    # The isolated startup owner itself measures live reservations twice in
    # _check. The nested start-action verifier owns the staged material and
    # independent originals only. A standalone preflight needs its own pair
    # of live measurements. Never cache a live read between handshakes.
    enrolled = reservations()
    def verify_material():
        excluded()
        _read(manifest_path,manifest_sha256)
        before = enrolled
        settlement_rows,original_links = read_settlements(intent.operation_sha256,intent.predecessor_invocation)
        require(type(settlement_rows) is list and type(original_links) is list, 'foo_paired_startup_settlement_reader')
        independent_settlements = wire(dict(rows=settlement_rows,originals=original_links))
        verify_settlements(settlement_rows,original_links,before)
        holds,custody = {},{}
        for key in ('forward','inverse'):
            direction = 'forward' if key == 'forward' else 'rollback'
            stage = material(initial,key)
            require(stage == stages[key], 'foo_paired_startup_material_changed')
            profile,checkpoint = stage['profile'],stage['checkpoint']
            hold = read_surviving_original(intent.operation_sha256,intent.predecessor_invocation,direction)
            require(type(hold) is InertUnavailableHold and hold == stage['projected_hold'],
                    'foo_paired_startup_original')
            held = hold.reservation
            pins = {name:getattr(held,name) for name in _CUSTODY}
            actual_custody = _pins(read_custody(held.issue_id))
            require(actual_custody == pins and HeldReservation(held.fence_sha256,held.claim_sha256,
                        held.journal_sha256,held.replay_fence_sha256) in before,
                    'foo_paired_startup_custody')
            verify_settlements(checkpoint['settlements'],checkpoint['settlement_originals'],before)
            require(wire(dict(rows=checkpoint['settlements'],originals=checkpoint['settlement_originals']))
                    == independent_settlements, 'foo_paired_startup_settlements')
            require(all(item['issue_id'] != held.issue_id and item['fence_sha256'] != held.fence_sha256
                        for item in checkpoint['settlement_originals'])
                    and all(item['issue_id'] != candidate['issue_id']
                            and item['issue_identifier'] != candidate['issue_identifier']
                            for item in checkpoint['settlements'] for candidate in [*profile['retrying'],*profile['failed']]),
                    'foo_paired_startup_overlap')
            holds[direction],custody[held.issue_id] = hold,actual_custody
        require(holds['forward'].reservation == holds['rollback'].reservation,
                'foo_paired_startup_original_pair')
        for direction,hold in holds.items():
            require(read_surviving_original(intent.operation_sha256,intent.predecessor_invocation,direction) == hold
                    and _pins(read_custody(hold.reservation.issue_id)) == custody[hold.reservation.issue_id],
                    'foo_paired_startup_original_changed')
        later_rows,later_originals = read_settlements(intent.operation_sha256,intent.predecessor_invocation)
        require(wire(dict(rows=later_rows,originals=later_originals)) == independent_settlements,
                'foo_paired_startup_changed')
        _read(manifest_path,manifest_sha256)
        excluded()
        return True

    def verify_inputs():
        require(reservations() == enrolled and verify_material() and reservations() == enrolled,
                'foo_paired_startup_changed')
        return True

    for key,stage in stages.items():
        direction = 'forward' if key == 'forward' else 'rollback'
        binding = HeldReadBinding(path=stage['reader_path'],sha256=stage['reader_pin'],
                                  verify_exclusion=verify_installer_exclusion)
        require(binding.row == stage['reader'], 'foo_paired_startup_binding')
        def reviewed(start_intent,manifest_pin,start_direction,binding_pin,checkpoint_pin,pair,start_projects,
                     *, _key=key,_direction=direction):
            selected = stages[_key]
            require(start_intent == intent and manifest_pin == manifest_sha256 and start_direction == _direction
                    and binding_pin == selected['reader_pin'] and checkpoint_pin == selected['checkpoint_pin']
                    and start_projects == projects and verify_material() is True,
                    'foo_paired_startup_start_scope')
            result = verify_reviewed_start(start_intent,manifest_pin,start_direction,binding_pin,checkpoint_pin,pair,start_projects)
            require(result is True and verify_material() is True, 'foo_paired_startup_start_unverified')
            return True
        owners[key] = IsolatedStartupOwners(stage['checkpoint_path'],stage['checkpoint_pin'],binding,
            read_surviving_original,read_custody,read_reservations,reviewed)
    require(owners['forward'].binding.barrier == owners['inverse'].binding.barrier,
            'foo_paired_startup_barrier_pair')
    require(verify_material() and reservations() == enrolled, 'foo_paired_startup_changed')
    return PairedStartupOwners(owners['forward'],owners['inverse'],verify_inputs)
