"""Authenticated Native-loop UIF resume original and its root installer client.

A lost response only permits observation of the same entry. A later user stop
never becomes permission to replay resume, including when its reply was lost.
"""
import asyncio
import logging
from hashlib import sha256
from dataclasses import asdict, dataclass, fields, replace
import os
from pathlib import Path
import secrets
import inspect
import re
import select
import socket
import threading
import time as _time
from time import monotonic, time

from .effect_authority import pinned_sha
from .handoff_store import Hold, decode, digest, require, wire
from .stokowski_cloudflare.native_composition import (
    _handoff_directory, _publish_private_original, _retained_handoff_bytes,
)
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint, _read_deadline
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity, bind_control_systemd_identity
from .stokowski_foo_held_cutover import (
    HeldOverlayIntent, HeldReadback, HeldReservation, custody_sha256,
)
from .stokowski_foo_install_notice import _peer
from .stokowski_foo_held_installer import _port_identity
from .stokowski_diagnostics import record_diagnostic

SCHEMA = 'uif.foo-isolation-native-resume/1'
LIMIT = 16384
_WORK_BUDGET = 10
_POST_EFFECT_RESERVE = 2
_REPLY_BUDGET = 2


def _remaining(deadline, clock):
    remaining = deadline-clock()
    require(type(remaining) in (int,float) and remaining > 0,
            'foo_isolation_resume_budget')
    return remaining


def _peer_connected(peer):
    """A half-closed request is normal; a fully gone caller is not authority.

    The client shuts down its write half after its exact request, so POLLIN is
    expected while it waits for the reply.  Only terminal poll states prove the
    authenticated peer has disappeared.  This is deliberately not a timer.
    """
    poller = select.poll()
    poller.register(peer, select.POLLERR | select.POLLHUP | select.POLLNVAL)
    return not any(events & (select.POLLERR | select.POLLHUP | select.POLLNVAL)
                   for _, events in poller.poll(0))


def _read_event_reply(peer, *, limit, pending=None):
    """Read one bounded reply while the authenticated peer remains connected.

    Each recv is bounded; a quiet peer is uncertainty, not evidence of failure
    or permission to start another request.  EOF is the only completion before
    decode, and a disconnect is refused by the caller's identity recheck.
    """
    out = bytearray()
    while len(out) <= limit:
        try:
            chunk = peer.recv(min(4096, limit + 1 - len(out)))
        except socket.timeout:
            if pending is not None:
                pending()
            continue
        if not chunk:
            return bytes(out)
        out.extend(chunk)
    raise Hold('foo_isolation_resume_size')


@dataclass(frozen=True)
class NativeUserStop:
    generation: int
    user_stop: bool

    def __post_init__(self):
        require(type(self.generation) is int and self.generation >= 0 and type(self.user_stop) is bool,
                'foo_isolation_resume_user_stop')


@dataclass(frozen=True)
class NativeResumeClient:
    resume_uif: object
    observe_resume: object
    read_accounted_activity: object
    read_paused_projects: object


def _activity(value):
    require(type(value) is dict and set(value) == {field.name for field in fields(HeldReadback)}
            and type(value['paused_projects']) is list and type(value['reservations']) is list
            and all(type(row) is dict and set(row) == {field.name for field in fields(HeldReservation)}
                    for row in value['reservations']), 'foo_isolation_resume_activity')
    return HeldReadback(**dict(value, paused_projects=tuple(value['paused_projects']),
        reservations=tuple(HeldReservation(**row) for row in value['reservations'])))


