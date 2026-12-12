"""Read-only, credential-bound Native install observations; never issue authority."""
import asyncio
from dataclasses import asdict, replace
import os
import secrets
import socket

from .effect_authority import pinned_sha
from .handoff_store import decode, digest, require, wire
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint, _read_deadline
from .stokowski_cloudflare.remote_authority import _native_claim
from .stokowski_cloudflare.shared_admission import NativeClaim
from .stokowski_control_normal_delivery import NormalDeliveryContinuation
from .stokowski_foo_admission_publication_transport import bind_control_systemd_identity
from .stokowski_foo_independent_probe_owner import ProbeOriginalLocator
from .stokowski_foo_install_notice import (
    FooInstallNotice, _exact, _peer, bind_install_notice_owner_reader,
)
from .stokowski_normal_delivery_native import current_verified_delivery
from .stokowski_normal_delivery_transport import continuation_document, parse_continuation
from .stokowski_normal_terminal_completion import continuation_fingerprint

SCHEMA = 'uif.foo-install-attestation/1'
LIMIT = 65536


def _locator(proof, operation):
    require(type(proof) is NormalDeliveryContinuation and proof.claim.project == 'UIF'
            and proof.claim.attempt_id == dict(proof.stage_attempts).get('publish')
            and proof.claim.lease.fence.scope == proof.assignment.scope,
            'foo_install_attestation_proof')
    return ProbeOriginalLocator(operation, continuation_fingerprint(proof))


def _query(config, proof, operation, role, action):
    locator = _locator(proof, operation)
    b = proof.candidate.binding
    return {'schema': SCHEMA, 'installation_sha256': pinned_sha(config.installation_sha256),
            'role': role, 'action': action, 'challenge': secrets.token_hex(32),
            'locator': asdict(locator), 'current': asdict(OrdinaryAdmissionCandidate(
                'UIF', b.issue_id, b.scope_sha256)), 'claim': asdict(proof.claim)}


def _parse(raw, record, installation):
    require(type(record) is dict and set(record) == {'schema', 'installation_sha256', 'role',
            'action', 'challenge', 'locator', 'current', 'claim'} and record['schema'] == SCHEMA
            and record['installation_sha256'] == installation
            and record['role'] in ('installer', 'probe')
            and record['action'] in ('claim', 'current', 'canonical', 'ready')
            and raw == wire(record), 'foo_install_attestation_request')
    pinned_sha(record['challenge'])
    locator = ProbeOriginalLocator(**record['locator'])
    hint = OrdinaryAdmissionCandidate(**record['current'])
    expected = _native_claim(record['claim'])
    require(hint.project == expected.project == 'UIF'
            and expected.lease.fence.scope.key.issue_id == hint.issue_id,
            'foo_install_attestation_scope')
    return locator, hint, expected


def _live(composition, hint, expected):
    remote = composition.remote
    claim = remote.read_claim(hint.project, hint.issue_id, False)
    require(type(claim) is NativeClaim and claim.project == expected.project == hint.project
            and claim.attempt_id == expected.attempt_id
            and claim.lease.fence == expected.lease.fence
            and remote.verify_claim(remote.identity, claim) is True
            and claim.lease.expires_at > remote.clock().timestamp(),
            'foo_install_attestation_claim')
    return claim


def _ready(owner, proof):
    """Observe the pre-seal returned worker or the same paused restored attempt."""
    b = proof.candidate.binding
    attempt = owner.running.get(b.issue_id)
    record = getattr(attempt, 'settlement_record', None)
    if (owner.project_name != 'UIF' or attempt is None or attempt.status != 'settling'
            or attempt.state_name != 'publish' or b.issue_id not in owner.claimed
            or b.issue_id in owner._pending_gates or type(record) is not dict
            or (record.get('issue_id'), record.get('scope_sha256'), record.get('run'))
                != (b.issue_id, b.scope_sha256, b.run)
            or record.get('kind') != 'worker' or record.get('event') != 'complete'
            or record.get('phase') != 'transition' or record.get('attempted')
            or 'native_terminal_original' in record
            or (owner._issue_current_state.get(b.issue_id), owner._issue_state_runs.get(b.issue_id))
                != ('publish', b.run)):
        return False
    task = owner._tasks.get(b.issue_id)
    if task is not None:
        return (task.done() and not task.cancelled() and task.exception() is None
                and all(t.done() for t in owner._tasks.values()))
    # Restoration retains the same settlement while paused, without a worker.
    return (owner.pool is not None and owner.pool.is_paused('UIF') is True
            and not owner._slot_held and owner.pool.snapshot()['global_running'] == 0)


