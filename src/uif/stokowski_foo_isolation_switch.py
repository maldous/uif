"""Privileged, operation-scoped wiring between the stop and cold start.

The bootstrap MainPID survives ordinary delivery installer replacement.  The
owner of its ExitStack must keep that stack open through normal operation.
Neither a readback nor a lost acknowledgement can enter a second switch.
"""
from contextlib import ExitStack
from dataclasses import asdict, replace
import os
import select
from threading import Event, Lock, Thread

from .effect_authority import pinned_sha
from .handoff_store import Hold, digest, require
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity, bind_control_systemd_identity
from .stokowski_foo_held_transport import HeldReadBinding
from .stokowski_foo_isolation_artifacts import _path, _read
from .stokowski_foo_isolation_effective import _plan
from .stokowski_foo_isolation_control import verify_staged_control, publish_resume_inputs
from .stokowski_foo_isolation_file_switch import bind_foo_isolation_file_switch
from .stokowski_foo_isolation_issuer import validate_isolation_entry
from .stokowski_foo_isolation_listener import serve_switch_observers
from .stokowski_foo_isolation_service_owner import bind_foo_isolation_service_owner
from .stokowski_foo_isolation_site import ROLES
from .stokowski_foo_isolation_start_owner import bind_foo_isolation_start_owner
from .stokowski_foo_isolation_stop_owner import _read_native_unit, bind_foo_isolation_stop_owner


def _units(plan, services, owners, observer):
    for name, direction in plan['directions'].items():
        units = direction['units']
        require(set(services) == set(units) - {'native', 'authority', 'standby'}
                and observer not in {row['unit'] for row in units.values()},
                'foo_switch_unit_scope')
        for role, service in services.items():
            require(units[role]['unit'] == service['unit']
                    and sorted(t['unit'] for t in units[role]['socket_units'])
                    == sorted(service['socket_units']), 'foo_switch_unit_scope')
        if name != 'predecessor':
            owner = owners['forward' if name == 'forward' else 'rollback']
            require(owner.binding.units == (units['native']['unit'], units['probe']['unit'], observer)
                    and owner.binding.row.get('delivery_installer_unit') == units['installer']['unit']
                    and owner.binding.row['selection_sha256'] ==
                        direction['members'][direction['selector']]['sha256'],
                    'foo_switch_observer_scope')


def _stopped(profile, invocation):
    state = _read_native_unit(profile['native_unit'], profile['control_group'])
    require(state.active_state == 'inactive' and state.sub_state == 'dead'
            and state.main_pid == state.control_pid == 0 and not state.processes
            and state.invocation in ('', invocation) and state.job in ('', '0'),
            'foo_switch_native_running')
    return True


def _before_first_start(directory, *, allow_forward_group=False, allow_native_action=False):
    """An entered start is observation-only, even if its acknowledgement was lost."""
    names = os.listdir(directory)
    allowed = {'service-group-start-forward.json', 'service-group-started-forward.json'} if allow_forward_group else set()
    if allow_native_action:
        allowed.add('native-start-forward.json')
    require(not any(name not in allowed and (
                    name.lstrip('.').startswith(('service-group-start', 'service-start', 'native-start'))
                    or 'rollback' in name or 'resume' in name) for name in names),
            'foo_switch_placed_already_entered')


