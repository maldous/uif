"""Candidate-bound launcher contract for enrolled owner-side processes."""
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
import os
from pathlib import Path
from threading import Event

from ..effect_authority import pinned_sha
from ..handoff_store import digest, require
from .ordinary_completion_recovery_transport import COMPLETION_READ_LIMIT
from .ordinary_owner_transport import OwnerEndpoint
from .ordinary_role_listener import open_enrolled_listener
from .remote_authority import protected_record

_SCHEMA = 'uif.ordinary-role-assembly/1'
_SPLIT_SCHEMA = 'uif.ordinary-role-assembly/2'
_ACL_SCHEMA = 'uif.ordinary-role-assembly/3'
_GUARD_SCHEMA = 'uif.ordinary-role-assembly/4'
_NATIVE_POOL_SCHEMA = 'uif.ordinary-role-assembly/5'
_SETTLEMENT_WAKE_SCHEMA = 'uif.ordinary-role-assembly/6'
_ASSESS_WAKE_SCHEMA = 'uif.ordinary-role-assembly/7'
AUTHOR_SETTLEMENT_SCHEMA = 'uif.ordinary-role-assembly/8'
HISTORICAL_NATIVE_SCHEMA = 'uif.ordinary-native-review-recovery/1'
_PORTS = {
    'native': {'workspace', 'workspace-read', 'review-read', 'control-read'},
    'control': {'admission', 'completion'},
    'reviewer': {'review', 'terminal-receipt'},
}
_SPLIT_PORTS = {**_PORTS, 'reviewer': _PORTS['reviewer'] | {'verdict-read'},
                'writer': {'assignment'}}
_GUARD_PORTS = {**_SPLIT_PORTS,
                'native': _SPLIT_PORTS['native'] | {'guard-source'}}
_NATIVE_POOL_PORTS = {**_GUARD_PORTS, 'native': _GUARD_PORTS['native'] | {'review-pool'}}
_SETTLEMENT_WAKE_PORTS = {
    **_NATIVE_POOL_PORTS,
    'native': _NATIVE_POOL_PORTS['native'] | {'completion-ready'},
    'control': _NATIVE_POOL_PORTS['control'] | {'review-ready'},
}
_HISTORICAL_NATIVE_PORTS = {'native': {'review-read', 'control-read', 'guard-source', 'review-pool'}}
_PROFILES = {_SCHEMA: _PORTS, _SPLIT_SCHEMA: _SPLIT_PORTS, _ACL_SCHEMA: _SPLIT_PORTS,
             _GUARD_SCHEMA: _GUARD_PORTS, _NATIVE_POOL_SCHEMA: _NATIVE_POOL_PORTS,
             _SETTLEMENT_WAKE_SCHEMA: _SETTLEMENT_WAKE_PORTS,
             _ASSESS_WAKE_SCHEMA: {'control': _SETTLEMENT_WAKE_PORTS['control'] | {'assess-wake'}},
             AUTHOR_SETTLEMENT_SCHEMA: {
                 'control': _SETTLEMENT_WAKE_PORTS['control'] | {'assess-wake', 'author-settlement'}},
             HISTORICAL_NATIVE_SCHEMA: _HISTORICAL_NATIVE_PORTS}
_ACL_SCHEMAS = (_ACL_SCHEMA, _GUARD_SCHEMA, _NATIVE_POOL_SCHEMA, _SETTLEMENT_WAKE_SCHEMA,
                _ASSESS_WAKE_SCHEMA, AUTHOR_SETTLEMENT_SCHEMA, HISTORICAL_NATIVE_SCHEMA)
_ESTABLISHED_ROLE_UIDS = {'native': 1000, 'control': 983, 'reviewer': 883,
                           'writer': 0, 'controller': 879}
_PORT_PEER_ROLES = {
    'native': {'workspace': 'control', 'workspace-read': 'control', 'review-read': 'reviewer',
               'control-read': 'control', 'guard-source': 'controller', 'review-pool': 'controller',
               'completion-ready': 'control'},
    'control': {'admission': 'native', 'completion': 'native', 'review-ready': 'reviewer',
                'assess-wake': 'native', 'author-settlement': 'native'},
    'reviewer': {'review': 'native', 'terminal-receipt': 'reviewer', 'verdict-read': 'control'},
    'writer': {'assignment': 'control'},
}


def _role_port_names(schema, role, uid):
    require(type(schema) is str and schema in _PROFILES and type(role) is str
            and role in _PROFILES[schema] and type(uid) is int
            and (schema == _SCHEMA or ((uid == 0) == (role == 'writer'))),
            'ordinary_role_assembly_identity')
    return _PROFILES[schema][role]


