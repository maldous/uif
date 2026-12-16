"""Deadlock-free Native/Probe resume sampling inside real Accounting brackets.

A dedicated enrolled Probe socket challenges Native *inside* the Accounting
bracket. Native samples directly on its owning loop, so no Probe-to-Native
socket dispatch or loop reentry occurs. No service control is available here.
"""
import asyncio
from contextlib import contextmanager
from threading import Event,Lock,Thread
from dataclasses import asdict,fields,replace
import os
from pathlib import Path
import secrets
import socket
import struct
from time import monotonic,time

from .effect_authority import pinned_sha
from .handoff_store import Hold,decode,digest,require,wire
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from .stokowski_foo_process_listener import owner_listener
from .stokowski_foo_normal_git_custody_ingress import _socket_custody
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity,bind_control_systemd_identity
from .stokowski_foo_held_activity import NativeHeldActivity,bind_native_resume_sample
from .stokowski_foo_held_cutover import HeldReadback,HeldReservation,custody_sha256
from .stokowski_foo_held_loop import HeldNativeLoop
from .stokowski_foo_independent_health import BoundedReadTrace
from .stokowski_foo_independent_observers import bind_foo_accounted_read_trace
from .stokowski_foo_install_notice import _peer
from .stokowski_foo_isolated_hold import InertUnavailableHold,read_inert_unavailable_hold
from .stokowski_foo_production_readbacks import FooSelectedDestination

SCHEMA = 'uif.foo-native-resume-observation/1'
LIMIT = 262144
_PROBE_BUDGET = 10


def _remaining(deadline,clock):
    # The paired request is already authenticated by its nonce, pinned peer
    # identities and Accounting bracket.  Its server side has no aggregate
    # age budget: a socket timeout is a transport observation, never a verdict
    # on the sampled state or permission to issue another request.
    if deadline is None:
        return _PROBE_BUDGET
    remaining=deadline-clock()
    require(type(remaining) in (int,float) and remaining>0,'foo_resume_observation_budget')
    return remaining


def _send(peer,row,deadline=None,clock=monotonic):
    raw=wire(row);require(0<len(raw)<=LIMIT,'foo_resume_observation_frame')
    if deadline is not None:
        peer.settimeout(_remaining(deadline,clock))
    peer.sendall(struct.pack('!I',len(raw))+raw)


def _exact(peer,size,deadline=None,clock=monotonic):
    data=bytearray()
    while len(data)<size:
        if deadline is not None:
            peer.settimeout(_remaining(deadline,clock))
        part=peer.recv(size-len(data))
        require(bool(part),'foo_resume_observation_eof');data.extend(part)
    return bytes(data)


def _receive(peer,deadline=None,clock=monotonic):
    size=struct.unpack('!I',_exact(peer,4,deadline,clock))[0]
    require(0<size<=LIMIT,'foo_resume_observation_frame')
    raw=_exact(peer,size,deadline,clock);row=decode(raw,limit=LIMIT)
    require(type(row) is dict and raw==wire(row),'foo_resume_observation_frame')
    return row


def _profile(path,pin):
    row=protected_record(path)
    require(type(row) is dict and digest(row)==pinned_sha(pin) and set(row)=={
        'schema','installation_sha256','operation_sha256','release_sha256','selection_sha256','custody_sha256',
        'continuation_sha256','deployment_sha256','destination','accounting_path','accounting_sha256',
        'native_uid','probe_uid','probe_unit','socket','projects'}
        and row['schema']=='uif.foo-resume-observation-enrollment/1'
        and type(row['native_uid']) is int and row['native_uid']>0
        and type(row['probe_uid']) is int and row['probe_uid']==0
        and type(row['projects']) is list and len(row['projects'])==6
        and row['projects']==sorted(set(row['projects'])) and 'UIF' in row['projects'],
        'foo_resume_observation_enrollment')
    for key in ('installation_sha256','operation_sha256','release_sha256','selection_sha256',
                'custody_sha256','continuation_sha256','deployment_sha256','accounting_sha256'):
        pinned_sha(row[key])
    dest=row['destination']
    require(type(dest) is dict and set(dest)=={field.name for field in fields(FooSelectedDestination)}
            and dest['repository']=='maldous/uif' and dest['unit']!=row['probe_unit'],
            'foo_resume_observation_destination')
    def path_value(value):
        require(type(value) is str and value.startswith('/') and value!='/'
                and str(Path(value))==value and '..' not in Path(value).parts,'foo_resume_observation_path')
        return Path(value)
    destination=FooSelectedDestination(**{key:value if key in ('repository','unit') else path_value(value)
                                         for key,value in dest.items()})
    path_value(row['socket']);path_value(row['accounting_path'])
    return row,destination