def _enrollment(path,pin,intent,manifest):
    profile = protected_record(path)
    require(type(intent) is HeldOverlayIntent and type(profile) is dict and digest(profile) == pinned_sha(pin)
            and set(profile) == {'schema','installation_sha256','operation_sha256','intent_sha256',
                'manifest_sha256','original_sha256','selection_sha256','control_sha256','projects',
                'native_uid','native_unit','installer_unit','journal_directory','user_stop_generation'}
            and profile['schema'] == 'uif.foo-isolation-native-resume-owner/1'
            and profile['installation_sha256'] == intent.installation_sha256
            and profile['operation_sha256'] == intent.operation_sha256
            and profile['intent_sha256'] == digest(asdict(intent))
            and profile['manifest_sha256'] == pinned_sha(manifest)
            and type(profile['native_uid']) is int and profile['native_uid'] > 0
            and all(type(profile[key]) is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.@-]*[.]service',profile[key])
                    for key in ('native_unit','installer_unit'))
            and profile['native_unit'] != profile['installer_unit']
            and type(profile['projects']) is list and len(profile['projects']) == 6
            and profile['projects'] == sorted(set(profile['projects'])) and 'UIF' in profile['projects']
            and type(profile['user_stop_generation']) is int and profile['user_stop_generation'] >= 0,
            'foo_isolation_resume_enrollment')
    for key in ('original_sha256','selection_sha256','control_sha256'):
        pinned_sha(profile[key])
    directory = Path(profile['journal_directory'])
    require(directory.is_absolute() and directory != Path('/') and '..' not in directory.parts,
            'foo_isolation_resume_journal')
    return profile


def _entry(entry,pin,profile,intent):
    require(type(entry) is dict and digest(entry) == pinned_sha(pin) and set(entry) == {
        'schema','operation_sha256','original_sha256','manifest_sha256','control_sha256',
        'selection_sha256','stop_entry_sha256','switch_entry_sha256','custody_sha256','retained'}
        and entry == dict(entry,schema='uif.foo-isolated-resume/1',operation_sha256=intent.operation_sha256,
            original_sha256=profile['original_sha256'],manifest_sha256=profile['manifest_sha256'],
            control_sha256=profile['control_sha256'],selection_sha256=profile['selection_sha256'],
            custody_sha256=intent.custody_sha256)
        and type(entry['retained']) is dict and set(entry['retained']) == {
            'invocation','accounting_epoch','accounting_baseline','retained_projection_sha256',
            'settlements_sha256','reservations_sha256'}, 'foo_isolation_resume_entry')
    for key in ('stop_entry_sha256','switch_entry_sha256'):
        pinned_sha(entry[key])
    for key,value in entry['retained'].items():
        if key != 'invocation':
            pinned_sha(value)
    return entry