@dataclass(frozen=True)
class EnrolledAssembly:
    role: str
    uid: int
    gid: int
    release_sha256: str
    installation_sha256: str
    endpoints: tuple
    schema: str = _SCHEMA
    peer_uids: tuple = ()


def load_enrolled_assembly(path, *, expected_sha256):
    """Read a separately approved assembly under the exact enrolled role."""
    record = protected_record(path)
    require(type(record) is dict and record.keys() == {
        'schema', 'role', 'uid', 'gid', 'release_sha256', 'installation_sha256', 'endpoints'
    } and type(record['schema']) is str and record['schema'] in _PROFILES
        and digest(record) == pinned_sha(expected_sha256),
        'ordinary_role_assembly_pin')
    role, uid, gid = record['role'], record['uid'], record['gid']
    names = _role_port_names(record['schema'], role, uid)
    require(type(gid) is int and os.getuid() == os.geteuid() == uid and os.getegid() == gid,
            'ordinary_role_assembly_identity')
    endpoints = record['endpoints']
    require(type(endpoints) is dict and endpoints.keys() == names, 'ordinary_role_assembly_endpoints')
    peers = {}
    if record['schema'] in _ACL_SCHEMAS:
        for name, item in endpoints.items():
            require(type(item) is dict and item.keys() == {'path','peer_uid'}
                    and type(item['peer_uid']) is int and 0 < item['peer_uid'] < 2**32-1
                    and (item['peer_uid'] != uid or (role,name)==('reviewer','terminal-receipt')),
                    'ordinary_role_assembly_peer')
            established = _PORT_PEER_ROLES.get(role, {}).get(name)
            require((established is None and item['peer_uid'] != uid)
                    or (established is not None
                        and item['peer_uid'] == _ESTABLISHED_ROLE_UIDS[established]),
                    'ordinary_role_assembly_peer')
            peers[name] = item['peer_uid']
        endpoints = {name:item['path'] for name,item in endpoints.items()}
    require(all(type(p) is str and p and str(Path(p)) == p for p in endpoints.values())
            and len(set(endpoints.values())) == len(endpoints), 'ordinary_role_assembly_endpoints')
    return EnrolledAssembly(role, uid, gid, pinned_sha(record['release_sha256']),
        pinned_sha(record['installation_sha256']),
        tuple((name, OwnerEndpoint(Path(value), uid)) for name, value in sorted(endpoints.items())),
        record['schema'], tuple(sorted(peers.items())))


@contextmanager
def activate_enrolled_assembly(assembly, *, make_ports):
    """Open the exact role listeners in the current enrolled process.

    make_ports is the installed role adapter, not a file or callable chosen by
    the manifest or a caller packet. It returns candidate-bound handlers and
    the authenticated owner tick (None for Native or the file-only writer). The enrolled host runner
    drives each listener independently and the tick through its own lifecycle.
    """
    require(type(assembly) is EnrolledAssembly and callable(make_ports)
            and assembly.uid == os.getuid() == os.geteuid()
            and assembly.gid == os.getegid(), 'ordinary_role_assembly_identity')
    names = _role_port_names(assembly.schema, assembly.role, assembly.uid)
    ports, tick = make_ports(assembly)
    require(type(ports) is dict and ports.keys() == names
            and {key for key, _ in assembly.endpoints} == ports.keys()
            and all(callable(port) for port in ports.values())
            and (tick is None if assembly.role in ('native','writer') else callable(tick)),
            'ordinary_role_assembly_ports')
    wake_event = None
    if assembly.schema in (_SETTLEMENT_WAKE_SCHEMA, _ASSESS_WAKE_SCHEMA, AUTHOR_SETTLEMENT_SCHEMA) and assembly.role == 'control':
        wake_event = getattr(tick, 'wake_event', None)
        require(type(wake_event) is Event, 'ordinary_role_assembly_wake_event')
    peers = dict(assembly.peer_uids)
    require(peers.keys() == names if assembly.schema in _ACL_SCHEMAS else not peers,
            'ordinary_role_assembly_peer')
    with ExitStack() as stack:
        listeners = {}
        for name, endpoint in assembly.endpoints:
            acl = {'approved_peer_uid':peers[name]} if name in peers else {}
            listeners[name] = (stack.enter_context(open_enrolled_listener(
                endpoint=endpoint, group_id=assembly.gid, **acl)), ports[name])

        def recover(cursor=None, *, wake_only=False):
            require(type(wake_only) is bool, 'ordinary_role_assembly_wake_event')
            if wake_only:
                require(wake_event is not None, 'ordinary_role_assembly_wake_event')
                return tick(limit=COMPLETION_READ_LIMIT, cursor=cursor, wake_only=True)
            return tick(limit=COMPLETION_READ_LIMIT, cursor=cursor)

        if wake_event is not None:
            recover.wake_event = wake_event

        yield listeners, recover if tick is not None else None