def _selected(profile,destination):
    selection=protected_record(destination.selection_path)
    require(type(selection) is dict and digest(selection)==profile['selection_sha256']
            and selection.get('unit')==destination.unit
            and selection.get('release_sha256')==profile['release_sha256'],
            'foo_resume_observation_selection')


def _role(identity,uid):
    current=identity()
    require(type(current) is ControlProcessIdentity and current.pid==os.getpid()
            and os.getresuid()==(uid,)*3,'foo_resume_observation_role')
    return current


def _sample_payload(raw,profile,expected_native,clock):
    require(type(raw) is dict and set(raw)=={'sample','reservations'} and type(raw['sample']) is dict
            and set(raw['sample'])=={field.name for field in fields(NativeHeldActivity)}
            and type(raw['sample']['native']) is dict and set(raw['sample']['native'])=={'pid','invocation'}
            and type(raw['sample']['paused_projects']) is list and type(raw['reservations']) is list,
            'foo_resume_observation_sample')
    data=dict(raw['sample'],native=ControlProcessIdentity(**raw['sample']['native']),
              paused_projects=tuple(raw['sample']['paused_projects']))
    sample=NativeHeldActivity(**data)
    reservations=tuple(HeldReservation(**row) for row in raw['reservations'])
    projects=tuple(profile['projects'])
    require(sample.native==expected_native and sample.installation_sha256==profile['installation_sha256']
            and sample.operation_sha256==profile['operation_sha256'] and sample.release_sha256==profile['release_sha256']
            and sample.paused_projects in (projects,tuple(p for p in projects if p!='UIF'))
            and sample.active_workers==sample.active_writes==0
            and sample.capture_sha256 is None
            and sample.retained_projection_sha256 is not None and sample.settlements_sha256 is not None
            and reservations and tuple(row.fence_sha256 for row in reservations)==tuple(sorted({r.fence_sha256 for r in reservations}))
            and digest(dict(projects=projects,reservations=[asdict(r) for r in reservations]))==profile['custody_sha256'],
            'foo_resume_observation_sample')
    return sample,reservations


