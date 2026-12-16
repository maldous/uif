"""Ordered admission/effect events from the selected Native and probe processes.

The independent feed counts begin events, never caller-reported totals. An
ordered watermark is sent under the same lock as each begin/end. It covers
only earlier events on that uninterrupted stream. Failure to observe must
not retry, deny, or alter a business operation. After loss only a replacement
feed may open a new interval, with no continuity across the gap.
"""
from contextlib import contextmanager
from dataclasses import asdict
from functools import wraps
from hashlib import sha256
import logging
import os
import socket
import struct
import threading
from select import select
from subprocess import SubprocessError
from time import monotonic, monotonic_ns

from .handoff_store import Hold, decode, digest, require, wire
from .stokowski_cloudflare.ordinary_owner_transport import _peer_equals
from .stokowski_foo_accounting_owner import INGEST, COUNTERS, COVERAGE, _manager_observation_failure

_FRAME = struct.Struct("!cQQ")
_BEGIN = {b"M": "model_calls", b"W": "live_effects"}
_stream = None
_LOG = logging.getLogger(__name__)


class EventStream:
    """One stream per process from startup, before any worker can enter."""
    def __init__(self, connection, *, path=None, feed=None, feed_uid=None, selected=None):
        require(connection is None or (connection.family == socket.AF_UNIX
                and connection.type == socket.SOCK_SEQPACKET), "effect_stream_socket")
        require((connection is not None and path is feed is feed_uid is selected is None)
                or (isinstance(path, str) and path and callable(feed)
                    and type(feed_uid) is int and feed_uid >= 0),
                "effect_stream_reconnect_binding")
        self.pid = os.getpid()
        self.connection = connection
        # Only a process that *started* without a Feed is prevented from
        # entering its first effect.  A later transport loss remains an
        # unknown retained by the existing accounting/recovery path; it is not
        # retrospectively labelled as an unattempted effect.
        self.require_start = connection is None
        self.path, self.feed, self.feed_uid, self.selected = path, feed, feed_uid, selected
        self.lock = threading.Lock()
        self.sequence = 0
        self.pending = 0
        self.reconnecting = False
        self.retry_at, self.retry_delay = 0.0, 0.25
        if connection is not None:
            connection.setblocking(False)
            self.emit(b"S")

    def _send_locked(self, code):
        if self.connection is None or self.pid != os.getpid():
            return False
        self.sequence += 1
        try:
            if self.connection.send(_FRAME.pack(code, self.sequence, monotonic_ns())) == _FRAME.size:
                return True
        except OSError:
            pass
        self._disconnect_locked()
        return False

    def _disconnect_locked(self):
        if self.connection is not None:
            self.connection.close()
            self.connection = None

    def reconnect_if_idle(self):
        """Reconnect from the background after a genuine feed replacement.

        Business attempts never call this method.  Their begin/end accounting
        stays local while disconnected, so a new feed cannot mistake a late
        end for an event in its clean epoch.
        """
        with self.lock:
            if (self.path is None or self.connection is not None or self.pending
                    or self.reconnecting or self.pid != os.getpid()
                    or monotonic() < self.retry_at):
                return False
            self.reconnecting = True
            previous = self.selected
        conn = None
        connected = False
        try:
            selected = self.feed()
            if selected == previous:
                return False
            conn = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            conn.settimeout(3)
            conn.connect(self.path)
            _peer_equals(conn, self.feed_uid, selected.pid)
            if self.feed() != selected:
                return False
            conn.setblocking(False)
            with self.lock:
                if self.pending or self.connection is not None or self.pid != os.getpid():
                    return False
                self.connection, self.sequence = conn, 0
                conn = None
                connected = self._send_locked(b"S")
                if connected:
                    self.selected = selected
                    self.require_start = False
                return connected
        except (Hold, OSError, TimeoutError, SubprocessError):
            return False
        finally:
            if conn is not None:
                conn.close()
            with self.lock:
                self.reconnecting = False
                if connected:
                    self.retry_at, self.retry_delay = 0.0, 0.25
                else:
                    self.retry_at = monotonic() + self.retry_delay
                    self.retry_delay = min(self.retry_delay * 2, 5.0)

    def begin(self, code):
        with self.lock:
            if self.pid != os.getpid():
                return False
            # The initial Start and first effect share this lock.  A failed
            # Start therefore cannot race a caller that observed a non-null
            # connection just before the transport disappeared.
            require(not self.require_start or self.connection is not None,
                    "effect_stream_unavailable")
            self.pending += 1
            return self._send_locked(code)

    def finish(self, code):
        with self.lock:
            if self.pid != os.getpid():
                return False
            require(self.pending > 0, "effect_stream_unmatched_end")
            self.pending -= 1
            return self._send_locked(code)

    def pulse(self, stopped=None):
        stopped = threading.Event() if stopped is None else stopped
        while self.pid == os.getpid() and not stopped.is_set():
            if not self.emit(b"T"):
                if self.path is None:
                    return
                self.reconnect_if_idle()
            stopped.wait(0.25)

    def emit(self, code):
        with self.lock:
            if self.connection is None or self.pid != os.getpid():
                return False
            return self._send_locked(code)