def bind_native_isolation_resume_owner(*, manager, loop, enrollment_path, enrollment_sha256,
        intent, manifest_sha256, read_activity_on_loop, read_user_stop_on_loop, verify_scope_on_loop,
        observe_native=None, observe_installer=None, clock=time, monotonic_clock=monotonic):
    """Bind on the Native loop; return its existing socket dispatch receiver.

    read_activity_on_loop(deadline) supplies authenticated HeldReadback under
    the request's absolute monotonic deadline. The user-stop
    reader supplies NativeUserStop from the durable Control stop state. The
    scope verifier(entry) authenticates original/selection/effect fences for
    this entry independently of the resume outcome. No pool-only bypass exists.
    """
    require(asyncio.get_running_loop() is loop and all(callable(port) for port in
        (read_activity_on_loop,read_user_stop_on_loop,verify_scope_on_loop,clock,monotonic_clock))
        and callable(getattr(manager,'resume',None)), 'foo_isolation_resume_binding')
    profile = _enrollment(enrollment_path,enrollment_sha256,intent,manifest_sha256)
    native = observe_native or bind_control_systemd_identity(profile['native_unit'])
    installer = observe_installer or bind_control_systemd_identity(profile['installer_unit'])
    directory = Path(profile['journal_directory'])
    projects = tuple(profile['projects'])
    thread = threading.get_ident()
    from .stokowski_cloudflare.launcher import _isolated_resume_check
    resume_method = manager.resume
    require(_port_identity(resume_method) not in {_port_identity(port) for port in (
        read_activity_on_loop,read_user_stop_on_loop,verify_scope_on_loop,native,installer,clock,
        monotonic_clock)},
        'foo_isolation_resume_ports')
    leaf = 'native-isolation-resume-'+intent.operation_sha256+'.json'
    result_leaf = 'native-isolation-resumed-'+intent.operation_sha256+'.json'

    def owner():
        selected = native()
        require(type(selected) is ControlProcessIdentity and selected.pid == os.getpid()
                and os.getresuid() == (profile['native_uid'],)*3
                and _enrollment(enrollment_path,enrollment_sha256,intent,manifest_sha256) == profile,
                'foo_isolation_resume_native')
        return selected

    def on_loop():
        require(asyncio.get_running_loop() is loop and threading.get_ident() == thread
                and manager.resume == resume_method and tuple(sorted(manager.orchestrators)) == projects,
                'foo_isolation_resume_loop')

    def user_state():
        stopped = read_user_stop_on_loop()
        require(type(stopped) is NativeUserStop and stopped.user_stop is False
                and stopped.generation == profile['user_stop_generation'], 'foo_isolation_resume_user_stop')
        return stopped

    def retained_activity(entry,paused,deadline):
        on_loop(); current = owner(); user_state()
        require(verify_scope_on_loop(entry) is True,'foo_isolation_resume_scope')
        if deadline is not None:
            _remaining(deadline,monotonic_clock)
        row = read_activity_on_loop(deadline)
        require(type(row) is HeldReadback and row.installation_sha256 == intent.installation_sha256
                and row.release_sha256 == intent.successor_release_sha256
                and row.invocation == current.invocation == entry['retained']['invocation']
                and row.paused_projects == paused
                and tuple(sorted(name for name in manager.orchestrators if manager.pool.is_paused(name))) == paused
                and row.active_workers == row.active_writes == 0 and row.epoch_model_calls == row.epoch_live_effects == 0
                and custody_sha256(replace(row,paused_projects=projects)) == intent.custody_sha256
                and dict(invocation=row.invocation,accounting_epoch=row.accounting_epoch,
                    accounting_baseline=row.accounting_baseline,retained_projection_sha256=row.retained_projection_sha256,
                    settlements_sha256=row.settlements_sha256,reservations_sha256=digest([asdict(r) for r in row.reservations]))
                    == entry['retained'], 'foo_isolation_resume_state')
        require(owner() == current and verify_scope_on_loop(entry) is True and user_state() == NativeUserStop(
            profile['user_stop_generation'],False),'foo_isolation_resume_changed')
        if deadline is not None:
            _remaining(deadline,monotonic_clock)
        return current,row

    def boundary(current, row, paused, caller, task, deadline, request, stamp):
        # The verified sample lives only on this task's synchronous stack.
        # Never carry its result across a local effect, await, or a new request.
        on_loop()
        require(asyncio.current_task() is task and installer() == caller
                and owner() == current and user_state().user_stop is False
                and tuple(sorted(k for k in manager.orchestrators if manager.pool.is_paused(k))) == paused
                and row.paused_projects == paused
                and digest(request['entry']) == request['entry_sha256']
                and (digest(request),digest(asdict(row)),current,caller,task) == stamp,
                'foo_isolation_resume_changed')
        if deadline is not None:
            _remaining(deadline,monotonic_clock)

    def read(fd,name):
        raw = _retained_handoff_bytes(fd,name,LIMIT)
        value = decode(raw,limit=LIMIT)
        require(type(value) is dict and raw == wire(value),'foo_isolation_resume_original')
        return value

    async def handle(request,caller,work_deadline,effect_deadline,event_driven,peer):
        on_loop()
        def caller_present():
            require(not event_driven or _peer_connected(peer), 'foo_isolation_resume_disconnected')
        entry = _entry(request['entry'],request['entry_sha256'],profile,intent)
        require(installer() == caller,'foo_isolation_resume_caller')
        if request['action'] in ('activity','activity-event'):
            resumed = tuple(project for project in projects if project != 'UIF')
            paused = tuple(sorted(name for name in manager.orchestrators if manager.pool.is_paused(name)))
            require(paused in (projects,resumed),'foo_isolation_resume_activity')
            current,row = retained_activity(entry,paused,None if event_driven else work_deadline)
            require(installer() == caller,'foo_isolation_resume_changed')
            if request['action'] == 'activity-event':
                require(owner() == current and digest(entry) == request['entry_sha256']
                        and user_state().user_stop is False,'foo_isolation_resume_changed')
                return dict(schema='uif.foo-accounted-event/1', request_sha256=digest(request),
                            owner=asdict(current), caller=asdict(caller), activity=asdict(row),
                            generation=profile['user_stop_generation'])
            return asdict(row)
        expected = dict(schema='uif.foo-native-resume-action/1',enrollment_sha256=enrollment_sha256,
            operation_sha256=intent.operation_sha256,entry_sha256=request['entry_sha256'],entry=entry,
            user_stop_generation=profile['user_stop_generation'])
        task = asyncio.current_task()
        with _handoff_directory(directory) as fd:
            if request['action'] in ('resume','resume-local'):
                require({leaf,result_leaf}.isdisjoint(os.listdir(fd)),'foo_isolation_resume_replay')
                current = owner()
                pre = stamp = None
                def before_original():
                    nonlocal pre,stamp
                    require(pre is None, 'foo_isolation_resume_replay')
                    caller_present()
                    selected,pre = retained_activity(entry,projects,None if event_driven else effect_deadline)
                    require(selected == current and {leaf,result_leaf}.isdisjoint(os.listdir(fd)),
                            'foo_isolation_resume_changed')
                    stamp = (digest(request),digest(asdict(pre)),selected,caller,task)
                    boundary(current,pre,projects,caller,task,None if event_driven else effect_deadline,request,stamp)
                    caller_present()
                if not event_driven:
                    _remaining(effect_deadline,monotonic_clock)
                _publish_private_original(fd,leaf,wire(expected),prefix='.native-resume-',before_publish=before_original)
                require(pre is not None and read(fd,leaf) == expected and result_leaf not in os.listdir(fd)
                        and verify_scope_on_loop(entry) is True, 'foo_isolation_resume_changed')
                caller_present()
                boundary(current,pre,projects,caller,task,None if event_driven else effect_deadline,request,stamp)
                # The manager's normal retirement guard needs an *already*
                # admitted successor. This one local state change precedes that
                # admission. Authenticate the exact guarded method at use and
                # keep the independent effect/tick fences in place.
                used = False

                def authorize(target, method):
                    nonlocal used
                    on_loop()
                    caller_present()
                    require(not used and target is manager and asyncio.current_task() is task
                            and method is getattr(resume_method, '__func__', None)
                            and manager.pool.is_paused('UIF')
                            and read(fd,leaf) == expected and installer() == caller
                            and user_state().user_stop is False, 'foo_isolation_resume_transition')
                    boundary(current,pre,projects,caller,task,None if event_driven else effect_deadline,request,stamp)
                    caller_present()
                    used = True
                    return True

                require(_isolated_resume_check.get() is None, 'foo_isolation_resume_transition')
                token = _isolated_resume_check.set(authorize)
                try:
                    result = manager.resume('UIF')
                finally:
                    _isolated_resume_check.reset(token)
                if inspect.isawaitable(result):
                    if asyncio.iscoroutine(result):
                        result.close()
                    require(False,'foo_isolation_resume_manager_contract')
            require(read(fd,leaf) == expected,'foo_isolation_resume_original')
            if request['action'] == 'resume-local':
                # Acknowledges only the synchronous pause transition. The
                # distinct observe exchange must establish the terminal.
                remaining = tuple(k for k in projects if k != 'UIF')
                require(owner() == current and user_state().user_stop is False
                        and installer() == caller and asyncio.current_task() is task
                        and tuple(sorted(k for k in manager.orchestrators
                                         if manager.pool.is_paused(k))) == remaining
                        and result_leaf not in os.listdir(fd),'foo_isolation_resume_changed')
                if not event_driven:
                    _remaining(work_deadline,monotonic_clock)
                return dict(schema='uif.foo-native-awaiting-observation/1',
                            entry_sha256=digest(entry),invocation=current.invocation,
                            operation_sha256=intent.operation_sha256)
            # Observe never calls resume. In particular a later user stop is a
            # hold even when the first acknowledgement or terminal receipt was lost.
            resumed = tuple(project for project in projects if project!='UIF')
            current = owner()
            require(current.invocation == entry['retained']['invocation'], 'foo_isolation_resume_changed')
            receipt = dict(operation_sha256=intent.operation_sha256,entry_sha256=request['entry_sha256'],
                invocation=current.invocation,project='UIF',selection_sha256=profile['selection_sha256'],
                accounting_epoch=entry['retained']['accounting_epoch'],user_stop=False)
            terminal = dict(schema='uif.foo-native-resumed/1',action_sha256=digest(expected),receipt=receipt)
            def observe_transition():
                caller_present()
                selected,post = retained_activity(entry,resumed,None if event_driven else work_deadline)
                require(selected == current and read(fd,leaf) == expected,'foo_isolation_resume_changed')
                boundary(current,post,resumed,caller,task,None if event_driven else work_deadline,request,
                         (digest(request),digest(asdict(post)),selected,caller,task))
            if result_leaf not in os.listdir(fd):
                if not event_driven:
                    _remaining(work_deadline,monotonic_clock)
                _publish_private_original(fd,result_leaf,wire(terminal),prefix='.native-resumed-',before_publish=observe_transition)
            else:
                observe_transition()
            require(read(fd,result_leaf) == terminal and installer() == caller,'foo_isolation_resume_changed')
            return receipt

    def read_pauses(request, selected):
        # An admitted send can be waiting synchronously on the Native event
        # loop. Sample Core's actual pause set in the read-only ingress thread.
        # No coroutine, callback to the installer or new action is allowed here.
        started = _time.monotonic()
        entry = _entry(request['entry'],request['entry_sha256'],profile,intent)
        action = dict(schema='uif.foo-native-resume-action/1',enrollment_sha256=enrollment_sha256,
            operation_sha256=intent.operation_sha256,entry_sha256=request['entry_sha256'],entry=entry,
            user_stop_generation=profile['user_stop_generation'])
        receipt = dict(operation_sha256=intent.operation_sha256,entry_sha256=request['entry_sha256'],
            invocation=selected.invocation,project='UIF',selection_sha256=profile['selection_sha256'],
            accounting_epoch=entry['retained']['accounting_epoch'],user_stop=False)
        terminal = dict(schema='uif.foo-native-resumed/1',action_sha256=digest(action),receipt=receipt)
        pool = manager.pool

        def sample():
            require(loop.is_running() and not loop.is_closed() and manager.pool is pool
                    and manager.resume == resume_method and tuple(sorted(manager.orchestrators)) == projects
                    and type(pool.paused) is set and selected.invocation == entry['retained']['invocation'],
                    'foo_isolation_pause_owner')
            return tuple(sorted(pool.paused.copy()))

        # Keep both samples and the journal checks in their original order.
        # The directory identity is verified on exit, after the second sample.
        reason = 'resume_pause_roster_discrepancy'
        try:
            paused = sample()
            reason = 'resume_pause_journal_unreadable'
            with _handoff_directory(directory) as fd:
                original = read(fd,leaf)
                reason = 'resume_pause_original_mismatch'
                require(original == action, 'foo_isolation_pause_changed')
                reason = 'resume_pause_journal_unreadable'
                completed = read(fd,result_leaf)
                reason = 'resume_pause_terminal_mismatch'
                require(completed == terminal, 'foo_isolation_pause_changed')
                reason = 'resume_pause_roster_discrepancy'
                later = sample()
                reason = 'resume_pause_changed_mid_read'
                require(paused == later, 'foo_isolation_pause_changed')
                reason = ('resume_pause_expected_successor_all_paused' if paused == projects
                          else 'resume_pause_roster_discrepancy')
                require(paused == tuple(p for p in projects if p != 'UIF'),
                        'foo_isolation_pause_changed')
                reason = 'resume_pause_journal_unreadable'
        except (Hold, OSError, ValueError, TypeError, KeyError) as error:
            record_diagnostic('native', 'resume', 'hold', reason, started,
                              operation=intent.operation_sha256, error=error)
            raise
        return dict(invocation=selected.invocation,paused_projects=list(paused))

    def receive(peer,raw,record):
        if type(record) is not dict or record.get('schema') != SCHEMA:
            return False
        with peer:
            require(type(raw) is bytes and 0 < len(raw) <= LIMIT
                    and peer.family == socket.AF_UNIX and peer.type == socket.SOCK_STREAM
                    and set(record) in ({'schema','action','operation_sha256','manifest_sha256','entry_sha256',
                        'entry','challenge','deadline_ns'},
                        {'schema','action','operation_sha256','manifest_sha256','entry_sha256',
                        'entry','challenge','event_protocol'})
                    and record['action'] in ('resume','resume-local','observe','activity','activity-event','pauses') and raw == wire(record)
                    and record['operation_sha256'] == intent.operation_sha256
                    and record['manifest_sha256'] == profile['manifest_sha256']
                    and (('deadline_ns' in record and type(record['deadline_ns']) is int
                          and 0 < record['deadline_ns'] < 2**63)
                         or (record.get('event_protocol') is True and record['action'] in
                             ('resume-local','observe','activity-event','pauses'))),
                    'foo_isolation_resume_request')
            pinned_sha(record['challenge'])
            selected = owner(); caller = _peer(peer,0,installer)
            require(loop.is_running() and not loop.is_closed(),'foo_isolation_resume_loop')
            try:
                current_loop = asyncio.get_running_loop()
            except RuntimeError:
                current_loop = None
            require(current_loop is not loop,'foo_isolation_resume_loop')
            event_driven = record.get('event_protocol') is True
            if event_driven:
                work_deadline = effect_deadline = None
                require(_peer_connected(peer), 'foo_isolation_resume_disconnected')
            else:
                started = monotonic_clock()
                caller_deadline = record['deadline_ns']/1_000_000_000
                work_deadline = min(started + _WORK_BUDGET, caller_deadline - _REPLY_BUDGET)
                effect_deadline = work_deadline - _POST_EFFECT_RESERVE
                _remaining(work_deadline,monotonic_clock)
            if record['action'] == 'pauses':
                value = read_pauses(record, selected)
            else:
                pending = asyncio.run_coroutine_threadsafe(
                    handle(record,caller,work_deadline,effect_deadline,event_driven,peer),loop)
                # Do not resubmit or cancel an unknown mutation on timeout.
                try:
                    if event_driven:
                        while not pending.done():
                            require(_peer_connected(peer), 'foo_isolation_resume_disconnected')
                            try:
                                pending.result(timeout=_REPLY_BUDGET)
                            except TimeoutError:
                                continue
                        value = pending.result()
                    else:
                        value = pending.result(timeout=_remaining(work_deadline,monotonic_clock))
                except (Hold, OSError, ValueError, TypeError, KeyError) as error:
                    # The peer receives no evidence on failure. Log only a bounded
                    # refusal code, never the request, receipt, or an OS message.
                    reason = str(error) if isinstance(error, Hold) else ''
                    if not re.fullmatch(r'[a-z][a-z0-9_]{0,79}', reason):
                        reason = type(error).__name__
                    logging.getLogger(__name__).warning('Native resume %s held (%s)',
                                                        record['action'], reason)
                    raise
            require(owner() == selected and _peer(peer,0,installer) == caller
                    and (not event_driven or _peer_connected(peer)), 'foo_isolation_resume_changed')
            if event_driven:
                # Connect and transmit the one authenticated request without
                # imposing a synthetic two-second verdict.  A refusal, EOF or
                # peer identity change remains terminal; a quiet reply is
                # reconciled below and can never authorize another request.
                peer.settimeout(None)
            else:
                reply_deadline = work_deadline + _REPLY_BUDGET
                peer.settimeout(_remaining(reply_deadline,monotonic_clock))
            peer.sendall(wire(dict(schema=SCHEMA,request_sha256=digest(record),value=value)))
        return True
    return receive


