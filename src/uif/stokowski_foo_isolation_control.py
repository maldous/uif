"""Bind the selected Native and Probe handoff to the protected Control reader.

The Control reader is a manifest member. Its deployment-specific Native resume
record is published alongside the handoff after issuance, avoiding a cycle in
the manifest and original digests. No caller-selected command is accepted.
"""
from dataclasses import asdict
from pathlib import Path

from .effect_authority import pinned_sha
from .handoff_store import digest, require
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_held_loop import NativeResumeHandoff
from .stokowski_foo_held_installer import SuccessorControl
from .stokowski_foo_held_transport import _path
from .stokowski_foo_isolation_resume_owner import NativeUserStop, bind_isolation_resume_client
from .stokowski_foo_production_readbacks import bind_foo_live_destination_observer
from .stokowski_foo_successor_journal_inventory import bind_foo_successor_journal_inventory
from .stokowski_foo_successor_reservations import bind_foo_successor_reservation_reader
from .stokowski_foo_writer_barrier import SuccessorSendReadback


def _control(path, pin, binding, intent, projects):
    return _validate_control(protected_record(path), pin, binding, intent, projects)


def _validate_control(row, pin, binding, intent, projects):
    b = binding.row
    require(type(row) is dict and set(row) == {
        'schema','installation_sha256','operation_sha256','binding_sha256','intent_sha256',
        'projects','user_stop_path','user_stop_generation','journal_directory','socket','peer_gid'}
        and row['schema'] == 'uif.foo-isolated-successor-control/1'
        and digest(row) == pinned_sha(pin)
        and row['installation_sha256'] == intent.installation_sha256 == b['installation_sha256']
        and row['operation_sha256'] == intent.operation_sha256 == b['operation_sha256']
        and row['binding_sha256'] == binding.pin == digest(b)
        and row['intent_sha256'] == digest(asdict(intent))
        and b['schema'] == 'uif.foo-isolated-readers/3' and b['isolated_direction'] == 'forward'
        and b['release_sha256'] == intent.successor_release_sha256
        and row['projects'] == list(projects) and len(projects) == 6 and 'UIF' in projects
        and tuple(sorted(set(projects))) == projects
        and type(row['peer_gid']) is int and row['peer_gid'] > 0
        and type(row['user_stop_generation']) is int and row['user_stop_generation'] >= 0,
        'foo_isolation_artifact_control_enrollment')
    socket = _path(row['socket'])
    require(socket.parent.parent == Path('/run') and socket.suffix == '.sock'
            and len(bytes(socket)) < 108
            and all(socket.parent != endpoint.parent for endpoint in binding.endpoints)
            and not _path(row['user_stop_path']).is_relative_to(_path(row['journal_directory'])),
            'foo_isolation_control_paths')
    return row


def _stop(row):
    current = protected_record(row['user_stop_path'])
    require(type(current) is dict and set(current) == {'schema','project','installation_sha256',
            'operation_sha256','generation','user_stop'}
            and current['schema'] == 'uif.foo-control-user-stop/1' and current['project'] == 'UIF'
            and all(current[key] == row[key] for key in ('installation_sha256','operation_sha256')),
            'foo_isolation_control_user_stop')
    value = NativeUserStop(current['generation'], current['user_stop'])
    require(value == NativeUserStop(row['user_stop_generation'], False), 'foo_isolation_control_user_stop')
    return value


def _native(row, binding, intent, manifest, original_pin):
    return dict(schema='uif.foo-isolation-native-resume-owner/1',
        installation_sha256=intent.installation_sha256, operation_sha256=intent.operation_sha256,
        intent_sha256=row['intent_sha256'], original_sha256=pinned_sha(original_pin),
        manifest_sha256=pinned_sha(manifest), selection_sha256=binding.row['selection_sha256'],
        control_sha256=digest(row), projects=row['projects'], native_uid=binding.uids[0],
        native_unit=binding.units[0], installer_unit=binding.units[2],
        journal_directory=row['journal_directory'], user_stop_generation=row['user_stop_generation'])


def _observation(row, binding, intent):
    b = binding.row
    return dict(schema='uif.foo-resume-observation-enrollment/1', custody_sha256=intent.custody_sha256,
        socket=row['socket'], projects=row['projects'], probe_uid=binding.uids[1],
        **{key:b[key] for key in ('installation_sha256','operation_sha256','selection_sha256',
        'release_sha256','continuation_sha256','deployment_sha256','accounting_path',
        'accounting_sha256','destination','native_uid','probe_unit')})