@contextmanager
def observe_attempt(model=False):
    """Count a whole admitted operation, including exceptions and cancellation."""
    from .stokowski_foo_writer_barrier import guard_send
    with guard_send(), _count_attempt(model):
        yield


@contextmanager
def _count_attempt(model):
    stream = _stream
    if stream is None:
        yield
        return
    code = b"M" if model else b"W"
    stream.begin(code)
    try:
        yield
    finally:
        stream.finish(code.lower())


def _measured_write(method):
    @wraps(method)
    async def measured(*args, **kwargs):
        with observe_attempt():
            return await method(*args, **kwargs)
    return measured


def start_reporting(*, path, feed, feed_uid, tracker=None):
    """Called once by the pinned launcher. The probe has no tracker client."""
    global _stream
    require(_stream is None, "effect_stream_duplicate")
    if tracker is not None:
        methods = ("post_comment", "upload_file", "create_label", "add_label", "update_issue_state")
        require(all(callable(getattr(tracker, name, None)) for name in methods),
                "effect_stream_tracker")
    # A delayed Feed must not turn Native/Probe startup into a failed service.
    # The pulse performs an authenticated replacement connection and emits its
    # sequence-one Start frame before any attempt can enter.
    stream = EventStream(None, path=str(path), feed=feed, feed_uid=feed_uid)
    if tracker is not None:
        for name in methods:
            setattr(tracker, name, _measured_write(getattr(tracker, name)))
    _stream = stream
    threading.Thread(target=stream.pulse, name="foo-effect-watermark", daemon=True).start()


class EventReader:
    """Authenticate one live incarnation. Never accept a resume halfway through."""
    def __init__(self, connection, *, subject, identity, uid):
        require(subject in ("native", "probe") and connection.family == socket.AF_UNIX
                and connection.type == socket.SOCK_SEQPACKET, "effect_reader_subject")
        self.subject = subject
        self.identity = identity
        self.selected = identity()
        _peer_equals(connection, uid, self.selected.pid)
        self.connection = connection
        self.frame = self.sequence = self.through = self.start = self.time = 0
        self.startup_sha256 = None
        self.totals = dict.fromkeys(COUNTERS, 0)
        self.invalid = False

    def _consume(self, raw):
        require(len(raw) == _FRAME.size, "effect_reader_disconnected")
        code, index, when = _FRAME.unpack(raw)
        require(index == self.frame + 1 and self.time <= when <= monotonic_ns()
                and (self.frame == 0) == (code == b"S"), "effect_reader_gap")
        self.time, self.frame = when, index
        if code == b"S":
            self.start = self.through = when
            self.startup_sha256 = sha256(raw + wire({"subject": self.subject,
                "selected": asdict(self.selected)})).hexdigest()
            return None
        if code == b"T":
            require(self.identity() == self.selected, "effect_reader_restarted")
            require(self.startup_sha256 is not None, "effect_reader_startup")
            self.sequence += 1
            packet = dict(schema=INGEST, subject=self.subject, selected=asdict(self.selected),
                coverage=list(COVERAGE), coverage_start_ns=self.start, from_ns=self.through,
                through_ns=when, sequence=self.sequence, startup_sha256=self.startup_sha256,
                lost_events=0, **self.totals)
            self.through = when
            return packet
        name = _BEGIN.get(code.upper())
        require(name is not None, "effect_reader_code")
        pending = "pending_" + name
        if code in _BEGIN:
            self.totals[name] += 1
            self.totals[pending] += 1
        else:
            require(self.totals[pending] > 0, "effect_reader_unmatched_end")
            self.totals[pending] -= 1
        return None

    def read(self):
        require(not self.invalid, "effect_reader_closed")
        self.invalid = True
        while True:
            raw = self.connection.recv(_FRAME.size + 1)
            packet = self._consume(raw)
            if packet is not None:
                self.invalid = False
                return packet

    def read_ready(self):
        """Consume exactly one frame from a socket selected as readable."""
        require(not self.invalid, "effect_reader_closed")
        self.invalid = True
        packet = self._consume(self.connection.recv(_FRAME.size + 1))
        self.invalid = False
        return packet


def _ingest_observation(packet, reason):
    """Record only a redacted correlation for one failed ingest read."""
    _LOG.warning("Foo effect-feed ingest observation reason=%s packet_sha256=%s",
                 reason, digest(packet))