def bind_install_attestation_ingress(*, config, composition, publication, native_unit,
                                    installer_unit, probe_unit):
    require(len({native_unit, installer_unit, probe_unit}) == 3,
            'foo_install_attestation_roles')
    native = bind_control_systemd_identity(native_unit)
    callers = {role: bind_control_systemd_identity(unit) for role, unit in
               (('installer', installer_unit), ('probe', probe_unit))}
    uid = config.native_workspace_endpoint.uid

    def owner_for(hint):
        return composition.ordinary_native_broker()._owner(hint.project)

    reader = bind_install_notice_owner_reader(composition=composition, publication=publication,
                                              owner_for=owner_for)

    async def capture(request, locator, hint, expected, owner, loop):
        require(asyncio.get_running_loop() is loop and owner_for(hint) == (owner, loop),
                'foo_install_attestation_owner')
        before = await asyncio.to_thread(_live, composition, hint, expected)
        pair = await asyncio.to_thread(current_verified_delivery, composition, hint.issue_id)
        require(pair is not None, 'foo_install_attestation_not_restored')
        proof = replace(pair[0], claim=pair[1])
        require(_locator(proof, locator.operation) == locator
                and proof.installation_sha256 == config.installation_sha256
                and proof.claim.lease.fence == expected.lease.fence
                and proof.claim.attempt_id == expected.attempt_id
                and proof.candidate.binding.scope_sha256 == hint.scope_sha256,
                'foo_install_attestation_original')
        action = request['action']
        if action == 'canonical':
            original = await reader(hint)
            _exact(FooInstallNotice(locator, hint), original)
            require(original[0] == proof, 'foo_install_attestation_changed')
            value = original[2]
        elif action == 'ready':
            value = _ready(owner, proof)
        else:
            value = continuation_document(proof)
        require(await asyncio.to_thread(_live, composition, hint, expected) == before
                and owner_for(hint) == (owner, loop), 'foo_install_attestation_changed')
        return value

    def receive(peer, raw, record):
        if type(record) is not dict or record.get('schema') != SCHEMA:
            return False
        with peer:
            locator, hint, expected = _parse(raw, record, config.installation_sha256)
            selected = native()
            require(uid > 0 and os.getresuid() == (uid,)*3 and selected.pid == os.getpid()
                    and peer.family == socket.AF_UNIX and peer.type == socket.SOCK_STREAM,
                    'foo_install_attestation_native')
            observe = callers[record['role']]
            caller = _peer(peer, 0, observe)
            before = _live(composition, hint, expected)
            if record['action'] == 'claim':
                value = asdict(before)  # No Control continuation is needed here.
            else:
                owner, loop = owner_for(hint)
                require(loop.is_running() and not loop.is_closed(), 'foo_install_attestation_loop')
                try:
                    running = asyncio.get_running_loop()
                except RuntimeError:
                    running = None
                require(loop is not running, 'foo_install_attestation_loop')
                pending = asyncio.run_coroutine_threadsafe(
                    capture(record, locator, hint, expected, owner, loop), loop)
                try:
                    value = pending.result(timeout=10)
                except TimeoutError:
                    pending.cancel()
                    raise
            require(_live(composition, hint, expected) == before and native() == selected
                    and _peer(peer, 0, observe) == caller, 'foo_install_attestation_changed')
            response = wire({'schema': SCHEMA, 'request_sha256': digest(record), 'value': value})
            require(len(response) <= LIMIT, 'foo_install_attestation_size')
            peer.settimeout(2)
            peer.sendall(response)
        return True
    return receive


