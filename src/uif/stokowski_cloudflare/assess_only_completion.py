"""Exact Assess-only Control attestation; never submits a turn or stage transition."""
from dataclasses import asdict, dataclass
from hashlib import sha256
import os
from pathlib import Path
import re
from time import time

from ..effect_authority import AuthorityIdentity, pinned_sha
from ..handoff_store import decode, digest, require, wire
from ..quota_handoff import TOKEN
from ..stokowski_foo_retirement_fence import shared_retirement_fence
from .native_composition import _retain_handoff_original


LIMIT = 512 * 1024


_FAILURE_DISPOSITION = 'provider-terminal-failure'
_FAILURE_SCHEMA = 'uif.assess-only-failed-original/1'
_FAILURE_ATTESTATION = 'uif.assess-only-failure-attestation/1'
_FAILURE_COMPLETION = 'uif.assess-only-no-write-failure-completion/1'


def _validate_failure(intent, failure):
    route = intent.get('selected_route') if type(intent) is dict else None
    require(type(route) is dict and intent.get('role') == 'assess'
            and intent.get('client') == route.get('client') == 'responses'
            and type(failure) is dict and failure.keys() == {
                'provider', 'operation', 'model', 'attempt_key', 'original',
                'http_status', 'response_sha256', 'reason'}
            and failure['provider'] == route.get('provider') == 'openai-responses-capped'
            and failure['operation'] == intent.get('invocation')
            and type(failure['operation']) is str
            and re.fullmatch(r'[A-Za-z0-9_-]{1,240}', failure['operation']) is not None
            and failure['model'] == intent.get('model') == route.get('model')
            and type(failure['model']) is str and 0 < len(failure['model']) <= 256
            and type(failure['http_status']) is int
            and ((failure['reason'] == 'http-error' and 300 <= failure['http_status'] <= 599)
                 or (failure['reason'] in ('provider-failed', 'provider-incomplete')
                     and failure['http_status'] == 200)), 'assess_failure_provider_evidence')
    for key in ('attempt_key', 'original', 'response_sha256'):
        pinned_sha(failure[key])


def render(raw, original_sha256, lease):
    require(sha256(raw).hexdigest() == original_sha256, 'assess_original_changed')
    result = decode(raw, limit=LIMIT)
    require(type(result) is dict and wire(result) == raw, 'assess_original_shape')
    failed = result.get('schema') == _FAILURE_SCHEMA
    fields = {'schema', 'control_request', 'intent'}
    require((failed and result.keys() == fields | {'failure'})
            or (result.get('schema') == 'uif.assess-only-result/1'
                and result.keys() == fields | {'provider_receipt', 'result_text'}),
            'assess_original_shape')
    request = result['control_request']
    completion_fields = ('fence', 'attempt_id', 'run', 'intent_sha256', 'result_sha256')
    if failed:
        completion_fields += ('disposition',)
    require(type(request) is dict and request.keys() == set(completion_fields) | {
        'request_id', 'claim_request_id', 'grant_sha256'
    } and (not failed or request['disposition'] == _FAILURE_DISPOSITION), 'assess_control_request')
    unsigned = {k: v for k, v in request.items() if k != 'request_id'}
    fence = request['fence']
    scope = fence['scope']
    attestation_schema = _FAILURE_ATTESTATION if failed else 'uif.assess-only-attestation/1'
    require(scope['repository_id'] == '1447590493'
            and scope['key']['project_id'] == 'ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0'
            and fence['source']['repository'] == 'maldous/uif'
            and fence['source']['branch'] == 'develop'
            and lease['fence'] == fence
            and request['request_id'] == digest({'schema': attestation_schema, **unsigned}),
            'assess_original_scope')
    intent = result['intent']
    if failed:
        _validate_failure(intent, result['failure'])
        require(request['intent_sha256'] == digest(intent)
                and request['result_sha256'] == digest(result['failure']),
                'assess_failure_provider_evidence')
    else:
        receipt, text = result['provider_receipt'], result['result_text']
        require(type(intent) is dict and intent.get('role') == 'assess'
                and type(receipt) is dict and bool(receipt.get('session_id'))
                and receipt == dict(intent, session_id=receipt['session_id'])
                and type(text) is str and bool(text)
                and request['intent_sha256'] == digest(intent)
                and request['result_sha256'] == sha256(text.encode('utf-8')).hexdigest(),
                'assess_original_provider_evidence')
    fact = {'schema': _FAILURE_COMPLETION if failed else 'uif.assess-only-no-write-completion/1',
            **{key: request[key] for key in completion_fields},
            'report': {'kind': 'suppressed'}}
    return {'schema': 'uif.foo-engineering-settlement-binding/2', 'lease': lease,
            'completion': {'fence': fence, 'accepted': True, 'receipt_sha256': digest(fact)},
            'attestation': request, 'attestation_sha256': digest(request)}