def _start_placed(*, direction, pin, group, lifetime, listener, ready, start, startup_server,
                  before_start=None, reconcile_only=False, observe_native=None):
    # Type=exec only confirms execve. Keep the transaction's single-purpose
    # startup port live until the authenticated Native exchange actually finishes.
    completed = Event()
    refusal = []
    refusal_lock = Lock()
    wake_write = None

    def complete(error=None):
        nonlocal wake_write
        with refusal_lock:
            if error is not None and not completed.is_set():
                refusal.append(error)
            completed.set()
        if wake_write is not None:
            try:
                os.write(wake_write, b'1')
            except OSError:
                pass

    def cold(connection):
        try:
            # This only returns after the Native peer has completed the
            # authenticated startup exchange.  A quiet peer is unresolved;
            # it is never converted to a second start by elapsed time.
            startup_server(connection)
        except Exception as error:
            # An authenticated refusal, EOF or cancelled peer is a concrete
            # terminal result.  Preserve it for the single starter rather
            # than timing out and treating an unknown original as retryable.
            complete(error)
            raise
        else:
            complete()

    current = lifetime.enter_context(ExitStack())
    listening = current.enter_context(listener(cold))
    ready[direction] = (pin, listening, current)
    require(listening() is True, 'foo_switch_group_start')
    if before_start is not None:
        require(before_start() is True, 'foo_switch_placed_changed')
    if not reconcile_only:
        require(group.start()['started'] is True, 'foo_switch_group_start')
    require(group.reconcile_start()['started'] is True, 'foo_switch_group_start')
    start_receipt = start(direction, pin)
    if not completed.is_set() and observe_native is not None:
        # After the manager reports Native started, its exact invocation has a
        # kernel pidfd.  This turns a pre-handshake process exit into a real
        # lifecycle result, rather than a fabricated elapsed-time failure.
        native = observe_native()
        require(type(native) is ControlProcessIdentity and native.pid > 0
                and type(start_receipt) is dict
                and native.invocation == start_receipt.get('invocation'),
                'foo_switch_native_exit')
        pidfd = os.pidfd_open(native.pid, 0)
        wake_read, wake_write = os.pipe2(os.O_CLOEXEC)

        def close_fd(fd):
            try:
                os.close(fd)
            except OSError:
                pass

        current.callback(close_fd, pidfd)
        current.callback(close_fd, wake_read)
        current.callback(close_fd, wake_write)

        def native_lifecycle():
            poller = select.poll()
            poller.register(pidfd, select.POLLIN | select.POLLHUP | select.POLLERR)
            poller.register(wake_read, select.POLLIN | select.POLLHUP | select.POLLERR)
            for fd, events in poller.poll():
                if fd == pidfd and events & (select.POLLIN | select.POLLHUP | select.POLLERR):
                    complete(Hold('foo_switch_native_exit'))
                return

        # Completion may have won the narrow interval after the first check;
        # in that case no watcher is needed.  A pidfd already signalled before
        # this point is still observed by poll when the exchange is pending.
        if not completed.is_set():
            Thread(target=native_lifecycle, daemon=True).start()
    completed.wait()
    with refusal_lock:
        if refusal:
            raise refusal[0]
    require(listening() is True, 'foo_switch_cold_unconfirmed')


def _transfer(*, direction, pin, group, files, lifetime, listener, ready, start, startup_server,
              previous, observe_native=None):
    require(group.stop()['stopped'] is True, 'foo_switch_group_stop')
    if previous is not None:
        previous.close()
    require(files.apply_files(direction, pin) is True, 'foo_switch_placement')
    _start_placed(direction=direction, pin=pin, group=group, lifetime=lifetime, listener=listener,
        ready=ready, start=start, startup_server=startup_server, observe_native=observe_native)