def bind_probe_resume_observer(*,enrollment_path,enrollment_sha256,verify_scope,clock=time,
        monotonic_clock=monotonic):
    """Return serve(connection) for a dedicated, independently enrolled Probe listener."""
    profile,destination=_profile(enrollment_path,enrollment_sha256)
    require(callable(verify_scope) and callable(monotonic_clock),'foo_resume_observation_binding')
    native=bind_control_systemd_identity(destination.unit)
    probe=bind_control_systemd_identity(profile['probe_unit'])
    trace=bind_foo_accounted_read_trace(enrollment_path=Path(profile['accounting_path']),
        enrollment_sha256=profile['accounting_sha256'],destination=destination,include_coverage=True)
    def serve(peer):
        with peer:
            deadline=None
            peer.settimeout(_remaining(deadline,monotonic_clock))
            require(peer.family==socket.AF_UNIX and peer.type==socket.SOCK_STREAM,'foo_resume_observation_socket')
            owner=_role(probe,profile['probe_uid'])
            _selected(profile,destination)
            selected=_peer(peer,profile['native_uid'],native)
            require(selected.pid!=owner.pid and verify_scope() is True,'foo_resume_observation_scope')
            request=_receive(peer,deadline,monotonic_clock)
            require(set(request)=={'schema','phase','enrollment_sha256','operation_sha256','nonce'}
                    and request==dict(request,schema=SCHEMA,phase='begin',enrollment_sha256=enrollment_sha256,
                        operation_sha256=profile['operation_sha256']),'foo_resume_observation_request')
            pinned_sha(request['nonce']); captured={}
            def measured():
                challenge=secrets.token_hex(32)
                _send(peer,dict(schema=SCHEMA,phase='sample',request_sha256=digest(request),challenge=challenge),
                      deadline,monotonic_clock)
                reply=_receive(peer,deadline,monotonic_clock)
                require(set(reply)=={'schema','phase','request_sha256','challenge','payload'}
                        and reply==dict(reply,schema=SCHEMA,phase='sample',request_sha256=digest(request),
                            challenge=challenge),'foo_resume_observation_challenge')
                require(_peer(peer,profile['native_uid'],native)==selected,'foo_resume_observation_changed')
                captured['payload']=reply['payload']
                captured['sample'],captured['reservations']=_sample_payload(reply['payload'],profile,selected,clock)
                return selected,digest(reply['payload'])
            evidence=trace(measured,profile['continuation_sha256'],profile['deployment_sha256'])
            require(type(evidence) is tuple and len(evidence)==5 and 'sample' in captured,
                    'foo_resume_observation_accounting')
            bounded,epoch,baseline,calls,effects=evidence
            pinned_sha(epoch);pinned_sha(baseline)
            require(type(bounded) is BoundedReadTrace and bounded.selected==selected
                    and bounded.observation_sha256==digest(captured['payload'])
                    and bounded.continuation_sha256==profile['continuation_sha256']
                    and bounded.deployment_sha256==profile['deployment_sha256']
                    and type(bounded.model_calls) is int and bounded.model_calls==0 and bounded.live_effects is False
                    and type(calls) is type(effects) is int and calls==effects==0,
                    'foo_resume_observation_accounting')
            pinned_sha(bounded.witness_sha256)
            sample=captured['sample']
            activity=HeldReadback(sample.installation_sha256,sample.release_sha256,sample.native.invocation,
                sample.observed_at,sample.paused_projects,sample.active_workers,sample.active_writes,captured['reservations'],
                epoch,baseline,calls,effects,sample.retained_projection_sha256,sample.settlements_sha256)
            require(_profile(enrollment_path,enrollment_sha256)[0]==profile and verify_scope() is True
                    and _role(probe,profile['probe_uid'])==owner
                    and _peer(peer,profile['native_uid'],native)==selected,'foo_resume_observation_changed')
            _selected(profile,destination)
            _send(peer,dict(schema=SCHEMA,phase='result',request_sha256=digest(request),
                sample_sha256=digest(captured['payload']),activity=asdict(activity)),deadline,monotonic_clock)
    return serve