@dataclass(frozen=True)
class RetainedAssessObservation:
    """Supplied by the enrolled Native observer, never decoded from a wake hint."""
    raw: bytes
    original_sha256: str
    lease: dict


_REGISTER = "/v1/completion/assess-only/register"
_ATTEST = "/v1/completion/assess-only/attest"
_READ = "/v1/transition/original"


def bind_control_assess_only(*, root, transport, identity, installation_sha256,
                             observe_native, clock=time):
    """Attest at most once after independent Native observation and receipt readback.

    The caller mounts the enrolled Native observer and exact Control transport.
    The receiver still checks its independently protected pin. No operator
    manifest is created here and a missing protected pin is never circumvented.
    """
    require(isinstance(root, Path) and root.is_absolute() and '..' not in root.parts
            and type(identity) is AuthorityIdentity and callable(transport.request)
            and callable(observe_native) and callable(clock)
            and os.geteuid() == os.getuid() == 983, 'assess_control_binding')
    pinned_sha(installation_sha256)

    def packet_for(attempt_id, claim_request_id):
        require(all(type(value) is str and TOKEN.fullmatch(value)
                    for value in (attempt_id, claim_request_id)), 'assess_control_original')
        evidence = observe_native(attempt_id, claim_request_id)
        if evidence is None:
            return None
        require(type(evidence) is RetainedAssessObservation
                and type(evidence.raw) is bytes and 0 < len(evidence.raw) <= LIMIT
                and type(evidence.lease) is dict
                and set(evidence.lease) == {"fence", "expires_at"}
                and type(evidence.lease["expires_at"]) is int
                and evidence.lease["expires_at"] > clock(),
                'assess_control_observation')
        packet = render(evidence.raw, evidence.original_sha256, evidence.lease)
        a = packet['attestation']
        require((a['attempt_id'],a['claim_request_id']) == (attempt_id,claim_request_id)
                and a['fence']['owner_session'] != identity.session_id, 'assess_control_original')
        return packet

    def process(attempt_id, claim_request_id):
        packet = packet_for(attempt_id, claim_request_id)
        if packet is None:
            return None
        status = transport.request('/v1/status')
        require(type(status) is dict and status.get('role') == 'control'
                and status.get('stopped') is False
                and status.get('coordinator_epoch') == packet['lease']['fence']['coordinator_epoch']
                and status.get('installation_sha256') == status.get('commissioned_sha256') == installation_sha256
                and all(status.get(k) == v for k,v in asdict(identity).items()),
                'assess_control_transport_identity')
        a = packet['attestation']
        select = {'installation_sha256': installation_sha256, 'session_id': identity.session_id,
                  'request_id': a['request_id']}
        expected = {'completion': packet['completion']}
        # Register only after the exact source and Control session are known.
        # The receiver independently verifies the retained Native original;
        # this request cannot prove the result merely by carrying its hash.
        registered = transport.request(_REGISTER, packet)
        require(registered == {'attestation_sha256': packet['attestation_sha256']},
                'assess_control_pin_unverified')
        observed = transport.request(_READ, select, allow_absent=True)
        if observed is not None:
            require(observed == expected, 'assess_control_receipt_changed')
            return expected
        require(packet_for(attempt_id, claim_request_id) == packet,
                'assess_control_native_original_changed')
        reservation = _retain_handoff_original(
            root, a['request_id'] + '.assess-attest', wire(a), 8192)
        if not reservation.created:
            return None
        # Reservation was retained before send. A transport failure is an
        # unresolved original; subsequent processing may only read its receipt.
        result = transport.request(_ATTEST, a)
        require(result == expected, 'assess_control_attestation_changed')
        observed = transport.request(_READ, select, allow_absent=True)
        require(observed == expected, 'assess_control_attestation_unobserved')
        return expected

    return process


