"""Independent Unix accounting owner; never performs model or external effects.

Feed owners must instrument *all* admissions and effect attempts, including
failures, and publish a barrier only after draining their lossless observations.
A barrier is affirmative evidence, never inferred from silence or elapsed time.
"""
from dataclasses import asdict
import errno
from hashlib import sha256
import logging
import os
import re
import secrets
import socket
import struct
import subprocess
from threading import Condition, RLock
from time import monotonic, monotonic_ns

from .handoff_store import Hold, decode, digest, require, wire
from .effect_authority import pinned_sha
from .stokowski_cloudflare.ordinary_owner_transport import _read_deadline
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity, bind_control_systemd_identity
from .stokowski_diagnostics import held_read_diagnostic, held_read_refusal_reason

SNAPSHOT = 'uif.foo-effect-accounting-snapshot/2'
INGEST = 'uif.foo-effect-accounting-observation/2'
COVERAGE = ['model-admission', 'external-effect-attempt']
COUNTERS = ('model_calls', 'live_effects', 'pending_model_calls', 'pending_live_effects')
_STARTUP = struct.Struct('!cQQ')


class _ManagerObservationUnavailable(Hold):
    """A read-only manager observation can be retried before ingest commits."""

    def __init__(self, kind, *, retryable):
        self.kind = kind
        self.retryable = retryable
        super().__init__('accounting_manager_observation_unavailable')


def _manager_failure_kind(exc):
    """Return a bounded diagnostic category, never manager output or exception text."""
    if isinstance(exc, subprocess.TimeoutExpired):
        return 'timeout'
    if isinstance(exc, UnicodeError):
        return 'unicode_error'
    if isinstance(exc, OSError):
        return 'os_error_{}'.format(exc.errno if type(exc.errno) is int else 'unknown')
    if isinstance(exc, subprocess.CalledProcessError):
        return 'manager_exit_{}'.format(exc.returncode)
    return 'subprocess_error'


def _manager_observation_failure(exc):
    """Classify only proven transient manager reads as refreshable."""
    transient = isinstance(exc, (subprocess.TimeoutExpired, BlockingIOError, InterruptedError))
    if isinstance(exc, OSError):
        transient = transient or exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK, errno.EINTR)
    return _ManagerObservationUnavailable(_manager_failure_kind(exc), retryable=transient)


def _startup_sha256(subject, selected, started):
    require(subject in ('native', 'probe') and type(started) is int and started >= 0,
            'accounting_startup_frame')
    return sha256(_STARTUP.pack(b'S', 1, started) + wire({
        'subject': subject, 'selected': asdict(selected),
    })).hexdigest()


def bind_accounting_identity_batch(units):
    """Observe all four service identities in one bounded manager query."""
    return _bind_identity_batch(units, 4)