def control_member(layout, pin):
    """Find the actual dedicated record. The held reader cannot stand in for it."""
    readers = layout['roles']['control']['readers']
    path = _path(layout['roles']['native']['startup']).parent.parent/'readers'/'successor-control.json'
    require(str(path) in readers and layout['members'][str(path)]['sha256'] == pinned_sha(pin),
            'foo_isolation_artifact_control_enrollment')
    return path


def verify_staged_control(*, layout, manifest_path, manifest_sha256, pin, binding, intent, projects):
    """Refuse a shared Probe socket directory before any stop or placement."""
    from .stokowski_foo_isolation_artifacts import _json, _read
    from .stokowski_foo_isolation_site import ROLES

    path = control_member(layout, pin)
    manifest = _json(_read(manifest_path, manifest_sha256))

    def staged(target):
        entry = manifest['members'][str(target)]['forward']
        artifact = entry['artifact']
        require(artifact['sha256'] == layout['members'][str(target)]['sha256'],
                'foo_isolation_control_preimage')
        return _json(_read(_path(artifact['path']), artifact['sha256'], entry['custody']))

    control = _validate_control(staged(path), pin, binding, intent, projects)
    directory = _path(control['socket']).parent
    checkpoint = staged(path.parent.parent/'checkpoint.json')
    require(_path(checkpoint['socket']).parent != directory
            and all(_path(staged(layout['roles'][role]['startup'])['observer_socket']).parent != directory
                    for role in ROLES), 'foo_isolation_control_shared_directory')
    _stop(control)


def publish_resume_inputs(*, folder, binding, intent, manifest, original, projects, verify, verify_existing=False):
    from .stokowski_foo_isolation_listener import _publish, _verify_existing
    require(type(verify_existing) is bool, 'foo_isolation_control_original')
    publish = _verify_existing if verify_existing else _publish
    row = _control(folder/'readers/successor-control.json', original['successor_control_sha256'],
                   binding, intent, projects)
    _stop(row)
    require(original['manifest'] == manifest and original['held_intent_sha256'] == digest(asdict(intent))
            and original['isolated_readers']['forward']['binding_sha256'] == binding.pin,
            'foo_isolation_control_original')
    publish(folder/'resume-owner.json', _native(row,binding,intent,manifest,digest(original)), verify)
    publish(folder/'resume-observation.json', _observation(row,binding,intent), verify)


def bind_role_resume(*, launch, role, folder, read_custody, read_resume):
    """Called exclusively by a v3 forward launcher after the installer is listening."""
    from .stokowski_foo_resume_observation import bind_native_resume_observer, serve_probe_resume_observer
    b, intent = launch.binding, launch.intent
    native_path, observation_path = folder/'resume-owner.json', folder/'resume-observation.json'
    native = protected_record(native_path)
    pin = native['control_sha256']
    control_path = folder/'readers/successor-control.json'
    row = _control(control_path,pin,b,intent,launch.projects)
    observation = _observation(row,b,intent)
    def verified():
        return (launch.verify_writer_scope() is True and protected_record(control_path) == row
                and protected_record(observation_path) == observation and protected_record(native_path) == native
                and native == _native(row,b,intent,launch.manifest_sha256,native['original_sha256']))
    require(verified(), 'foo_isolation_control_changed')
    options = dict(enrollment_path=observation_path, enrollment_sha256=digest(observation), verify_scope=verified)
    if role == 'probe':
        return serve_probe_resume_observer(peer_gid=row['peer_gid'], **options)
    require(role == 'native' and callable(read_resume), 'foo_isolation_control_role')
    def activity(manager, loop):
        return bind_native_resume_observer(manager=manager, loop=loop, read_custody=read_custody,
            read_reservations=lambda: read_resume()[1], **options)
    return NativeResumeHandoff(native_path,digest(native),intent,launch.manifest_sha256,b.pin,launch.projects,
        activity, lambda: _stop(row), lambda entry: verified() and read_resume()[0] == digest(entry))