def bind_foo_control_assess_only(*, root, identity, installation_sha256, observe_native):
    """Bind directly to the deployed root-peer Control-only receiver socket."""
    from .remote_authority import UnixAuthorityTransport
    return bind_control_assess_only(
        root=root, identity=identity, installation_sha256=installation_sha256,
        observe_native=observe_native,
        transport=UnixAuthorityTransport('/run/uif-local-authority-candidate/control.sock',
                                         peer_uid=0, directory_uid=0),
    )


WAKE_KIND = 'assess-only-retained'
WAKE_LIMIT = 1024


def _wake_packet(release, attempt_id, claim_request_id):
    from ..quota_handoff import token
    return wire({'kind': WAKE_KIND, 'release_sha256': pinned_sha(release),
                 'attempt_id': token(attempt_id), 'claim_request_id': pinned_sha(claim_request_id)})


def bind_assess_control_wake_sender(*, endpoint, release_sha256, timeout=15):
    """Wait for Control to close off-loop; Native must still read the receipt."""
    import socket
    from .ordinary_owner_transport import OwnerEndpoint, _peer_equals
    require(type(endpoint) is OwnerEndpoint and endpoint.uid == 983
            and type(timeout) is int and 1 <= timeout <= 20, 'assess_wake_binding')
    release = pinned_sha(release_sha256)

    def wake(attempt_id, claim_request_id):
        require(os.getuid() == os.geteuid() == 1000, 'assess_wake_native_uid')
        body = _wake_packet(release, attempt_id, claim_request_id)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(timeout)
            client.connect(str(endpoint.path))
            _peer_equals(client, endpoint.uid)
            client.sendall(body)
            client.shutdown(socket.SHUT_WR)
            # Native runs this call off its event loop. EOF is not a receipt;
            # it only avoids racing the exact authoritative completion read.
            require(client.recv(1) == b'', 'assess_wake_unexpected_reply')
    return wake


def bind_assess_control_wake_ingress(*, release_sha256, process, native_pid=None, timeout=3):
    """Consume a bounded original locator only from the enrolled Native UID."""
    import socket
    import struct
    from .ordinary_owner_transport import _peer_equals, _read_deadline
    release = pinned_sha(release_sha256)
    require(callable(process) and type(timeout) is int and 1 <= timeout <= 5,
            'assess_wake_binding')

    def serve(conn):
        with conn:
            require(os.getuid() == os.geteuid() == 983 and conn.family == socket.AF_UNIX
                    and conn.type == socket.SOCK_STREAM, 'assess_wake_control_uid')
            _peer_equals(conn, 1000)
            if native_pid is not None:
                pid = struct.unpack('3i', conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[0]
                require(pid > 0 and pid == native_pid(), 'assess_wake_native_peer')
            body = _read_deadline(conn, timeout, limit=WAKE_LIMIT)
            value = decode(body, limit=WAKE_LIMIT)
            require(type(value) is dict and value.keys() == {
                        'kind', 'release_sha256', 'attempt_id', 'claim_request_id'
                    } and body == _wake_packet(release, value['attempt_id'], value['claim_request_id']),
                    'assess_wake_shape')
            with shared_retirement_fence():
                process(value['attempt_id'], value['claim_request_id'])
    return serve


def bind_foo_assess_control_wake(*, material):
    """Compose the installed Control lane using fixed Foo local identities."""
    import subprocess
    from .assess_native_observer import bind_native_assess_client

    def native_pid():
        output = subprocess.check_output(
            ['/usr/bin/systemctl', 'show', '--property=MainPID', '--value', 'stokowski-foo.service'],
            env={'LC_ALL': 'C'}, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=3)
        return int(output)

    observe = bind_native_assess_client(
        endpoint=Path('/run/uif-1348-7cf1f8ae/native/assess-original-control.sock'),
        caller_uid=material.control_uid, native_pid=native_pid)
    process = bind_foo_control_assess_only(
        root=material.completion_root, identity=material.control_identity,
        installation_sha256=material.installation_sha256, observe_native=observe)
    return bind_assess_control_wake_ingress(release_sha256=material.release_binding_sha256,
                                          process=process, native_pid=native_pid)