def _bind_identity_batch(units, size):
    require(type(units) is tuple and len(units) == size and all(type(unit) is str
            and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.@-]*[.]service', unit)
            for unit in units) and len(set(units)) == size, 'accounting_manager_units')
    fields = ('Id', 'MainPID', 'InvocationID', 'ActiveState')

    def observe():
        args = ['/usr/bin/systemctl', 'show', *units, *[arg for key in fields for arg in ('-p', key)]]
        try:
            result = subprocess.check_output(args, timeout=1, text=True, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
            # The caller may refresh this observation for the same, not-yet
            # committed packet.  Malformed rows below remain hard refusals.
            raise _manager_observation_failure(exc) from exc
        require(len(result) <= 8192, 'accounting_manager_observation')
        rows = {}
        for block in result.strip().split('\n\n'):
            pairs = [line.split('=', 1) for line in block.splitlines()]
            require(len(pairs) == len(fields) and all(len(pair) == 2 for pair in pairs),
                    'accounting_manager_observation')
            row = dict(pairs)
            require(set(row) == set(fields) and row['Id'] in units and row['Id'] not in rows
                    and row['ActiveState'] == 'active' and re.fullmatch(r'[0-9]{1,10}', row['MainPID']),
                    'accounting_manager_observation')
            rows[row['Id']] = ControlProcessIdentity(int(row['MainPID']), row['InvocationID'])
        require(set(rows) == set(units), 'accounting_manager_observation')
        return tuple(rows[unit] for unit in units)

    return observe



class FooAccountingOwner:
    """Enrolled readers resolve live systemd identities on every operation.

    Construction is not coverage. Both subjects need explicit initial cumulative
    baselines and contiguous observations from their independent enrolled feed.
    Restarting this owner loses coverage and generates a new epoch.
    """
    def __init__(self, *, owner, native, probe, feed, probe_uid, feed_uid, check_enrollment, observe_identities=None):
        require(all(callable(x) for x in (owner, native, probe, feed, check_enrollment))
                and all(type(x) is int and x >= 0 for x in (probe_uid, feed_uid))
                and (observe_identities is None or callable(observe_identities)),
                'accounting_binding')
        self.owner, self.native, self.probe, self.feed = owner, native, probe, feed
        self.probe_uid, self.feed_uid = probe_uid, feed_uid
        self.check_enrollment = check_enrollment
        self.observe_identities = observe_identities
        self.epoch = secrets.token_hex(32)
        self.rows, self.brackets = {}, {}
        self.generation = None
        self.pending_generation = None
        self.pending_rows = {}
        self.pending_acknowledged = set()
        self.pair_acknowledged = set()
        self.pair_observed_ns = None
        self.pair_logged_epoch = None
        self.sequence = 0
        self.lock = RLock()
        self.progress = Condition(self.lock)

    def _identities(self):
        self.check_enrollment()
        identities = ((self.owner(), self.native(), self.probe(), self.feed())
                      if self.observe_identities is None else self.observe_identities())
        require(len({x.pid for x in identities}) == 4, 'accounting_independence')
        require(identities[0].pid == os.getpid(), 'accounting_owner_process')
        return identities

    def ingest(self, packet, peer):
        with self.lock:
            identities = self._identities()
            owner, native, probe, feed = identities
            require(peer == (feed.pid, self.feed_uid), 'accounting_feed_peer')
            require(type(packet) is dict and set(packet) == {'schema', 'subject', 'selected',
                    'sequence', 'coverage', 'coverage_start_ns', 'from_ns', 'through_ns',
                    'startup_sha256', 'lost_events', *COUNTERS} and packet['schema'] == INGEST
                    and packet['subject'] in ('native', 'probe') and packet['coverage'] == COVERAGE,
                    'accounting_feed_shape')
            subject = native if packet['subject'] == 'native' else probe
            require(packet['selected'] == asdict(subject), 'accounting_feed_subject')
            numbers = ('sequence', 'coverage_start_ns', 'from_ns', 'through_ns', 'lost_events', *COUNTERS)
            require(all(type(packet[k]) is int and packet[k] >= 0 for k in numbers)
                    and packet['coverage_start_ns'] <= packet['from_ns'] <= packet['through_ns'] <= monotonic_ns(),
                    'accounting_feed_numbers')
            require(packet['startup_sha256'] == _startup_sha256(packet['subject'], subject,
                                                                 packet['coverage_start_ns']),
                    'accounting_startup_frame')
            # A changed feed has no continuity with its predecessor, even if
            # Native and Probe keep their identities. Keep the preceding
            # qualified epoch until both replacement streams authenticate
            # sequence-one observations. A partial feed can never mint or
            # inherit counters, brackets, or an epoch.
            changed = identities != self.generation
            if changed:
                if self.pending_generation != identities:
                    pending_generation, pending_rows, pending_acknowledged = identities, {}, set()
                else:
                    pending_generation, pending_rows = self.pending_generation, self.pending_rows
                    pending_acknowledged = self.pending_acknowledged
                old = pending_rows.get(packet['subject'])
            else:
                old = self.rows.get(packet['subject'])
            if old is None:
                # A replacement Feed cannot replay the old sequence-one frame
                # even if a reporter's process identity did not change.
                prior = self.rows.get(packet['subject'])
                require(prior is None or packet['coverage_start_ns'] > prior['through_ns'],
                        'accounting_startup_replayed')
                require(packet['sequence'] == 1 and packet['from_ns'] == packet['coverage_start_ns'],
                        'accounting_feed_initial')
            else:
                require(old['selected'] == packet['selected'] and old['_feed'] == asdict(feed)
                        and packet['sequence'] == old['sequence'] + 1
                        and packet['coverage_start_ns'] == old['coverage_start_ns']
                        and packet['startup_sha256'] == old['startup_sha256']
                        and packet['from_ns'] == old['through_ns']
                        and all(packet[k] >= old[k] for k in ('model_calls', 'live_effects', 'lost_events')),
                        'accounting_feed_discontinuity')
            require(self._identities() == identities, 'accounting_identity_changed')
            if changed:
                self.pending_generation, self.pending_rows = pending_generation, pending_rows
                self.pending_acknowledged = pending_acknowledged
                self.pending_acknowledged.discard(packet['subject'])
                target = self.pending_rows
            else:
                self.pending_generation, self.pending_rows = None, {}
                self.pair_acknowledged.discard(packet['subject'])
                target = self.rows
            target[packet['subject']] = dict(packet, _feed=asdict(feed))
            if changed and set(self.pending_rows) == {'native', 'probe'}:
                self.generation, self.rows = identities, self.pending_rows
                self.pending_generation, self.pending_rows = None, {}
                self.pair_acknowledged, self.pending_acknowledged = self.pending_acknowledged, set()
                self.pair_observed_ns = monotonic_ns()
                self.pair_logged_epoch = None
                self.brackets.clear()
                self.epoch = secrets.token_hex(32)
                self.sequence = 0
            self.progress.notify_all()

    @staticmethod
    def _matches_packet(row, packet):
        return (row is not None and all(row.get(key) == value for key, value in packet.items()))

    def _acknowledge_ingest(self, packet):
        """Record only a completed wire ACK, then emit paired telemetry once.

        This runs after `sendall` returned. A failed response therefore cannot
        qualify either reporter for the diagnostic, and the diagnostic remains
        strictly observational.
        """
        with self.lock:
            subject = packet['subject']
            if self.pending_generation is not None:
                if self._matches_packet(self.pending_rows.get(subject), packet):
                    self.pending_acknowledged.add(subject)
                return
            if self.generation is None or not self._matches_packet(self.rows.get(subject), packet):
                return
            self.pair_acknowledged.add(subject)
            observed = self.pair_observed_ns
            if (self.pair_logged_epoch == self.epoch or observed is None
                    or self.pair_acknowledged != {'native', 'probe'}
                    or set(self.rows) != {'native', 'probe'}
                    or not all(row['through_ns'] >= observed for row in self.rows.values())):
                return
            owner, native, probe, feed = self.generation
            if (self.rows['native']['selected'] != asdict(native)
                    or self.rows['probe']['selected'] != asdict(probe)
                    or any(row['_feed'] != asdict(feed) for row in self.rows.values())):
                return
            rows = (self.rows['native'], self.rows['probe'])
            body = dict(schema='uif.accounting-pair/1', epoch=self.epoch,
                        peers_sha256=digest([asdict(owner), asdict(native), asdict(probe), asdict(feed)]),
                        native_startup_sha256=rows[0]['startup_sha256'],
                        probe_startup_sha256=rows[1]['startup_sha256'],
                        coverage_start_ns=max(row['coverage_start_ns'] for row in rows),
                        observed_ns=observed,
                        covered_through_ns=min(row['through_ns'] for row in rows),
                        **{key: sum(row[key] for row in rows) for key in COUNTERS},
                        lost_events=sum(row['lost_events'] for row in rows))
            self.pair_logged_epoch = self.epoch
            try:
                # The isolated service has no logging configuration. Use its
                # default journal threshold for this one epoch transition.
                logging.getLogger(__name__).warning('UIF_ACCOUNTING_PAIR %s', wire(body).decode('ascii'))
            except Exception:
                # Journal availability cannot affect the authenticated ingest.
                pass

    def _ingest_while_observable(self, packet, peer, stopped):
        """Refresh a transient manager read without resending or mutating `packet`.

        `ingest` performs its final identity verification before changing rows, so
        retrying after this specific read-only failure cannot commit a stale or
        partial observation. A permanent error or a lifecycle stop refuses it.
        The short wait avoids spinning while the manager recovers.
        """
        require(stopped is None or (callable(getattr(stopped, 'is_set', None))
                and callable(getattr(stopped, 'wait', None))), 'accounting_ingest_stop')
        logged = False
        while True:
            try:
                self.ingest(packet, peer)
                return True
            except _ManagerObservationUnavailable as exc:
                if not exc.retryable or stopped is None or stopped.is_set():
                    logging.getLogger(__name__).warning(
                        'Foo accounting ingest refused reason=%s packet_sha256=%s',
                        exc.kind, digest(packet))
                    return False
                if not logged:
                    logging.getLogger(__name__).warning(
                        'Foo accounting ingest refresh reason=%s packet_sha256=%s',
                        exc.kind, digest(packet))
                    logged = True
                # This is a re-observation cadence, never a coverage verdict or
                # permission to replay the sender's packet.
                stopped.wait(0.1)
                if stopped.is_set():
                    return False

    def snapshot(self, request, peer, *, cancelled=None):
        with self.lock:
            identities = self._identities()
            owner, native, probe, feed = identities
            require(peer == (probe.pid, self.probe_uid), 'accounting_probe_peer')
            require(type(request) is dict and set(request) == {'schema', 'nonce', 'phase',
                    'continuation_sha256', 'deployment_sha256', 'selected', 'probe_pid', 'through_ns'}
                    and request['schema'] == SNAPSHOT and request['phase'] in ('before', 'after')
                    and type(request['nonce']) is str and len(request['nonce']) == 32
                    and all(c in '0123456789abcdef' for c in request['nonce'])
                    and request['selected'] == asdict(native) and request['probe_pid'] == probe.pid
                    and type(request['through_ns']) is int and 0 <= request['through_ns'] <= monotonic_ns(),
                    'accounting_snapshot_request')
            pinned_sha(request['continuation_sha256'])
            pinned_sha(request['deployment_sha256'])
            require(cancelled is None or callable(cancelled), 'accounting_snapshot_cancel')
            require(self.generation == identities and set(self.rows) == {'native', 'probe'},
                    'accounting_missing_coverage')
            # A watermark is affirmative evidence.  Wait only for a Feed
            # progress event or an authenticated generation change; elapsed
            # time is neither coverage nor a reason to discard this read.
            # `cancelled` is injected by callers that have an independent
            # cancellation signal; it can never turn missing coverage into a
            # successful snapshot.
            while (self.generation == identities and self.pending_generation is None
                   and set(self.rows) == {'native', 'probe'}
                   and not all(r['through_ns'] >= request['through_ns']
                               for r in self.rows.values())):
                require(cancelled is None or not cancelled(), 'accounting_snapshot_cancelled')
                self.progress.wait()
            require(self.generation == identities and self.pending_generation is None and all(
                r['through_ns'] >= request['through_ns'] for r in self.rows.values()),
                'accounting_incomplete_coverage')
            rows = [self.rows['native'], self.rows['probe']]
            for row, subject in zip(rows, (native, probe)):
                require(row['selected'] == asdict(subject) and row['_feed'] == asdict(feed)
                        and row['coverage_start_ns'] <= request['through_ns'] <= row['through_ns']
                        and row['lost_events'] == row['pending_model_calls']
                        == row['pending_live_effects'] == 0, 'accounting_incomplete_coverage')
            require(rows[0]['startup_sha256'] != rows[1]['startup_sha256']
                    and native.invocation != probe.invocation,
                    'accounting_startup_pair')
            key = request['nonce']
            binding = (request['continuation_sha256'], request['deployment_sha256'], identities)
            if request['phase'] == 'before':
                require(key not in self.brackets and len(self.brackets) < 1024, 'accounting_bracket')
            else:
                require(key in self.brackets and self.brackets[key][0] == binding
                        and request['through_ns'] >= self.brackets[key][1], 'accounting_bracket')
            require(self._identities() == identities, 'accounting_identity_changed')
            self.sequence += 1
            result = dict(schema=SNAPSHOT, request_sha256=digest(request), owner=asdict(owner),
                          selected=asdict(native), probe=asdict(probe), probe_pid=probe.pid, coverage=list(COVERAGE),
                          epoch=self.epoch, sequence=self.sequence,
                          native_startup_sha256=rows[0]['startup_sha256'],
                          probe_startup_sha256=rows[1]['startup_sha256'],
                          coverage_start_ns=max(r['coverage_start_ns'] for r in rows),
                          covered_through_ns=min(r['through_ns'] for r in rows), lost_events=0,
                          **{k: sum(r[k] for r in rows) for k in COUNTERS})
            if request['phase'] == 'before':
                self.brackets[key] = binding, request['through_ns']
            else:
                del self.brackets[key]
            return result

    def cancel_waiters(self):
        """Wake pending snapshots so their caller-owned cancellation can refuse."""
        with self.lock:
            self.progress.notify_all()

    def serve_connection(self, connection, *, ingest=False, stopped=None):
        """Serve one real Unix peer on separately mounted read or ingest sockets."""
        started, operation, reported = monotonic(), None, False

        def observed(outcome, reason, *, error=None):
            # Ingest is Feed's write-side protocol, not the Probe held read.
            nonlocal reported
            reported = True
            if not ingest:
                held_read_diagnostic('accounting', outcome, reason, started,
                                     operation=operation, error=error)

        try:
            with connection:
                require(connection.family == socket.AF_UNIX and connection.type == socket.SOCK_STREAM,
                        'accounting_unix_socket')
                connection.settimeout(5)
                pid, uid, _ = struct.unpack('iII', connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                raw = _read_deadline(connection, 5, limit=8192)
                if not raw:
                    observed('eof', 'evidence_missing')
                packet = decode(raw, limit=8192)
                require(raw == wire(packet), 'accounting_canonical_packet')
                operation = sha256(raw).hexdigest()
                if ingest:
                    accepted = self._ingest_while_observable(packet, (pid, uid), stopped)
                    reply = ({'schema': INGEST, 'request_sha256': digest(packet)} if accepted else
                             {'schema': INGEST, 'request_sha256': digest(packet),
                              'refused': 'accounting_manager_observation_unavailable'})
                else:
                    require(stopped is None or callable(getattr(stopped, 'is_set', None)),
                            'accounting_snapshot_cancel')
                    # Preserve the established two-argument owner-port contract
                    # for embedded/synthetic owners.  The optional cancellation
                    # hook is only supplied by the real supervised server.
                    reply = (self.snapshot(packet, (pid, uid)) if stopped is None else
                             self.snapshot(packet, (pid, uid), cancelled=stopped.is_set))
                connection.sendall(wire(reply))
                if ingest and 'refused' not in reply:
                    self._acknowledge_ingest(packet)
        except Hold as exc:
            reason = str(exc)
            if reason == 'ordinary_owner_transport_timeout':
                outcome, reason = 'timeout', 'reader_timeout'
            elif reason in {'invalid_json', 'input_size', 'object_required', 'duplicate_json_key', 'nonfinite_json',
                            'ordinary_owner_transport_size'}:
                outcome, reason = 'invalid_response', 'response_encoding'
            else:
                outcome, reason = 'hold', held_read_refusal_reason(reason)
            if not reported:
                observed(outcome, reason, error=exc)
            raise
        except OSError as exc:
            outcome, reason = ('timeout', 'reader_timeout') if isinstance(exc, socket.timeout) else (
                'unavailable', 'reader_unavailable')
            if not reported:
                observed(outcome, reason, error=exc)
            raise
        else:
            observed('authenticated', 'response_verified')

    def serve(self, listener, *, ingest=False, stopped):
        """Run on an already bound owner socket; no installation or service control."""
        listener.settimeout(0.2)
        last_refusal = None
        while not stopped.is_set():
            try:
                connection, _ = listener.accept()
            except socket.timeout:
                continue
            try:
                self.serve_connection(connection, ingest=ingest, stopped=stopped)
            except (Hold, OSError, ValueError) as exc:
                # Reasons are stable codes, not peer-supplied text or payloads.
                now = monotonic_ns()
                if last_refusal is None or now - last_refusal >= 30_000_000_000:
                    reason = str(exc) if isinstance(exc, Hold) else type(exc).__name__
                    if not re.fullmatch(r'(?:accounting_|ordinary_owner_transport_)[a-z0-9_]+', reason):
                        reason = type(exc).__name__
                    logging.getLogger(__name__).warning('Foo accounting %s refused: %s',
                        'ingest' if ingest else 'snapshot', reason)
                    last_refusal = now
                # An invalid/unavailable feed never receives a fabricated snapshot.
                continue


def bind_foo_accounting_owner(*, enrollment_path, enrollment_sha256, feed_path, feed_sha256):
    """Bind protected immutable owner/feed enrollments without starting a service."""
    pin, feed_pin = pinned_sha(enrollment_sha256), pinned_sha(feed_sha256)
    enrollment, feed = protected_record(enrollment_path), protected_record(feed_path)
    require(digest(enrollment) == pin and digest(feed) == feed_pin
            and set(enrollment) == {'schema', 'unit', 'uid', 'socket', 'destination_unit', 'coverage'}
            and enrollment['schema'] == 'uif.foo-effect-accounting-enrollment/1'
            and enrollment['coverage'] == COVERAGE
            and set(feed) == {'schema', 'unit', 'uid', 'probe_unit', 'probe_uid'}
            and feed['schema'] == 'uif.foo-effect-accounting-feed-enrollment/1'
            and len({enrollment['unit'], enrollment['destination_unit'], feed['unit'], feed['probe_unit']}) == 4,
            'accounting_enrollment')

    def check():
        require(protected_record(enrollment_path) == enrollment and protected_record(feed_path) == feed
                and os.geteuid() == enrollment['uid'], 'accounting_enrollment_changed')

    manager = bind_accounting_identity_batch((enrollment['unit'], enrollment['destination_unit'],
                                               feed['probe_unit'], feed['unit']))
    return FooAccountingOwner(owner=bind_control_systemd_identity(enrollment['unit']),
        native=bind_control_systemd_identity(enrollment['destination_unit']),
        probe=bind_control_systemd_identity(feed['probe_unit']),
        feed=bind_control_systemd_identity(feed['unit']), probe_uid=feed['probe_uid'],
        feed_uid=feed['uid'], check_enrollment=check, observe_identities=manager)
