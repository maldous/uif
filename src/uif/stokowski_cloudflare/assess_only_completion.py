"""Exact Assess-only Control attestation; never submits a turn or stage transition."""
from dataclasses import asdict, dataclass
from hashlib import sha256
import os
from pathlib import Path
from time import time

from ..effect_authority import AuthorityIdentity, pinned_sha
from ..handoff_store import decode, digest, require, wire
from ..quota_handoff import TOKEN
from .native_composition import _retain_handoff_original


LIMIT = 512 * 1024


def render(raw, original_sha256, lease):
    require(sha256(raw).hexdigest() == original_sha256, 'assess_original_changed')
    result = decode(raw, limit=LIMIT)
    require(type(result) is dict and result.keys() == {
        'schema', 'control_request', 'intent', 'provider_receipt', 'result_text'
    } and result['schema'] == 'uif.assess-only-result/1' and wire(result) == raw,
        'assess_original_shape')
    request = result['control_request']
    require(type(request) is dict and request.keys() == {
        'request_id', 'fence', 'attempt_id', 'claim_request_id', 'grant_sha256',
        'run', 'intent_sha256', 'result_sha256'
    }, 'assess_control_request')
    unsigned = {k: v for k, v in request.items() if k != 'request_id'}
    fence = request['fence']
    scope = fence['scope']
    require(scope['repository_id'] == '1447590493'
            and scope['key']['project_id'] == 'ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0'
            and fence['source']['repository'] == 'maldous/uif'
            and fence['source']['branch'] == 'develop'
            and lease['fence'] == fence
            and request['request_id'] == digest({'schema': 'uif.assess-only-attestation/1', **unsigned}),
            'assess_original_scope')
    intent, receipt, text = result['intent'], result['provider_receipt'], result['result_text']
    require(type(intent) is dict and intent.get('role') == 'assess'
            and type(receipt) is dict and bool(receipt.get('session_id'))
            and receipt == dict(intent, session_id=receipt['session_id'])
            and type(text) is str and bool(text)
            and request['intent_sha256'] == digest(intent)
            and request['result_sha256'] == sha256(text.encode('utf-8')).hexdigest(),
            'assess_original_provider_evidence')
    fact = {'schema': 'uif.assess-only-no-write-completion/1',
            **{key: request[key] for key in ('fence', 'attempt_id', 'run', 'intent_sha256', 'result_sha256')},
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
