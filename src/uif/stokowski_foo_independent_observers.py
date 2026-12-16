"""Installed probe observers. Trust inputs belong to separately enrolled owners.

The launcher pins the source attestation independently of the destination and
pins the accounting enrollment independently of Native status. No final
selection verifier is consumed and no absence is converted to a zero count.
"""
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
import os
import re
import secrets
import socket
from time import monotonic, monotonic_ns

from .effect_authority import pinned_sha
from .handoff_store import Hold, decode, digest, require, wire
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint, _peer_equals
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_accounting_owner import SNAPSHOT
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity, bind_control_systemd_identity
from .stokowski_foo_independent_health import BoundedReadTrace
from .stokowski_foo_independent_probe import InstalledSourceObservation
from .stokowski_foo_production_readbacks import FooSelectedDestination, bind_foo_live_destination_observer
from .stokowski_diagnostics import held_read_diagnostic, held_read_refusal_reason


def _absolute(value):
    require(type(value) is str and Path(value).is_absolute() and Path(value) != Path('/')
            and '..' not in Path(value).parts and str(Path(value)) == value, 'foo_observer_path')
    return Path(value)


class _AccountingReplyFailure(Hold):
    """Keep the established unknown result with its local transport class."""

    def __init__(self, outcome, reason, error=None):
        self.outcome, self.reason, self.error = outcome, reason, error
        super().__init__('foo_accounting_snapshot_unavailable')


def _read_accounting_reply(connection, *, limit=8192, started=None, operation=None):
    """Read one canonical accounting reply until its authenticated peer closes.

    Accounting coverage advances on Feed events, not a wall-clock budget.  A
    caller cancellation closes this local socket; a peer exit yields an empty
    or incomplete reply and therefore remains an unknown rather than a clean
    observation.  The protocol has no continuation/retry token, so this
    helper intentionally never retries or reconstructs a request.
    """
    out = bytearray()
    try:
        while len(out) <= limit:
            chunk = connection.recv(min(4096, limit + 1 - len(out)))
            if not chunk:
                if not out:
                    if started is not None:
                        held_read_diagnostic('probe', 'eof', 'evidence_missing', started,
                                             operation=operation)
                    raise _AccountingReplyFailure('eof', 'evidence_missing')
                return bytes(out)
            out.extend(chunk)
    except OSError as exc:
        outcome, reason = ('timeout', 'reader_timeout') if isinstance(exc, socket.timeout) else (
            'unavailable', 'reader_unavailable')
        if started is not None:
            held_read_diagnostic('probe', outcome, reason, started, operation=operation, error=exc)
        raise _AccountingReplyFailure(outcome, reason, exc) from exc
    raise Hold('foo_accounting_snapshot_unavailable')