def bind_foo_successor_control(*, enrollment_path, enrollment_sha256, binding, intent, manifest_sha256,
        operation_directory, folder, projects, read_paused_projects, read_authority,
        read_original_reservations, read_inventory_roots, verify_installer_exclusion,
        read_authenticated_roots=None, read_authenticated_successors=None, declarations=None):
    """Keep steady-state send checks independent of the Native event loop.

    Control supplies current pause state. The enrolled Authority and journal
    join authenticates and partitions any new normal-operation reservations.
    Only the protected original cohort is compared to the immutable writer seal.
    """
    row = _control(enrollment_path,enrollment_sha256,binding,intent,projects)
    require(all(callable(port) for port in (read_paused_projects,read_original_reservations,
            read_inventory_roots,verify_installer_exclusion)), 'foo_isolation_control_ports')
    _stop(row)
    def original_inventory():
        held = read_original_reservations()
        require(digest(dict(projects=projects,reservations=[asdict(r) for r in held])) == intent.custody_sha256,
                'foo_isolation_control_custody')
        return tuple((r.fence_sha256,r.journals_sha256,r.replay_fence_sha256) for r in held)

    roots, workspace_root = read_inventory_roots()
    roots = dict(roots)

    def excluded():
        return (verify_installer_exclusion() is True and read_inventory_roots() == (roots,workspace_root)
                and verify_installer_exclusion() is True)

    shared = dict(project='UIF', verify_installer_exclusion=excluded)
    if declarations is not None:
        from .stokowski_foo_successor_declarations import SuccessorDeclarations
        require(type(declarations) is SuccessorDeclarations and read_authenticated_roots is None
                and read_authenticated_successors is None, 'foo_isolation_control_declarations')
        read_authenticated_roots = declarations.roots

        def read_authenticated_successors():
            return declarations.reservations(journals())

    journals = bind_foo_successor_journal_inventory(**shared, roots=roots, workspace_root=workspace_root,
        read_original_inventory=original_inventory, read_authenticated_roots=read_authenticated_roots,
        read_pending=None if declarations is None else declarations.pending,
        read_baseline=None if declarations is None else declarations.baseline,
        read_closed=None if declarations is None else declarations.closed)
    read_successor_reservations = bind_foo_successor_reservation_reader(**shared,
        read_authority=read_authority, read_journal_inventory=journals,
        read_authenticated_successors=read_authenticated_successors)
    baseline, additions = read_successor_reservations()
    require(not additions and baseline == read_original_reservations()
            and digest(dict(projects=projects,reservations=[asdict(r) for r in baseline])) == intent.custody_sha256,
            'foo_isolation_control_custody')
    observe = bind_foo_live_destination_observer(binding.destination)
    selection = binding.row['selection_sha256']

    def verify(i,m,s,p):
        require((i,m,s,p) == (intent,manifest_sha256,selection,enrollment_sha256)
                and verify_installer_exclusion() is True and protected_record(enrollment_path) == row
                and protected_record(folder/'readers/successor-control.json') == row
                and digest(protected_record(binding.destination.selection_path)) == selection,
                'foo_isolation_control_changed')
        _stop(row)
        return True

    def client():
        verify(intent,manifest_sha256,selection,enrollment_sha256)
        original = protected_record(operation_directory/'intent.json')
        require(original['successor_control_sha256'] == enrollment_sha256
                and original['manifest'] == manifest_sha256, 'foo_isolation_control_original')
        expected = _native(row,binding,intent,manifest_sha256,digest(original))
        return bind_isolation_resume_client(enrollment_path=folder/'resume-owner.json',
            enrollment_sha256=digest(expected), intent=intent, manifest_sha256=manifest_sha256,
            operation_directory=operation_directory,endpoint=OwnerEndpoint(binding.endpoints[0],binding.uids[0]),
            separate_observation=True)

    def pauses():
        # The pre-admission dashboard runs on Native's event loop. Once the
        # successor exists, that same loop may be the waiting sender. Never
        # fall back from an unavailable authenticated ingress to cached state.
        barrier = binding.barrier
        try:
            (barrier.directory/barrier.successor_leaf).lstat()
        except FileNotFoundError:
            return read_paused_projects()
        return client().read_paused_projects()

    def current():
        verify(intent,manifest_sha256,selection,enrollment_sha256)
        identity, argv, launcher = observe(binding.destination)
        paused = pauses()
        cohort, _ = read_successor_reservations()
        require(paused == tuple(k for k in projects if k != 'UIF') and paused == pauses()
                and digest(dict(projects=projects,reservations=[asdict(r) for r in cohort])) == intent.custody_sha256
                and observe(binding.destination) == (identity, argv, launcher)
                and verify(intent,manifest_sha256,selection,enrollment_sha256),
                'foo_isolation_control_changed')
        return SuccessorSendReadback(intent.operation_sha256,selection,intent.successor_release_sha256,
                                     identity,paused,cohort)

    return SuccessorControl(enrollment_sha256,verify,lambda *a:client().resume_uif(*a),
        lambda *a:client().observe_resume(*a),current,lambda:client().read_accounted_activity())