def _ingest_hold(packet, reason):
    _ingest_observation(packet, reason)
    raise Hold("effect_reader_ingest_" + reason)


def _observe_manager(read, stopped, *, role="accounting", packet=None):
    """Refresh only a read. Never put a transport send or frame read here."""
    logged = False
    while not stopped.is_set():
        try:
            return read()
        except (SubprocessError, OSError, UnicodeError) as exc:
            failure = _manager_observation_failure(exc)
            if not logged or not failure.retryable:
                _LOG.warning("Foo effect-feed manager role=%s reason=%s refresh=%s packet_sha256=%s",
                             role, failure.kind, failure.retryable, digest(packet) if packet else "-")
                logged = True
            if not failure.retryable:
                raise Hold("effect_reader_manager_unavailable") from None
            stopped.wait(0.1)
    raise Hold("effect_reader_ingest_cancelled")


def _await_ingest_reply(connection, packet, *, owner, selected, stopped, ready=select):
    """Read one Accounting reply without converting socket idleness into a verdict.

    An idle socket only causes another authenticated manager observation.  It
    cannot create a second request or change an uncertain request into a
    refusal.  Accounting closes after its one canonical reply; EOF is the
    framing event for this local stream protocol.
    """
    raw = bytearray()
    delayed = False
    while True:
        if stopped.is_set():
            _ingest_hold(packet, "cancelled")
        readable, _, _ = ready([connection], [], [], 0.25)
        if not readable:
            # Idle is an observation point, not a request deadline. Refresh
            # the same enrolled manager identity before waiting again.
            require(_observe_manager(owner, stopped, packet=packet) == selected, "effect_reader_accounting_changed")
            if not delayed:
                _ingest_observation(packet, "ack_pending")
                delayed = True
            continue
        try:
            chunk = connection.recv(min(4096, 1025 - len(raw)))
        except socket.timeout:
            require(_observe_manager(owner, stopped, packet=packet) == selected, "effect_reader_accounting_changed")
            if not delayed:
                _ingest_observation(packet, "ack_pending")
                delayed = True
            continue
        except BlockingIOError:
            continue
        except OSError:
            _ingest_hold(packet, "lost_reply")
        if not chunk:
            if not raw:
                _ingest_hold(packet, "eof")
            try:
                reply = decode(bytes(raw), limit=1024)
            except Hold:
                _ingest_hold(packet, "malformed")
            expected = {"schema": INGEST, "request_sha256": digest(packet)}
            refused = {**expected, "refused": "accounting_manager_observation_unavailable"}
            require(_observe_manager(owner, stopped, packet=packet) == selected, "effect_reader_accounting_changed")
            if reply == refused:
                _ingest_hold(packet, "accounting_unavailable")
            if reply != expected:
                _ingest_hold(packet, "unknown")
            return
        raw.extend(chunk)
        if len(raw) > 1024:
            _ingest_hold(packet, "malformed")


def _forward_packet(reader, packet, *, endpoint, owner, selected, stopped):
    """Forward one already-read watermark under its pre-read owner identity."""
    if stopped.is_set():
        return
    sending = False
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            # Do not attach an elapsed deadline to a request that has not been
            # sent. A real connect error remains a pre-send transport refusal.
            conn.connect(str(endpoint.path))
            _peer_equals(conn, endpoint.uid, selected.pid)
            require(_observe_manager(owner, stopped, packet=packet) == selected, "effect_reader_accounting_changed")
            sending = True
            conn.sendall(wire(packet))
            conn.shutdown(socket.SHUT_WR)
            _await_ingest_reply(conn, packet, owner=owner, selected=selected, stopped=stopped)
    except OSError:
        _ingest_hold(packet, "lost_reply" if sending else "unavailable")


def forward_one(reader, *, endpoint, owner, stopped):
    """Forward measured watermarks only. An unacknowledged ingest ends coverage."""
    selected = _observe_manager(owner, stopped)
    packet = reader.read()
    _forward_packet(reader, packet, endpoint=endpoint, owner=owner, selected=selected, stopped=stopped)


def _drain_streams(streams, *, endpoint, owner, stopped, ready=select, clock=monotonic):
    """Fairly drain one ready frame per enrolled peer without idle failure verdicts."""
    readers = tuple(streams.values())
    owners = {}
    while not stopped.is_set():
        # Quiet peers are normal between watermark pulses. Identity is checked
        # on each received heartbeat/frame by EventReader; an idle poll must
        # not create manager churn or turn elapsed time into an outage verdict.
        readable, _, _ = ready([reader.connection for reader in readers], [], [], 0.25)
        if not readable:
            continue
        # Every ready peer gets at most one frame per turn.  A Native backlog
        # therefore cannot monopolise service while Probe is ready.
        for reader in readers:
            if reader.connection not in readable:
                continue
            selected = owners.get(reader)
            if selected is None:
                selected = _observe_manager(owner, stopped)
                owners[reader] = selected
            packet = reader.read_ready()
            if packet is not None:
                del owners[reader]
                _forward_packet(reader, packet, endpoint=endpoint, owner=owner,
                                selected=selected, stopped=stopped)


