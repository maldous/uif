"""Operation-scoped, read-only census of the enrolled private Stock Author.

This is not a provider settlement or a global activity counter. The installer
supplies authenticated service selection and continuous writer exclusion through
verify_scope(); this reader neither establishes nor changes that exclusion.
"""
import asyncio
from dataclasses import dataclass
import os
from pathlib import Path
import re
import socket
import struct
from time import time

from uif.effect_authority import pinned_sha
from uif.handoff_store import Hold, decode, digest, require, wire
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_foo_admission_publication_transport import (
    ControlProcessIdentity, bind_control_systemd_identity,
)
from uif.stokowski_native_stock_author import _binary_matches, _socket_identity

_LIMIT = 256 * 1024
_URI = 'ws://localhost/rpc'
_METHODS = frozenset(('initialize', 'initialized', 'thread/loaded/list'))


@dataclass(frozen=True)
class FooBootstrapAuthorObservation:
    installation_sha256: str
    operation_sha256: str
    service_config_sha256: str
    author_unit: str
    author_identity: ControlProcessIdentity
    socket_path: str
    binary_path: str
    binary_sha256: str
    peer_uid: int
    peer_gid: int
    websocket_uri: str
    websocket_status: int
    loaded_threads: tuple[str, ...]
    samples: int
    observed_at: int

    def __post_init__(self):
        for pin in (self.installation_sha256, self.operation_sha256,
                    self.service_config_sha256, self.binary_sha256):
            pinned_sha(pin)
        require(type(self.author_identity) is ControlProcessIdentity
                and type(self.author_unit) is str
                and re.fullmatch(r'[A-Za-z0-9_.@-]+[.]service', self.author_unit)
                and not self.author_unit.startswith('-')
                and all(type(value) is str and Path(value).is_absolute()
                        for value in (self.socket_path, self.binary_path))
                and all(type(value) is int and value > 0 for value in (self.peer_uid, self.peer_gid))
                and self.websocket_uri == _URI and self.websocket_status == 101
                and type(self.loaded_threads) is tuple and self.loaded_threads == ()
                and type(self.samples) is int and self.samples == 2
                and type(self.observed_at) is int and self.observed_at > 0,
                'foo_bootstrap_author_observation')


def _connect(path):
    # Optional Stock support is imported only after the authenticated guard.
    from websockets.asyncio.client import unix_connect
    return unix_connect(path, uri=_URI, proxy=None, max_size=_LIMIT, close_timeout=1)


class _ReadRPC:
    """No arbitrary-method entry point and no response to server-side requests."""
    def __init__(self, connection):
        self.connection = connection
        self.seen = set()

    async def send(self, method, params=None, *, sequence=None):
        require(method in _METHODS and ((method == 'initialized' and params is None and sequence is None)
                or (method in ('initialize', 'thread/loaded/list') and type(params) is dict
                    and type(sequence) is int and sequence > 0 and sequence not in self.seen)),
                'foo_bootstrap_author_rpc_method')
        if method == 'thread/loaded/list':
            require(params == {}, 'foo_bootstrap_author_rpc_cursor')
        if sequence is None:
            await self.connection.send(wire(dict(method=method)).decode())
            return None
        await self.connection.send(wire(dict(id=sequence, method=method, params=params)).decode())
        for _ in range(16):
            raw = await self.connection.recv()
            require(type(raw) in (str, bytes), 'foo_bootstrap_author_rpc_frame')
            response = decode(raw.encode() if type(raw) is str else raw, limit=_LIMIT)
            require('error' not in response, 'foo_bootstrap_author_rpc_error')
            if 'id' not in response:
                require(set(response) <= {'method', 'params', 'emittedAtMs'}
                        and response.get('method') in ('configWarning','remoteControl/status/changed','account/updated')
                        and type(response.get('params')) is dict
                        and ('emittedAtMs' not in response or (type(response['emittedAtMs']) is int
                             and response['emittedAtMs'] > 0)), 'foo_bootstrap_author_rpc_notification')
                if response['method'] == 'account/updated':
                    # The server pushes readiness after initialization. This
                    # observation neither selects an account nor qualifies quota.
                    require(response['params'].get('reason') == 'workspaceRoutingReady'
                            and response['params'].get('authMode') == 'chatgpt',
                            'foo_bootstrap_author_routing')
                continue
            require(set(response) == {'id', 'result'} and type(response['id']) is int
                    and response['id'] == sequence and response['id'] not in self.seen
                    and type(response['result']) is dict, 'foo_bootstrap_author_rpc_reply')
            self.seen.add(sequence)
            return response['result']
        raise Hold('foo_bootstrap_author_rpc_missing')