def bind_foo_installed_source_observer(*, destination, source_path, source_sha256):
    """Read the independently pinned current-install attestation and actual bytes.

    The source owner must have verified source-to-artifact provenance before
    pinning this record; trusting a destination-supplied hash would be circular.
    The existing probe builder additionally matches the operation's install
    original to the continuation and independently observed canonical merge.
    """
    require(type(destination) is FooSelectedDestination, 'foo_source_destination')
    source_path = _absolute(str(source_path))
    pin = pinned_sha(source_sha256)
    live = bind_foo_live_destination_observer(destination)

    def read(expected):
        require(expected == destination, 'foo_source_destination')
        row = protected_record(source_path)
        require(type(row) is dict and set(row) == {'schema', 'repository', 'source_commit',
                'release_sha256', 'entry_sha256', 'argv_sha256', 'installation_sha256',
                'selected', 'selector_path', 'selector_sha256', 'install_original_path', 'install_original_sha256', 'install_enrollment_sha256'}
                and row['schema'] == 'uif.foo-independent-installed-source/1'
                and digest(row) == pin and row['repository'] == destination.repository
                and type(row['source_commit']) is str and re.fullmatch(r'[0-9a-f]{40}', row['source_commit']),
                'foo_source_attestation')
        for key in ('release_sha256', 'entry_sha256', 'argv_sha256', 'installation_sha256',
                    'install_original_sha256', 'install_enrollment_sha256'):
            pinned_sha(row[key])
        selected = ControlProcessIdentity(**row['selected'])
        original_path = _absolute(row['install_original_path'])
        require(original_path != source_path and original_path != destination.selection_path,
                'foo_source_original_separation')
        original = protected_record(original_path)
        require(type(original) is dict and set(original) == {'schema', 'enrollment_sha256', 'operation',
                'continuation_sha256', 'formation', 'previous', 'selected', 'previous_selection_sha256',
                'argv_sha256', 'entry_sha256'} and digest(original) == row['install_original_sha256']
                and original['schema'] == 'uif.foo-enrolled-install-original/1'
                and original['enrollment_sha256'] == row['install_enrollment_sha256']
                and type(original['operation']) is str and re.fullmatch(r'[0-9a-f]{32}', original['operation'])
                and original_path.name == 'install-' + original['operation'] + '.json'
                and original['selected'] == asdict(selected)
                and ControlProcessIdentity(**original['previous']).invocation != selected.invocation
                and original['argv_sha256'] == row['argv_sha256']
                and original['entry_sha256'] == row['entry_sha256'], 'foo_source_install_original')
        pinned_sha(original['continuation_sha256'])
        formation = original['formation']
        require(type(formation) is dict and all(formation.get(k) == row[k] for k in
                ('repository', 'source_commit', 'release_sha256', 'installation_sha256')),
                'foo_source_install_formation')
        # The evidence writer creates its final destination selection *after*
        # this probe. Read the installed activation selection independently.
        selector_path = _absolute(row['selector_path'])
        require(len({selector_path, original_path, source_path, destination.selection_path}) == 4,
                'foo_source_selector_separation')
        selector = {'schema': 'uif.foo-active-install-selection/1', 'unit': destination.unit,
            **{k: row[k] for k in ('repository', 'installation_sha256', 'release_sha256', 'source_commit',
                                    'argv_sha256', 'entry_sha256')}, 'invocation_id': selected.invocation}
        actual = (selected, row['argv_sha256'], row['entry_sha256'])
        require(digest(selector) == pinned_sha(row['selector_sha256'])
                and protected_record(selector_path) == selector and live(destination) == actual
                and protected_record(original_path) == original and protected_record(source_path) == row
                and protected_record(selector_path) == selector and live(destination) == actual,
                'foo_source_installed_changed')
        return InstalledSourceObservation(selected, row['repository'], row['source_commit'],
                                          row['release_sha256'], row['entry_sha256'], row['install_original_sha256'])
    return read