def read_stream_profile(reference):
    from pathlib import Path
    from .effect_authority import pinned_sha
    from .stokowski_cloudflare.remote_authority import protected_record
    require(type(reference) is dict and set(reference) == {"path", "sha256"},
            "effect_stream_reference")
    path = Path(reference["path"])
    require(path.is_absolute() and ".." not in path.parts, "effect_stream_path")
    row = protected_record(path)
    require(type(row) is dict and digest(row) == pinned_sha(reference["sha256"])
            and set(row) == {"schema", "feed", "accounting", "ingest", "socket", "probe",
                             "native", "tracker_sha256"}
            and row["schema"] == "uif.foo-effect-stream/1", "effect_stream_profile")
    for role in ("feed", "accounting", "probe", "native"):
        value = row[role]
        require(type(value) is dict and set(value) == {"unit", "uid"}
                and type(value["uid"]) is int and value["uid"] >= 0, "effect_stream_role")
    require(len({row[k]["unit"] for k in ("feed","accounting","native","probe")}) == 4
            and row["socket"] != row["ingest"] and pinned_sha(row["tracker_sha256"]),
            "effect_stream_independence")
    for name in ("socket", "ingest"):
        key = Path(row[name])
        require(key.is_absolute() and key != Path("/") and ".." not in key.parts,
                "effect_stream_path")
    return row


def start_enrolled_reporting(reference, role, unit):
    from hashlib import sha256
    from pathlib import Path
    from .stokowski_foo_admission_publication_transport import bind_control_systemd_identity
    row = read_stream_profile(reference)
    require(role in ("native", "probe") and row[role] == {"unit":unit, "uid":os.geteuid()},
            "effect_stream_binding")
    tracker = None
    if role == "native":
        from stokowski import linear
        require(sha256(Path(linear.__file__).read_bytes()).hexdigest() == row["tracker_sha256"],
                "effect_stream_tracker_pin")
        tracker = linear.LinearClient
    start_reporting(path=row["socket"], feed=bind_control_systemd_identity(row["feed"]["unit"]),
                    feed_uid=row["feed"]["uid"], tracker=tracker)


def serve_feed(reference, listener, stopped):
    """The enrolled feed creates its own listener so both peers can verify PIDs."""
    from pathlib import Path
    from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
    from .stokowski_foo_admission_publication_transport import bind_control_systemd_identity
    row = read_stream_profile(reference)
    def bind_peer(role):
        read = bind_control_systemd_identity(row[role]["unit"])
        return lambda: _observe_manager(read, stopped, role=role)
    identities = {role: bind_peer(role) for role in ("native", "probe", "feed")}
    identities["accounting"] = bind_control_systemd_identity(row["accounting"]["unit"])
    require(listener.family == socket.AF_UNIX and listener.type == socket.SOCK_SEQPACKET
            and listener.getsockname() == row["socket"]
            and listener.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)
            and row["feed"]["uid"] == os.geteuid() and identities["feed"]().pid == os.getpid(),
            "effect_stream_listener")
    endpoint = OwnerEndpoint(Path(row["ingest"]), row["accounting"]["uid"])
    listener.settimeout(0.5)
    streams = {}
    # Enroll both streams for this measurement epoch. Losing either one
    # terminates the epoch. Never adopt another peer under a previous identity.
    try:
        while len(streams) < 2 and not stopped.is_set():
            try:
                conn, _ = listener.accept()
            except TimeoutError:
                continue
            try:
                pid, uid, _ = struct.unpack("iII", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                subject = next((role for role in ("native", "probe") if role not in streams
                    and uid == row[role]["uid"] and pid == identities[role]().pid), None)
                require(subject is not None, "effect_stream_peer")
                conn.settimeout(4)
                streams[subject] = EventReader(conn, subject=subject, identity=identities[subject], uid=uid)
            except BaseException:
                conn.close()
                raise
        if stopped.is_set():
            return
        def accounting():
            require(read_stream_profile(reference) == row and identities["feed"]().pid == os.getpid(),
                    "effect_stream_enrollment_changed")
            return identities["accounting"]()
        try:
            _drain_streams(streams, endpoint=endpoint, owner=accounting, stopped=stopped)
        except (Hold, OSError):
            if not stopped.is_set():
                raise
    finally:
        for reader in streams.values():
            reader.connection.close()