def bind_isolation_resume_client(*, enrollment_path,enrollment_sha256,intent,manifest_sha256,
        operation_directory,endpoint,observe_native=None,observe_installer=None,
        monotonic_clock=monotonic,separate_observation=False):
    """Expose the resume, observation and read-only activity Control ports."""
    profile = _enrollment(enrollment_path,enrollment_sha256,intent,manifest_sha256)
    require(type(endpoint) is OwnerEndpoint and endpoint.uid == profile['native_uid']
            and isinstance(operation_directory,Path) and operation_directory.is_absolute()
            and sha256(operation_directory.name.encode()).hexdigest() == intent.operation_sha256,
            'foo_isolation_resume_endpoint')
    native = observe_native or bind_control_systemd_identity(profile['native_unit'])
    installer = observe_installer or bind_control_systemd_identity(profile['installer_unit'])
    require(type(separate_observation) is bool and callable(monotonic_clock),'foo_isolation_resume_binding')
    def exchange(action,entry_pin=None):
        diagnostic_started = _time.monotonic()
        event_driven = separate_observation
        deadline = None if event_driven else monotonic_clock() + _WORK_BUDGET + _REPLY_BUDGET
        caller = installer()
        require(_enrollment(enrollment_path,enrollment_sha256,intent,manifest_sha256) == profile
                and os.getresuid() == (0,0,0) and type(caller) is ControlProcessIdentity
                and caller.pid == os.getpid(),'foo_isolation_resume_caller')
        with _handoff_directory(operation_directory) as fd:
            raw = _retained_handoff_bytes(fd,'held-resume.json',LIMIT)
            entry = decode(raw,limit=LIMIT)
            require(raw == wire(entry),'foo_isolation_resume_entry')
            if entry_pin is None:
                entry_pin = digest(entry)
            _entry(entry,entry_pin,profile,intent)
        request = dict(schema=SCHEMA,action=action,operation_sha256=intent.operation_sha256,
            manifest_sha256=profile['manifest_sha256'],entry_sha256=entry_pin,entry=entry,
            challenge=secrets.token_hex(32))
        if event_driven:
            require(action in ('resume-local','observe','activity-event','pauses'),
                    'foo_isolation_resume_event')
            request['event_protocol'] = True
        else:
            request['deadline_ns'] = int(deadline*1_000_000_000)
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as peer:
            # The event protocol has an authenticated original and its own
            # liveness reconciliation.  Do not turn a slow Unix connect or
            # send into an uncertain, time-driven failure before that read.
            peer.settimeout(None if event_driven else _remaining(deadline,monotonic_clock))
            peer.connect(str(endpoint.path))
            selected = _peer(peer,endpoint.uid,native)
            peer.sendall(wire(request));peer.shutdown(socket.SHUT_WR)
            if event_driven:
                peer.settimeout(_REPLY_BUDGET)
            try:
                raw = (_read_event_reply(peer,limit=LIMIT) if event_driven
                       else _read_deadline(peer,_remaining(deadline,monotonic_clock),limit=LIMIT))
            except (Hold, EOFError, OSError, ValueError) as error:
                if action == 'pauses':
                    code = str(error) if isinstance(error, Hold) else None
                    if isinstance(error, (socket.timeout, TimeoutError)) or code in {
                            'ordinary_owner_transport_timeout', 'foo_isolation_resume_budget'}:
                        outcome, reason = 'timeout', 'resume_pause_timeout'
                    elif code in {'ordinary_owner_transport_size', 'foo_isolation_resume_size'}:
                        outcome, reason = 'invalid_response', 'resume_pause_overflow'
                    elif isinstance(error, EOFError):
                        outcome, reason = 'eof', 'resume_pause_eof'
                    elif isinstance(error, OSError):
                        outcome, reason = 'unavailable', 'resume_pause_transport'
                    else:
                        outcome, reason = 'invalid_response', 'resume_pause_invalid_response'
                    record_diagnostic('installer', 'resume', outcome, reason, diagnostic_started,
                                      operation=intent.operation_sha256, error=error)
                raise
            require(_peer(peer,endpoint.uid,native) == selected and installer() == caller,
                    'foo_isolation_resume_changed')
        try:
            reply = decode(raw,limit=LIMIT)
            require(type(reply) is dict and set(reply) == {'schema','request_sha256','value'}
                    and raw == wire(reply) and reply['schema'] == SCHEMA
                    and reply['request_sha256'] == digest(request),'foo_isolation_resume_reply')
        except Hold as error:
            if action == 'pauses':
                record_diagnostic('installer', 'resume', 'eof' if raw == b'' else 'invalid_response',
                                  'resume_pause_eof' if raw == b'' else 'resume_pause_invalid_response',
                                  diagnostic_started, operation=intent.operation_sha256, error=error)
            raise
        value = reply['value']
        if action == 'resume-local':
            require(separate_observation and selected.invocation == entry['retained']['invocation']
                    and _enrollment(enrollment_path,enrollment_sha256,intent,manifest_sha256) == profile
                    and value == dict(schema='uif.foo-native-awaiting-observation/1',
                        entry_sha256=entry_pin,invocation=selected.invocation,
                        operation_sha256=intent.operation_sha256),'foo_isolation_resume_changed')
            return value
        if action == 'pauses':
            paused = tuple(p for p in profile['projects'] if p != 'UIF')
            require(selected.invocation == entry['retained']['invocation']
                    and value == dict(invocation=selected.invocation,paused_projects=list(paused))
                    and _enrollment(enrollment_path,enrollment_sha256,intent,manifest_sha256) == profile,
                    'foo_isolation_pause_changed')
            return paused
        if action in ('activity','activity-event'):
            if action == 'activity-event':
                require(type(value) is dict and 'activity' in value and
                        value == dict(schema='uif.foo-accounted-event/1',
                          request_sha256=digest(request),owner=asdict(selected),caller=asdict(caller),
                          activity=value['activity'],generation=profile['user_stop_generation'])
                        and type(value['generation']) is int and native() == selected
                        and installer() == caller, 'foo_isolation_resume_event')
                with _handoff_directory(operation_directory) as fd:
                    require(_retained_handoff_bytes(fd,'held-resume.json',LIMIT) == wire(entry),
                            'foo_isolation_resume_entry_changed')
                value = value['activity']
            row = _activity(value)
            projects = tuple(profile['projects'])
            require(row.installation_sha256 == intent.installation_sha256
                    and row.release_sha256 == intent.successor_release_sha256
                    and row.invocation == selected.invocation == entry['retained']['invocation']
                    and row.paused_projects in (projects,tuple(p for p in projects if p != 'UIF'))
                    and row.active_workers == row.active_writes == 0
                    and row.epoch_model_calls == row.epoch_live_effects == 0
                    and (action == 'activity-event' or 0 <= time()-row.observed_at <= 5)
                    and custody_sha256(replace(row,paused_projects=projects)) == intent.custody_sha256
                    and dict(invocation=row.invocation,accounting_epoch=row.accounting_epoch,
                        accounting_baseline=row.accounting_baseline,
                        retained_projection_sha256=row.retained_projection_sha256,
                        settlements_sha256=row.settlements_sha256,
                        reservations_sha256=digest([asdict(r) for r in row.reservations])) == entry['retained']
                    and _enrollment(enrollment_path,enrollment_sha256,intent,manifest_sha256) == profile,
                    'foo_isolation_resume_activity')
            return row
        require(value == dict(operation_sha256=intent.operation_sha256,entry_sha256=entry_pin,
                invocation=entry['retained']['invocation'],project='UIF',
                selection_sha256=profile['selection_sha256'],
                accounting_epoch=entry['retained']['accounting_epoch'],user_stop=False)
                and _enrollment(enrollment_path,enrollment_sha256,intent,manifest_sha256) == profile,
                'foo_isolation_resume_reply')
        return value
    def resume(actual_intent,actual_manifest,entry_pin):
        require(actual_intent == intent and actual_manifest == profile['manifest_sha256'],
                'foo_isolation_resume_scope')
        if separate_observation:
            exchange('resume-local',entry_pin)
            return exchange('observe',entry_pin)
        return exchange('resume',entry_pin)
    def observe(operation,entry_pin):
        require(operation == intent.operation_sha256,'foo_isolation_resume_scope')
        return exchange('observe',entry_pin)
    def read_activity():
        return exchange('activity-event' if separate_observation else 'activity')
    return NativeResumeClient(resume,observe,read_activity,lambda:exchange('pauses'))