def bind_foo_accounted_read_trace(*, enrollment_path, enrollment_sha256, destination,
                                   include_coverage=False):
    """Bracket reads with cumulative, lossless accounting over one live invocation.

    The separately enrolled accounting service implements this read-only Unix
    snapshot protocol. Its covered-through barrier must include all admissions
    and effects (including pending work) through the requested monotonic instant.
    The witness authenticates the probe PID from the Unix peer and covers
    both that probe and the selected destination. Counters count attempts, including failed attempts, rather than final results.
    Missing instrumentation, history loss or unavailable service fails closed.
    """
    require(type(include_coverage) is bool, 'foo_accounting_binding')
    enrollment_path = _absolute(str(enrollment_path))
    pin = pinned_sha(enrollment_sha256)
    row = protected_record(enrollment_path)
    require(type(destination) is FooSelectedDestination and type(row) is dict and set(row) ==
            {'schema', 'unit', 'uid', 'socket', 'destination_unit', 'coverage'}
            and digest(row) == pin and row['schema'] == 'uif.foo-effect-accounting-enrollment/1'
            and row['destination_unit'] == destination.unit and row['unit'] != destination.unit
            and type(row['uid']) is int and row['uid'] >= 0
            and row['coverage'] == ['model-admission', 'external-effect-attempt'], 'foo_accounting_enrollment')
    endpoint = OwnerEndpoint(_absolute(row['socket']), row['uid'])
    witness = bind_control_systemd_identity(row['unit'])
    live = bind_foo_live_destination_observer(destination)

    def trace(sample, continuation, deployment):
        continuation, deployment = pinned_sha(continuation), pinned_sha(deployment)
        owner, target = witness(), live(destination)
        require(type(owner) is ControlProcessIdentity and len({owner.pid, target[0].pid, os.getpid()}) == 3,
                'foo_accounting_independent_owner')
        nonce = secrets.token_hex(16)

        def snapshot(phase, barrier):
            request = {'schema': SNAPSHOT, 'nonce': nonce, 'phase': phase,
                'continuation_sha256': continuation, 'deployment_sha256': deployment,
                'selected': asdict(target[0]), 'probe_pid': os.getpid(), 'through_ns': barrier}
            raw_request = wire(request)
            operation = sha256(raw_request).hexdigest()
            started = monotonic()
            try:
                require(witness() == owner and protected_record(enrollment_path) == row,
                        'foo_accounting_owner_changed')
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                    connection.connect(str(endpoint.path))
                    _peer_equals(connection, endpoint.uid, owner.pid)
                    connection.sendall(raw_request)
                    connection.shutdown(socket.SHUT_WR)
                    raw = _read_accounting_reply(connection, limit=8192, started=started,
                                                  operation=operation)
                observed_at = monotonic_ns()
                value = decode(raw, limit=8192)
                require(type(value) is dict and set(value) == {'schema', 'request_sha256', 'owner', 'selected', 'probe', 'probe_pid',
                    'coverage', 'epoch', 'sequence', 'coverage_start_ns', 'covered_through_ns',
                    'native_startup_sha256', 'probe_startup_sha256',
                    'lost_events', 'model_calls', 'live_effects', 'pending_model_calls', 'pending_live_effects'}
                    and raw == wire(value) and value['schema'] == request['schema']
                    and value['request_sha256'] == digest(request) and value['owner'] == asdict(owner)
                    and type(value['probe']) is dict and set(value['probe']) == {'pid', 'invocation'}
                    and ControlProcessIdentity(**value['probe']).pid == os.getpid()
                    and ControlProcessIdentity(**value['probe']).invocation != target[0].invocation
                    and value['probe_pid'] == os.getpid() and value['selected'] == asdict(target[0]) and value['coverage'] == row['coverage'],
                    'foo_accounting_snapshot')
                pinned_sha(value['epoch'])
                pinned_sha(value['native_startup_sha256'])
                pinned_sha(value['probe_startup_sha256'])
                numbers = ('sequence', 'coverage_start_ns', 'covered_through_ns', 'lost_events', 'model_calls',
                           'live_effects', 'pending_model_calls', 'pending_live_effects')
                require(all(type(value[k]) is int and value[k] >= 0 for k in numbers)
                        and value['coverage_start_ns'] <= barrier <= value['covered_through_ns'] <= observed_at
                        and value['lost_events'] == value['pending_model_calls'] == value['pending_live_effects'] == 0
                        and value['native_startup_sha256'] != value['probe_startup_sha256']
                        and witness() == owner, 'foo_accounting_coverage')
            except _AccountingReplyFailure:
                raise
            except Hold as exc:
                reason = str(exc)
                if reason in {'invalid_json', 'input_size', 'object_required', 'duplicate_json_key', 'nonfinite_json'}:
                    outcome, reason = 'invalid_response', 'response_encoding'
                else:
                    outcome, reason = 'hold', held_read_refusal_reason(reason)
                held_read_diagnostic('probe', outcome, reason, started, operation=operation, error=exc)
                raise
            except OSError as exc:
                outcome, reason = ('timeout', 'reader_timeout') if isinstance(exc, socket.timeout) else (
                    'unavailable', 'reader_unavailable')
                held_read_diagnostic('probe', outcome, reason, started, operation=operation, error=exc)
                raise
            else:
                held_read_diagnostic('probe', 'authenticated', 'response_verified', started,
                                     operation=operation)
                return value

        start = monotonic_ns()
        before = snapshot('before', start)
        selected, observation = sample()
        finish = monotonic_ns()
        after = snapshot('after', finish)
        require(selected == target[0] and live(destination) == target and witness() == owner
                and protected_record(enrollment_path) == row
                and after['epoch'] == before['epoch']
                and after['coverage_start_ns'] == before['coverage_start_ns']
                and after['probe'] == before['probe']
                and after['native_startup_sha256'] == before['native_startup_sha256']
                and after['probe_startup_sha256'] == before['probe_startup_sha256']
                and after['sequence'] > before['sequence']
                and after['covered_through_ns'] >= before['covered_through_ns']
                and after['model_calls'] == before['model_calls']
                and after['live_effects'] == before['live_effects'], 'foo_accounting_discontinuous_or_effect')
        pinned_sha(observation)
        measured = {'enrollment_sha256': pin, 'before': before, 'after': after,
                    'start_ns': start, 'finish_ns': finish, 'observation_sha256': observation}
        result = BoundedReadTrace(observation, continuation, deployment, selected,
            after['model_calls'] - before['model_calls'],
            after['live_effects'] != before['live_effects'], digest(measured))
        if include_coverage:
            # Keep the same measured totals across adjacent held-state
            # brackets. A write between two individually clean reads counts.
            baseline = digest({key: after[key] for key in (
                'owner', 'selected', 'probe_pid', 'epoch', 'coverage_start_ns',
                'probe',
                'native_startup_sha256', 'probe_startup_sha256', 'model_calls', 'live_effects')})
            return result, after['epoch'], baseline, after['model_calls'], after['live_effects']
        return result
    return trace