def bind_foo_isolation_switch(*, enrollment_path, enrollment_sha256, stop_enrollment_path,
        stop_enrollment_sha256, lifetime, serve_coupled_owner, intent, manifest_path, manifest_sha256,
        effective_plan_path, effective_plan_sha256, operation_directory, forward_owners, rollback_owners,
        artifacts, verify_installer_exclusion, verify_persistent_exclusion, read_reservations,
        successor_control, projects, repair=None):
    """Bind normal switch/restore and a first-start-only placed continuation.

    continue_placed(intent, manifest, pin, startup_server) authenticates an
    existing forward switch and placed files without repeating placement or
    stop. Once any start action exists, only the original observation ports
    remain usable; continuation never retries an uncertain service start. A
    separately verified repair permits only reconciliation of that exact group
    start and the first Native start, with no new group start or placement.
    A fresh repaired owner can also reattach read-only observers for an entered
    live Native start; that path never grants another cold startup exchange.
    """
    repair_verify = None if repair is None else getattr(repair, 'verify', None)
    repair_group_pin = None if repair is None else pinned_sha(getattr(repair, 'group_start_sha256', None))
    require(repair is None or callable(repair_verify), 'foo_switch_repair_binding')
    profile = protected_record(enrollment_path)
    require(type(lifetime) is ExitStack and type(profile) is dict and set(profile) == {
        'schema', 'installation_sha256', 'operation_sha256', 'intent_sha256', 'manifest_sha256',
        'original_sha256', 'observer_unit', 'target_roots', 'artifact_roots', 'services', 'native_start',
        'control_directory', 'peer_gid', 'effective_plan_sha256'}
        and profile['schema'] == 'uif.foo-isolation-switch-owner/1'
        and digest(profile) == pinned_sha(enrollment_sha256)
        and profile['intent_sha256'] == digest(asdict(intent))
        and profile['operation_sha256'] == intent.operation_sha256
        and profile['installation_sha256'] == intent.installation_sha256
        and profile['manifest_sha256'] == manifest_sha256
        and profile['effective_plan_sha256'] == effective_plan_sha256
        and type(profile['peer_gid']) is int and profile['peer_gid'] > 0
        and all(type(profile[key]) is list and profile[key] for key in ('target_roots','artifact_roots')),
        'foo_switch_enrollment')
    owners = dict(forward=forward_owners, rollback=rollback_owners)
    plan = _plan(_read(effective_plan_path, effective_plan_sha256))
    require(plan['installation_sha256'] == intent.installation_sha256
            and plan['manifest_sha256'] == manifest_sha256, 'foo_switch_plan')
    pins = {}
    for key in ('services', 'native_start', 'control_directory'):
        ref = profile[key]
        path = _path(ref['path'])
        pins[key] = protected_record(path)
        require(set(ref) == {'path','sha256'} and digest(pins[key]) == pinned_sha(ref['sha256']),
                'foo_switch_reference')
    _units(plan, pins['services']['roles'], owners, profile['observer_unit'])
    control = pins['control_directory']
    require(control['operation_sha256'] == intent.operation_sha256, 'foo_switch_control_directory')
    stop_profile = protected_record(stop_enrollment_path)
    native = pins['native_start']
    require(digest(stop_profile) == pinned_sha(stop_enrollment_sha256)
            and native['stop_enrollment_sha256'] == stop_enrollment_sha256
            and native['original_sha256'] == profile['original_sha256'] == stop_profile['original_sha256']
            and native['native_unit'] == stop_profile['native_unit'] == forward_owners.binding.units[0]
            and native['native_unit'] == pins['services']['native_unit']
            and native['control_group'] == stop_profile['control_group']
            and tuple(native['projects']) == projects == tuple(stop_profile['projects']),
            'foo_switch_native_scope')
    observe = bind_control_systemd_identity(profile['observer_unit'])
    identity = observe()
    observe_native_identity = bind_control_systemd_identity(native['native_unit'])
    barrier = forward_owners.binding.barrier
    ready = {}

    def exclusive():
        require(os.getresuid() == (0,)*3 and identity.pid == os.getpid() and observe() == identity
                and verify_installer_exclusion() is True and protected_record(enrollment_path) == profile,
                'foo_switch_exclusion')
        return True

    exclusive()
    shared = dict(intent=intent, manifest_sha256=manifest_sha256, operation_directory=operation_directory,
        verify_installer_exclusion=exclusive, verify_persistent_exclusion=verify_persistent_exclusion)
    common = dict(**shared, read_reservations=read_reservations, barrier=barrier)

    def original():
        value = protected_record(operation_directory/'intent.json')
        require(digest(value) == profile['original_sha256']
                and value['successor_control_sha256'] == successor_control.enrollment_sha256,
                'foo_switch_original')
        return value

    def verified_repair():
        require(exclusive() and repair is not None and repair.verify == repair_verify
                and repair.group_start_sha256 == repair_group_pin
                and digest(protected_record(operation_directory/'service-group-start-forward.json'))
                    == repair_group_pin, 'foo_switch_repair')
        require(repair_verify() is True and exclusive()
                and digest(protected_record(operation_directory/'service-group-start-forward.json'))
                    == repair_group_pin, 'foo_switch_repair')
        return True

    def effective(direction):
        return exclusive() and artifacts.verify_effective_state(intent, original(), direction) is True

    def selected(i, manifest, direction, record):
        return (i == intent and manifest == manifest_sha256
                and record == protected_record(operation_directory/('held-switch-'+direction+'.json'))
                and (repair is None or direction == 'forward' and verified_repair())
                and effective('forward' if direction == 'forward' else 'inverse'))

    def listening(i, manifest, direction, pin):
        return (i == intent and manifest == manifest_sha256 and direction in ready
                and ready[direction][0] == pin and ready[direction][1]() is True)

    def observe_start(operation, direction, entry_pin):
        if repair is not None and direction == 'forward' and 'forward' not in ready:
            names = os.listdir(operation_directory)
            if 'native-start-forward.json' in names and 'native-started-forward.json' not in names:
                require(operation == intent.operation_sha256, 'foo_switch_reattach_operation')
                def refuse_cold(connection):
                    require(False, 'foo_switch_reattach_cold_refused')
                reattach_forward(intent, manifest_sha256, entry_pin, refuse_cold)
        return starts.observe_start(operation, direction, entry_pin)

    stops = bind_foo_isolation_stop_owner(enrollment_path=stop_enrollment_path,
        enrollment_sha256=stop_enrollment_sha256, observe_start=observe_start, **common)
    starts = bind_foo_isolation_start_owner(enrollment_path=_path(profile['native_start']['path']),
        enrollment_sha256=profile['native_start']['sha256'], observe_stop=stops.observe_stop,
        verify_selected=selected, verify_observer_ready=listening, **common)

    def bind(direction, *, placed=False, observing=False, recovering=False):
        target = 'forward' if direction == 'forward' else 'inverse'
        phase = 'apply' if direction == 'forward' else 'rollback'
        owner = owners[direction]
        layout = plan['directions'][target]
        if direction == 'forward':
            verify_staged_control(layout=layout, manifest_path=manifest_path, manifest_sha256=manifest_sha256,
                pin=successor_control.enrollment_sha256, binding=owner.binding, intent=intent, projects=projects)
        sites = {role: _path(layout['roles'][role]['startup']) for role in ROLES}
        folder = sites['native'].parent.parent
        checkpoint = folder / 'checkpoint.json'
        reader = folder / 'readers' / 'native.json'
        require(all(path == folder/'roles'/(role+'.json') for role,path in sites.items())
                and layout['members'][str(checkpoint)]['sha256'] == owner.checkpoint_sha256
                and layout['members'][str(reader)]['sha256'] == owner.binding.pin
                and str(reader) in layout['roles']['native']['readers']
                and digest(protected_record(owner.checkpoint_path)) == owner.checkpoint_sha256
                and digest(protected_record(owner.binding.path)) == owner.binding.pin,
                'foo_switch_site_paths')

        def switch(request, manifest, pin, startup_server):
            require((repair is None or direction == 'forward' and placed)
                    and (not observing or repair is not None and direction == 'forward' and placed),
                    'foo_switch_repair_scope')
            require(request == intent and manifest == manifest_sha256 and callable(startup_server)
                    and direction not in ready and (not placed or direction == 'forward')
                    and exclusive(), 'foo_switch_request')
            if placed and not recovering:
                _before_first_start(operation_directory, allow_forward_group=repair is not None,
                                    allow_native_action=observing)
            issued = original()
            def prior():
                value = protected_record(operation_directory/('held-'+phase+'.json'))
                validate_isolation_entry(value, intent=intent, manifest=manifest,
                                         original=issued, barrier=barrier, phase=phase)
                return value
            stop = prior()
            receipt = stops.observe_stop(intent.operation_sha256, direction, digest(stop))
            require(receipt['stopped'] is True and receipt['entry_sha256'] == digest(stop)
                    and receipt['custody_sha256'] == intent.custody_sha256, 'foo_switch_stop')
            def marker():
                value = protected_record(operation_directory/('held-switch-'+direction+'.json'))
                require(digest(value) == pin and value == dict(schema='uif.foo-isolation-switch/1',
                    operation_sha256=intent.operation_sha256, direction=direction, manifest_sha256=manifest,
                    intent_sha256=digest(asdict(intent)), original_sha256=digest(issued),
                    predecessor_invocation=stop['predecessor_invocation'], stop_entry_sha256=digest(stop),
                    stop_receipt_sha256=digest(receipt), binding_sha256=owner.binding.pin,
                    checkpoint_sha256=owner.checkpoint_sha256, release_sha256=layout['release_sha256'],
                    selection_sha256=owner.binding.row['selection_sha256']), 'foo_switch_marker')
                return value
            def scope():
                return (exclusive() and original() == issued and barrier.read_immutable_seal_evidence(
                            intent, manifest).manifest_sha256 == manifest
                        and digest(marker()) == pin and prior() == stop
                        and (repair is None or verified_repair()))
            def fenced():
                return (scope() and barrier.sealed(intent, manifest) and not barrier.successor_entered()
                        and verify_persistent_exclusion(intent, manifest, digest(stop)) is True
                        and digest(dict(projects=projects, reservations=[asdict(r) for r in read_reservations()]))
                            == intent.custody_sha256)
            def parked():
                return _stopped(native, stop['predecessor_invocation']) and group.reconcile_stop()['stopped'] is True
            def live_native():
                action = protected_record(operation_directory/'native-start-forward.json')
                old = protected_record(operation_directory/'native-stop-forward.json')
                require(type(old.get('manager')) is dict and type(old['manager'].get('main_pid')) is int
                        and old['manager']['main_pid'] > 0
                        and old.get('schema') == 'uif.foo-isolation-native-stop-action/2'
                        and old.get('operation_sha256') == intent.operation_sha256
                        and old.get('direction') == 'forward' and old.get('entry_sha256') == digest(stop)
                        and old.get('invocation') == stop['predecessor_invocation']
                        and old.get('unit') == native['native_unit']
                        and old.get('control_group') == native['control_group']
                        and old.get('enrollment_sha256') == stop_enrollment_sha256,
                        'foo_switch_reattach_native_original')
                expected = dict(schema='uif.foo-isolation-native-start-action/1',
                    operation_sha256=intent.operation_sha256, direction='forward', entry_sha256=pin,
                    enrollment_sha256=profile['native_start']['sha256'], stop_entry_sha256=digest(stop),
                    stop_receipt_sha256=digest(receipt), unit=native['native_unit'],
                    previous_pid=old['manager']['main_pid'], previous_invocation=stop['predecessor_invocation'],
                    launcher_sha256=native['directions']['forward']['launcher_sha256'])
                require(action == expected, 'foo_switch_reattach_native_original')
                current = _read_native_unit(native['native_unit'], native['control_group'])
                require(current.active_state == 'active' and current.sub_state == 'running'
                        and type(current.main_pid) is int and current.main_pid > 0
                        and current.main_pid != expected['previous_pid'] and current.control_pid == 0
                        and current.main_pid in current.processes and current.control_group == native['control_group']
                        and current.invocation and current.invocation != expected['previous_invocation']
                        and current.job in ('', '0'), 'foo_switch_reattach_native_running')
                return current.main_pid, current.invocation

            def group_terminal():
                value = protected_record(operation_directory/'service-group-started-forward.json')
                require(type(value) is dict and set(value) == {'schema','action_sha256','states','receipt'}
                        and value['schema'] == 'uif.foo-isolation-service-started/1'
                        and value['action_sha256'] == repair_group_pin and type(value['states']) is dict
                        and value['receipt'] == dict(operation_sha256=intent.operation_sha256,
                            started=True, action_sha256=repair_group_pin), 'foo_switch_reattach_group_terminal')
                return value
            files = bind_foo_isolation_file_switch(manifest_path=manifest_path, manifest_sha256=manifest,
                entry_sha256=pin, target_roots=tuple(profile['target_roots']),
                artifact_roots=tuple(profile['artifact_roots']), verify_exclusion=fenced, verify_stopped=parked,
                verify_review=lambda: artifacts.verify_reviewed_packages(intent, issued))
            group = bind_foo_isolation_service_owner(enrollment_path=_path(profile['services']['path']),
                enrollment_sha256=profile['services']['sha256'], direction=direction,
                read_switch_intent=marker, read_prior_stop=prior,
                verify_files=lambda: (verified_repair() and effective('forward') if repair is not None
                                      else files.verify_files(direction)),
                verify_reloaded=lambda: effective(target) and (bool(live_native()) if observing else
                    _stopped(native, stop['predecessor_invocation'])), **shared)
            def listener(cold):
                # Before selection the installer uses independent protected
                # copies. Runtime roles can read only the selected twins.
                deployed = HeldReadBinding(path=reader, sha256=owner.binding.pin, verify_exclusion=scope)
                require(deployed.row == owner.binding.row and deployed.barrier == barrier
                        and digest(protected_record(checkpoint)) == owner.checkpoint_sha256,
                        'foo_switch_installed_observer')
                runtime = replace(owner, binding=deployed, checkpoint_path=checkpoint)
                if direction == 'forward':
                    publish_resume_inputs(folder=folder,binding=deployed,intent=intent,manifest=manifest,
                                          original=issued,projects=projects,verify=scope,
                                          **({'verify_existing': True} if placed else {}))
                def resume_evidence():
                    path = operation_directory/'held-resume.json'
                    before = protected_record(path)
                    require(before['original_sha256'] == digest(issued)
                            and before['switch_entry_sha256'] == pin and scope(),
                            'foo_switch_resume_origin')
                    rows = read_reservations()
                    require(protected_record(path) == before and scope(), 'foo_switch_resume_changed')
                    return digest(before),rows
                return serve_switch_observers(read_resume=resume_evidence if direction == 'forward' else None,
                    serve_coupled_owner=serve_coupled_owner, site_paths=sites,
                    site_pins={role: layout['members'][str(path)]['sha256'] for role,path in sites.items()},
                    owners=runtime, intent=intent, manifest_sha256=manifest, peer_gid=profile['peer_gid'],
                    read_successor=successor_control.read_successor, verify_writer_scope=scope,
                    startup_server=cold, control_directory=tuple(control[k] for k in ('device','inode','gid')),
                    **({'verify_existing': True} if placed else {}))
            if recovering:
                require(placed and direction=='forward' and repair is not None and fenced()
                        and repair.phase in ('initial','stopped','native') and repair.coverage()
                        and artifacts.verify_reviewed_packages(intent,issued) is True and effective('forward')
                        and group_terminal() and (live_native() if repair.phase=='initial' else
                            repair.stopped() if repair.phase=='stopped' else
                            repair.descendant(repair.old['receipt'])==repair.live['native'][1])
                        and starts.observe_start(intent.operation_sha256,direction,pin)==repair.old['receipt'],
                        'foo_switch_cold_original')
                active = lifetime.enter_context(ExitStack())
                listening = active.enter_context(listener(startup_server))
                require(listening() and fenced(),'foo_switch_cold_observers')
                ready[direction] = (pin, listening, active)
                return listening
            if observing:
                def reattach_ready():
                    _before_first_start(operation_directory, allow_forward_group=True, allow_native_action=True)
                    require(fenced() and artifacts.verify_reviewed_packages(intent, issued) is True
                            and verified_repair() and effective('forward'), 'foo_switch_reattach_scope')
                    current = live_native()
                    terminal = group_terminal()  # Missing terminal must never invoke its publisher.
                    require(group.reconcile_start()['started'] is True and group_terminal() == terminal
                            and live_native() == current and fenced(), 'foo_switch_reattach_changed')
                    _before_first_start(operation_directory, allow_forward_group=True, allow_native_action=True)
                    return current, digest(terminal)

                current = reattach_ready()
                attached = lifetime.enter_context(ExitStack())
                listening = attached.enter_context(listener(startup_server))
                require(listening() is True and reattach_ready() == current, 'foo_switch_reattach_changed')
                ready[direction] = (pin, listening, attached)
                return
            if placed:
                def placed_ready():
                    _before_first_start(operation_directory, allow_forward_group=repair is not None)
                    require(fenced() and artifacts.verify_reviewed_packages(intent, issued) is True,
                            'foo_switch_placed_preflight')
                    placement = (verified_repair() and effective('forward')
                                 and _stopped(native, stop['predecessor_invocation'])
                                 and group.reconcile_start()['started'] is True if repair is not None
                                 else parked() and files.verify_files('forward') is True)
                    require(fenced() and placement and fenced(),
                            'foo_switch_placed_preflight')
                    _before_first_start(operation_directory, allow_forward_group=repair is not None)
                    return True

                placed_ready()
                # The normal continuation defers loaded-manager verification
                # to group.start's reviewed reload. An approved repair instead
                # authenticates the already-started group without replaying it.
                _start_placed(direction=direction, pin=pin, group=group, lifetime=lifetime,
                    listener=listener, ready=ready, start=starts.start, startup_server=startup_server,
                    before_start=placed_ready, reconcile_only=repair is not None,
                    observe_native=observe_native_identity)
                return
            require(fenced() and _stopped(native, stop['predecessor_invocation'])
                    and effective('predecessor' if direction == 'forward' else 'forward') and fenced(),
                    'foo_switch_preflight')
            _transfer(direction=direction, pin=pin, group=group, files=files, lifetime=lifetime,
                listener=listener, ready=ready, start=starts.start, startup_server=startup_server,
                previous=ready['forward'][2] if direction == 'rollback' and 'forward' in ready else None,
                observe_native=observe_native_identity)
        return switch

    if callable(getattr(repair,'prepare',None)):
        attach = bind('forward',placed=True,recovering=True)
        repair.prepare(lambda serve:attach(intent,manifest_sha256,
            digest(protected_record(operation_directory/'held-switch-forward.json')),serve))
    placed_forward = bind('forward', placed=True)
    reattach_forward = bind('forward', placed=True, observing=True) if repair is not None else None

    def continue_placed(intent, manifest, pin, startup_server):
        return placed_forward(intent, manifest, pin, startup_server)

    def stop(*args, **kwargs):
        require(repair is None, 'foo_switch_repair_scope')
        return stops.stop(*args, **kwargs)

    return dict(switch=bind('forward'), restore=bind('rollback'), continue_placed=continue_placed,
                observe_start=observe_start,
                stop=stops.stop if repair is None else stop, observe_stop=stops.observe_stop)