def bind_foo_bootstrap_author(*, service_config_path, service_config_sha256,
        installation_sha256, operation_sha256, author_unit, author_identity,
        expected_host, reader_uid, verify_scope, timeout_seconds=10):
    """Return async read() -> FooBootstrapAuthorObservation after two empty scans.

    The existing protected configured-normal-launcher profile supplies stock.uid,
    gid, socket, binary, build_sha256. The caller authenticates author_unit and
    its measured PID/InvocationID plus this config's actual installed selection
    for the exact installation/operation in verify_scope(). That guard must retain
    exclusion throughout both scans. reader_uid explicitly selects the stock UID
    or the approved immutable root reader package; no reader GID is assumed.

    A socket pathname symlink is supported: the actual connected UNIX peer's
    kernel credentials, systemd incarnation and executable digest authenticate it.
    No account/credential API is queried. No turn, resume, interrupt or thread
    lifecycle method can be sent. Pagination, nonempty/duplicate IDs, RPC errors
    and any change fail closed; there is no fallback or effect retry.
    """
    config_pin = pinned_sha(service_config_sha256)
    installation = pinned_sha(installation_sha256)
    operation = pinned_sha(operation_sha256)
    require(type(author_identity) is ControlProcessIdentity and type(author_unit) is str
            and re.fullmatch(r'[A-Za-z0-9_.@-]+[.]service', author_unit)
            and not author_unit.startswith('-') and type(expected_host) is str and bool(expected_host)
            and type(reader_uid) is int and reader_uid >= 0 and callable(verify_scope)
            and type(timeout_seconds) in (int, float) and 0 < timeout_seconds <= 30,
            'foo_bootstrap_author_binding')
    profile_path = Path(service_config_path)
    # Creating the observer sends nothing; systemd is read only inside the guard.
    observe_process = bind_control_systemd_identity(author_unit)

    def config():
        require(verify_scope() is True, 'foo_bootstrap_author_scope')
        row = protected_record(profile_path)
        require(digest(row) == config_pin and row.get('schema') == 'uif.foo-configured-normal-launcher/1'
                and type(row.get('stock')) is dict, 'foo_bootstrap_author_config')
        stock = row['stock']
        require(all(type(stock.get(key)) is int and stock[key] > 0 for key in ('uid', 'gid'))
                and all(type(stock.get(key)) is str and Path(stock[key]).is_absolute()
                        and '..' not in Path(stock[key]).parts for key in ('socket', 'binary'))
                and reader_uid in (0, stock['uid']), 'foo_bootstrap_author_config')
        pinned_sha(stock.get('build_sha256'))
        require(os.getresuid() == (reader_uid,) * 3 and os.uname().nodename == expected_host,
                'foo_bootstrap_author_reader')
        require(observe_process() == author_identity, 'foo_bootstrap_author_process')
        return row

    def guard(expected):
        require(config() == expected, 'foo_bootstrap_author_changed')
        require(_binary_matches(author_identity.pid, expected['stock']['build_sha256']) is True,
                'foo_bootstrap_author_binary')
        return author_identity.pid

    def peer(connection, expected):
        require(_socket_identity(connection, lambda: guard(expected)) == author_identity.pid,
                'foo_bootstrap_author_peer')
        sock = connection.transport.get_extra_info('socket')
        credentials = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('iII'))
        require(struct.unpack('iII', credentials) == (author_identity.pid, expected['stock']['uid'],
                expected['stock']['gid']), 'foo_bootstrap_author_peer')
        require(connection.response.status_code == 101 and connection.subprotocol is None,
                'foo_bootstrap_author_websocket')
        guard(expected)

    async def scan(expected):
        guard(expected)
        async with _connect(expected['stock']['socket']) as connection:
            peer(connection, expected)
            rpc = _ReadRPC(connection)
            await rpc.send('initialize', dict(clientInfo=dict(name='uif-stock-author-readback', version='1'),
                           capabilities=dict(experimentalApi=True)), sequence=1)
            peer(connection, expected)
            await rpc.send('initialized')
            result = await rpc.send('thread/loaded/list', {}, sequence=2)
            require(set(result) <= {'data', 'nextCursor'} and type(result.get('data')) is list
                    and result.get('nextCursor') is None, 'foo_bootstrap_author_pagination')
            threads = result['data']
            require(all(type(value) is str and bool(value) for value in threads)
                    and len(set(threads)) == len(threads), 'foo_bootstrap_author_threads')
            require(not threads, 'foo_bootstrap_author_loaded')
            peer(connection, expected)
        guard(expected)
        return tuple(threads)

    async def read():
        try:
            async with asyncio.timeout(timeout_seconds):
                expected = config()
                first = await scan(expected)
                second = await scan(expected)
                require(first == second == (), 'foo_bootstrap_author_changed')
                guard(expected)
                return FooBootstrapAuthorObservation(installation, operation, config_pin,
                    author_unit, author_identity, expected['stock']['socket'], expected['stock']['binary'],
                    expected['stock']['build_sha256'], expected['stock']['uid'], expected['stock']['gid'],
                    _URI, 101, first, 2, int(time()))
        except Hold:
            raise
        except Exception:
            # Neither server text nor credential-bearing transport details escape.
            raise Hold('foo_bootstrap_author_unreadable') from None
    return read