def bind_native_resume_observer(*,manager,loop,enrollment_path,enrollment_sha256,
        read_reservations,read_custody,verify_scope,clock=time,monotonic_clock=monotonic):
    """Build the deadline-bound reader for NativeResumeHandoff's factory."""
    profile,destination=_profile(enrollment_path,enrollment_sha256)
    require(asyncio.get_running_loop() is loop and all(callable(port) for port in (
        read_reservations,read_custody,verify_scope,monotonic_clock)),'foo_resume_observation_binding')
    native=bind_control_systemd_identity(destination.unit)
    probe=bind_control_systemd_identity(profile['probe_unit'])
    sample=bind_native_resume_sample(manager=manager,destination=destination,
        installation_sha256=profile['installation_sha256'],operation_sha256=profile['operation_sha256'],
        selection_sha256=profile['selection_sha256'],verify_exclusion=verify_scope,
        projects=tuple(profile['projects']),clock=clock)
    def payload():
        measured=sample()
        owner=manager.orchestrators['UIF']
        holds=getattr(owner,'_uif_isolated_unavailable_holds',{})
        require(type(holds) is dict and len(holds)==1,'foo_resume_observation_hold')
        issue,hold=next(iter(holds.items()))
        require(type(hold) is InertUnavailableHold and issue==hold.reservation.issue_id and hold.direction=='forward'
                and read_inert_unavailable_hold(owner,hold,
                    resume_projects=tuple(profile['projects'])) is hold,'foo_resume_observation_hold')
        pins={key:getattr(hold.reservation,key) for key in ('claim_sha256','fence_sha256','journal_sha256',
            'replay_fence_sha256','owner_sha256','workspace_sha256','original_sha256')}
        require(read_custody(issue)==pins,'foo_resume_observation_custody')
        HeldNativeLoop._retry_rows(owner)
        settlements,_=HeldNativeLoop._settled_rows(manager)
        measured=replace(measured,settlements_sha256=digest(list(settlements)))
        reservations=read_reservations()
        require(type(reservations) is tuple and all(type(row) is HeldReservation for row in reservations)
                and HeldReservation(hold.reservation.fence_sha256,hold.reservation.claim_sha256,
                    hold.reservation.journal_sha256,hold.reservation.replay_fence_sha256) in reservations,
                'foo_resume_observation_custody')
        result=decode(wire(dict(sample=asdict(measured),reservations=[asdict(row) for row in reservations])))
        _sample_payload(result,profile,measured.native,clock)
        require(read_reservations()==reservations and read_custody(issue)==pins and verify_scope() is True,
                'foo_resume_observation_changed')
        return result
    def read(deadline):
        require(asyncio.get_running_loop() is loop and verify_scope() is True,'foo_resume_observation_loop')
        _remaining(deadline,monotonic_clock)
        selected=_role(native,profile['native_uid'])
        _selected(profile,destination)
        request=dict(schema=SCHEMA,phase='begin',enrollment_sha256=enrollment_sha256,
            operation_sha256=profile['operation_sha256'],nonce=secrets.token_hex(32))
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as peer:
            peer.settimeout(_remaining(deadline,monotonic_clock));peer.connect(profile['socket'])
            owner=_peer(peer,profile['probe_uid'],probe)
            require(owner.pid!=selected.pid,'foo_resume_observation_role')
            _send(peer,request,deadline,monotonic_clock)
            challenge=_receive(peer,deadline,monotonic_clock)
            require(set(challenge)=={'schema','phase','request_sha256','challenge'}
                    and challenge==dict(challenge,schema=SCHEMA,phase='sample',request_sha256=digest(request)),
                    'foo_resume_observation_challenge')
            pinned_sha(challenge['challenge'])
            first=payload()
            _send(peer,dict(challenge,payload=first),deadline,monotonic_clock)
            result=_receive(peer,deadline,monotonic_clock)
            require(set(result)=={'schema','phase','request_sha256','sample_sha256','activity'}
                    and result==dict(result,schema=SCHEMA,phase='result',request_sha256=digest(request),
                        sample_sha256=digest(first)),'foo_resume_observation_response')
            data=result['activity']
            require(type(data) is dict and set(data)=={field.name for field in fields(HeldReadback)}
                    and type(data['reservations']) is list and type(data['paused_projects']) is list,
                    'foo_resume_observation_response')
            activity=HeldReadback(**dict(data,reservations=tuple(HeldReservation(**row) for row in data['reservations']),
                                        paused_projects=tuple(data['paused_projects'])))
            local,reservations=_sample_payload(first,profile,selected,clock)
            require(activity==HeldReadback(local.installation_sha256,local.release_sha256,local.native.invocation,
                local.observed_at,local.paused_projects,0,0,reservations,activity.accounting_epoch,
                activity.accounting_baseline,0,0,local.retained_projection_sha256,local.settlements_sha256)
                and activity.accounting_epoch is not None and activity.accounting_baseline is not None,
                'foo_resume_observation_response')
            after=payload()
            first_sample=dict(first['sample']);after_sample=dict(after['sample'])
            first_sample.pop('observed_at');after_sample.pop('observed_at')
            require(first_sample==after_sample and first['reservations']==after['reservations']
                    and _role(native,profile['native_uid'])==selected
                    and _peer(peer,profile['probe_uid'],probe)==owner
                    and _profile(enrollment_path,enrollment_sha256)[0]==profile and verify_scope() is True,
                    'foo_resume_observation_changed')
            _selected(profile,destination)
            _remaining(deadline,monotonic_clock)
            return activity
    return read