def bind_foo_install_attestation(*, config, proof, operation, native_unit, caller_unit, role):
    """Caller supplies an independently protected proof, never client-proposed rights."""
    locator = _locator(proof, operation)
    endpoint = config.native_workspace_endpoint
    require(role in ('installer', 'probe') and native_unit != caller_unit
            and type(endpoint) is OwnerEndpoint and endpoint.uid > 0
            and proof.installation_sha256 == config.installation_sha256,
            'foo_install_attestation_binding')
    native = bind_control_systemd_identity(native_unit)
    caller = bind_control_systemd_identity(caller_unit)

    def exchange(action):
        principal = caller()
        require(os.getresuid() == (0,)*3 and principal.pid == os.getpid(),
                'foo_install_attestation_caller')
        request = _query(config, proof, operation, role, action)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
            peer.settimeout(12)
            peer.connect(str(endpoint.path))
            identity = _peer(peer, endpoint.uid, native)
            peer.sendall(wire(request))
            peer.shutdown(socket.SHUT_WR)
            raw = _read_deadline(peer, 12, limit=LIMIT)
            require(_peer(peer, endpoint.uid, native) == identity and caller() == principal,
                    'foo_install_attestation_changed')
        row = decode(raw, limit=LIMIT)
        require(type(row) is dict and set(row) == {'schema', 'request_sha256', 'value'}
                and row['schema'] == SCHEMA and row['request_sha256'] == digest(request)
                and raw == wire(row), 'foo_install_attestation_reply')
        return row['value']

    class Attestation:
        canonical_sha256 = None
        def claim(self, supplied):
            require(supplied == proof, 'foo_install_attestation_proof')
            claim = _native_claim(exchange('claim'))
            require(claim.project == proof.claim.project and claim.attempt_id == proof.claim.attempt_id
                    and claim.lease.fence == proof.claim.lease.fence,
                    'foo_install_attestation_claim')
            return claim

        def canonical(self, supplied, selected_operation):
            require(supplied == proof and selected_operation == operation,
                    'foo_install_attestation_original')
            self.claim(proof)
            value = exchange('canonical')
            _exact(FooInstallNotice(locator, OrdinaryAdmissionCandidate('UIF',
                proof.candidate.binding.issue_id, proof.candidate.binding.scope_sha256)),
                (proof, operation, value))
            self.claim(proof)
            from .stokowski_foo_normal_install_handoff import _canonical
            pin = digest(_canonical(proof, value))
            require(self.canonical_sha256 in (None, pin), 'foo_install_attestation_canonical')
            self.canonical_sha256 = pin
            return value

        def current(self, selected):
            from .stokowski_foo_normal_install_handoff import Locator
            if type(selected) is Locator:
                # The installer supplies its full canonical locator. The
                # protected input survives a restart before Control reopens.
                # Observe the real live claim even in this interval. Restoration
                # still has to verify Control, the checkpoint and live map.
                require(self.canonical_sha256 is not None and selected == Locator(
                    operation, locator.continuation_sha256, self.canonical_sha256),
                    'foo_install_attestation_locator')
                return replace(proof, claim=self.claim(proof))
            require(selected == locator, 'foo_install_attestation_locator')
            self.claim(proof)
            current = parse_continuation(exchange('current'))
            require(replace(current, claim=proof.claim) == proof,
                    'foo_install_attestation_changed')
            require(self.claim(proof) == current.claim, 'foo_install_attestation_changed')
            return current

        async def ready(self, selected, supplied):
            require(selected == locator and supplied == proof, 'foo_install_attestation_locator')
            value = await asyncio.to_thread(exchange, 'ready')
            require(type(value) is bool, 'foo_install_attestation_readiness')
            return value

    return Attestation()
