"""Read a retained Assess original through the exact enrolled Native owner."""
from base64 import b64decode, b64encode
from dataclasses import asdict
from hashlib import sha256
import os
from pathlib import Path
import socket
import struct
from time import time

from ..effect_authority import pinned_sha
from ..handoff_store import decode, require, wire
from ..quota_handoff import token
from .assess_only_completion import LIMIT, RetainedAssessObservation, render
from .native_composition import _handoff_directory, _retained_handoff_bytes
from .ordinary_owner_transport import _read_deadline
from .shared_admission import NativeClaim

_UIF_WORKSPACES = Path('/var/lib/uif-stokowski/native-core-workspaces/uif')
_SCHEMA = 'uif.native-retained-assess-read/1'
_REQUEST_LIMIT = 4096
_RESPONSE_LIMIT = 4 * ((LIMIT + 2) // 3) + 16 * 1024


def bind_native_assess_original(*, composition, publication, resolve_issue, clock=time):
    """Resolve the object via trusted live Native state, never a request path."""
    require(callable(resolve_issue) and callable(publication.scope) and callable(clock), 'native_assess_reader_binding')

    def observe(attempt_id, claim_request_id):
        token(attempt_id)
        pinned_sha(claim_request_id)
        current = composition.remote.read_claim('UIF', attempt_id, True)
        if current is None:
            return None
        require(type(current) is NativeClaim and current.project == 'UIF'
                and current.attempt_id == attempt_id and current.lease.expires_at > clock(),
                'native_assess_current_claim')
        fence = current.lease.fence
        issue_id = fence.scope.key.issue_id
        resolved = resolve_issue(issue_id)
        if resolved is None:
            return None
        owner, issue = resolved
        require(owner.project_name == 'UIF' and issue.id == issue_id,
                'native_assess_issue_scope')
        # The protected assignment reader takes the current issue scope digest.
        scope_sha = pinned_sha(publication.scope(issue))
        grant = composition.assignment('UIF', issue_id, scope_sha)
        selected = composition.assess_only_admission('UIF', issue_id, scope_sha)
        require(grant is not None and grant.scope == fence.scope and grant.source == fence.source
                and grant.attempts == (attempt_id,) and selected is not None
                and selected.get('attempt') == attempt_id
                and grant.claim(composition.remote.identity).request_id == claim_request_id
                and composition.current_no_write(current) is True, 'native_assess_claim_binding')
        workspace = composition.verify_workspace(owner, issue, grant)
        require(isinstance(workspace, Path) and workspace == _UIF_WORKSPACES / issue.identifier
                and workspace.parent == _UIF_WORKSPACES, 'native_assess_workspace_binding')
        with _handoff_directory(workspace / '.git/uif-original-effects') as fd:
            raw = _retained_handoff_bytes(fd, claim_request_id + '.assess-only-result', LIMIT)
        lease = asdict(current.lease)
        raw_sha = sha256(raw).hexdigest()
        packet = render(raw, raw_sha, lease)
        attestation = packet['attestation']
        require(attestation['attempt_id'] == attempt_id
                and attestation['claim_request_id'] == claim_request_id
                and attestation['grant_sha256'] == grant.expected_grant_sha256
                and composition.verify_workspace(owner, issue, grant) == workspace
                and composition.remote.read_claim('UIF', attempt_id, True) == current
                and composition.current_no_write(current) is True
                and current.lease.expires_at > clock(), 'native_assess_original_changed')
        return RetainedAssessObservation(raw, raw_sha, lease)

    return observe


def _request(attempt_id, claim_request_id):
    token(attempt_id)
    pinned_sha(claim_request_id)
    return wire({'schema': _SCHEMA, 'attempt_id': attempt_id,
                 'claim_request_id': claim_request_id})


def _peer(sock, uid, current_pid):
    pid, peer_uid, _ = struct.unpack('iII', sock.getsockopt(
        socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('iII')))
    require(pid > 0 and peer_uid == uid and pid == current_pid(), 'native_assess_observer_peer')
    return pid


def bind_native_assess_ingress(*, caller_uid, caller_pid, endpoint, observe, timeout=5):
    """Serve one original to a specific enrolled process over its fixed inlet."""
    require(caller_uid in (0, 983) and callable(caller_pid) and callable(observe)
            and isinstance(endpoint, Path) and endpoint.is_absolute()
            and type(timeout) is int and 1 <= timeout <= 10, 'native_assess_observer_binding')

    def serve(sock):
        with sock:
            require(os.geteuid() == 1000 and sock.family == socket.AF_UNIX
                    and sock.type == socket.SOCK_STREAM and sock.getsockname() == str(endpoint),
                    'native_assess_observer_binding')
            pid = _peer(sock, caller_uid, caller_pid)
            raw = _read_deadline(sock, timeout, limit=_REQUEST_LIMIT)
            row = decode(raw, limit=_REQUEST_LIMIT)
            require(type(row) is dict and set(row) == {'schema', 'attempt_id', 'claim_request_id'}
                    and raw == _request(row['attempt_id'], row['claim_request_id']),
                    'native_assess_observer_request')
            evidence = observe(row['attempt_id'], row['claim_request_id'])
            observed = None
            if evidence is not None:
                require(type(evidence) is RetainedAssessObservation and 0 < len(evidence.raw) <= LIMIT,
                        'native_assess_observer_result')
                observed = {'raw_b64': b64encode(evidence.raw).decode('ascii'),
                            'original_sha256': evidence.original_sha256, 'lease': evidence.lease}
            result = wire({'schema': _SCHEMA, 'request_sha256': sha256(raw).hexdigest(),
                           'observation': observed})
            require(len(result) <= _RESPONSE_LIMIT and pid == caller_pid(),
                    'native_assess_observer_result')
            sock.sendall(result)

    return serve


def bind_native_assess_client(*, endpoint, caller_uid, native_pid, timeout=5):
    """Authenticate Native, then return exact bytes and the live scoped lease."""
    require(caller_uid in (0, 983) and callable(native_pid)
            and isinstance(endpoint, Path) and endpoint.is_absolute()
            and type(timeout) is int and 1 <= timeout <= 10, 'native_assess_observer_binding')

    def observe(attempt_id, claim_request_id):
        require(os.geteuid() == caller_uid, 'native_assess_observer_role')
        request = _request(attempt_id, claim_request_id)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(str(endpoint))
            pid = _peer(sock, 1000, native_pid)
            sock.sendall(request)
            sock.shutdown(socket.SHUT_WR)
            raw = _read_deadline(sock, timeout, limit=_RESPONSE_LIMIT)
        data = decode(raw, limit=_RESPONSE_LIMIT)
        require(type(data) is dict and set(data) == {'schema', 'request_sha256', 'observation'}
                and data['schema'] == _SCHEMA and raw == wire(data)
                and data['request_sha256'] == sha256(request).hexdigest()
                and pid == native_pid(), 'native_assess_observer_reply')
        row = data['observation']
        if row is None:
            return None
        require(type(row) is dict and set(row) == {'raw_b64', 'original_sha256', 'lease'},
                'native_assess_observer_reply')
        original = b64decode(row['raw_b64'], validate=True)
        packet = render(original, row['original_sha256'], row['lease'])
        require((packet['attestation']['attempt_id'], packet['attestation']['claim_request_id'])
                == (attempt_id, claim_request_id), 'native_assess_observer_reply')
        return RetainedAssessObservation(original, row['original_sha256'], row['lease'])

    return observe