@contextmanager
def serve_probe_resume_observer(*,enrollment_path,enrollment_sha256,verify_scope,peer_gid):
    """Serve only the pinned read-only endpoint in its own Probe RuntimeDirectory.

    owner_listener enforces root ownership, group/custody, /run placement and
    exclusive create. No pre-existing socket is removed or adopted. The
    directory must contain only this endpoint; no other listener shares custody.
    """
    profile,_=_profile(enrollment_path,enrollment_sha256)
    require(type(peer_gid) is int and peer_gid>0 and callable(verify_scope),
            'foo_resume_observer_listener_binding')
    endpoint=OwnerEndpoint(Path(profile['socket']),0)
    observe_probe=bind_control_systemd_identity(profile['probe_unit'])
    principal=_role(observe_probe,0)
    require(verify_scope() is True,'foo_resume_observer_listener_scope')
    handler=bind_probe_resume_observer(enrollment_path=enrollment_path,
        enrollment_sha256=enrollment_sha256,verify_scope=verify_scope)
    stop=Event(); started=Event(); terminal=Event(); lock=Lock(); active=[None]; failures=[]
    with owner_listener(endpoint,peer_gid) as server:
        require(server.family==socket.AF_UNIX and server.type==socket.SOCK_STREAM
                and server.getsockname()==str(endpoint.path)
                and server.getsockopt(socket.SOL_SOCKET,socket.SO_ACCEPTCONN)
                and set(os.listdir(endpoint.path.parent))=={endpoint.path.name},
                'foo_resume_observer_listener_directory')
        inode=_socket_custody(endpoint,peer_gid)
        server.settimeout(0.1)
        def serve():
            started.set()
            try:
                while not stop.is_set():
                    try:
                        peer,_=server.accept()
                    except TimeoutError:
                        continue
                    with lock:
                        active[0]=peer
                    try:
                        with peer:
                            if not stop.is_set():
                                handler(peer)
                    except (Hold,OSError,ValueError,TypeError,KeyError):
                        # Invalid/unavailable read requests have no receipt or
                        # effect to replay. Preserve the independent endpoint.
                        continue
                    finally:
                        with lock:
                            active[0]=None
            except BaseException as error:
                failures.append(error);stop.set()
            finally:
                terminal.set()
        worker=Thread(target=serve,name='uif-resume-probe-reader',daemon=True)
        worker.start()
        def ready():
            if stop.is_set() or not started.is_set() or not worker.is_alive() or failures:
                return False
            try:
                return (_profile(enrollment_path,enrollment_sha256)[0]==profile
                    and _role(observe_probe,0)==principal and verify_scope() is True
                    and server.getsockopt(socket.SOL_SOCKET,socket.SO_ACCEPTCONN)==1
                    and server.getsockname()==str(endpoint.path)
                    and set(os.listdir(endpoint.path.parent))=={endpoint.path.name}
                    and _socket_custody(endpoint,peer_gid)==inode)
            except (Hold,OSError,ValueError,TypeError,KeyError):
                return False
        try:
            # A startup acknowledgement is the worker's event plus an
            # authenticated ready read.  Do not turn scheduler delay into a
            # two-second service failure; only a terminal worker event or an
            # invalid ready read can refuse this listener.
            while not started.is_set():
                require(not terminal.wait(0.1), 'foo_resume_observer_listener_unavailable')
            require(ready(), 'foo_resume_observer_listener_unavailable')
            yield ready
        finally:
            stop.set()
            with lock:
                peer=active[0]
                if peer is not None:
                    try:
                        peer.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
            worker.join(15)
            require(not worker.is_alive(),'foo_resume_observer_listener_drain')
            require(not failures,'foo_resume_observer_listener_failed')
