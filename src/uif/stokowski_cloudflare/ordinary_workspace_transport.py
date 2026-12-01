"""Bounded read-only native placement observation for the enrolled Control peer."""
import os
from hashlib import sha256
import socket

from ..effect_authority import pinned_sha
from ..handoff_store import decode, digest, require, wire
from .launcher import OrdinaryAdmissionCandidate
from .ordinary_admission_reconcile import WorkspaceAbsent
from .ordinary_owner_transport import OwnerEndpoint, _ADMISSION, _hint, _packet, _peer_equals, _read_deadline, _uid
from .ordinary_provisioning_caller import ReviewedOrdinaryWorkspace

_SCHEMA = 'uif.ordinary-workspace-observation/1'
_LIMIT = 8192


def _request(release, hint, pin):
    return wire({'schema': _SCHEMA,
                 'hint': decode(_packet(_ADMISSION, release, hint), limit=_LIMIT),
                 'workspace_sha256': pinned_sha(pin)})


def _response(request, hint, pin, observed):
    body = {'schema': _SCHEMA, 'request_sha256': sha256(request).hexdigest()}
    if observed is None:
        body.update(kind='unresolved')
    elif type(observed) is WorkspaceAbsent:
        require(observed == WorkspaceAbsent(hint, pin), 'ordinary_workspace_transport_scope')
        body.update(kind='absent')
    else:
        require(type(observed) is dict and observed.keys() == {'workspace', 'workspace_receipt_sha256'}
                and type(observed['workspace']) is dict and
                digest(observed['workspace']) == pinned_sha(observed['workspace_receipt_sha256']),
                'ordinary_workspace_transport_receipt')
        body.update(kind='retained', receipt=observed)
    raw = wire(body)
    require(len(raw) <= _LIMIT, 'ordinary_workspace_transport_size')
    return raw


def _validated_review(hint, reviewed):
    require(type(hint) is OrdinaryAdmissionCandidate and type(reviewed) is ReviewedOrdinaryWorkspace,
            'ordinary_workspace_transport_scope')
    plan = reviewed.plan
    require((plan.project, plan.attempt.scope.key.issue_id, plan.attempt.scope_sha256) ==
            (hint.project, hint.issue_id, hint.scope_sha256) and
            digest(reviewed.preimage()) == reviewed.approved_workspace_sha256,
            'ordinary_workspace_transport_scope')
    return reviewed.approved_workspace_sha256


def bind_native_workspace_read_client(*, endpoint, control_uid, release_sha256, timeout=5):
    """Return the Control-side observer; only the enrolled native peer supplies a result."""
    release = pinned_sha(release_sha256)
    require(type(endpoint) is OwnerEndpoint and endpoint.uid != _uid(control_uid)
            and type(timeout) is int and 1 <= timeout <= 60, 'ordinary_workspace_transport_binding')

    def observe(hint, reviewed):
        require(os.geteuid() == control_uid, 'ordinary_workspace_transport_role')
        pin = _validated_review(hint, reviewed)
        request = _request(release, hint, pin)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(str(endpoint.path))
            _peer_equals(sock, endpoint.uid)
            sock.sendall(request)
            sock.shutdown(socket.SHUT_WR)
            raw = _read_deadline(sock, timeout)
        body = decode(raw, limit=_LIMIT)
        require(type(body) is dict and body.get('request_sha256') == sha256(request).hexdigest(),
                'ordinary_workspace_transport_scope')
        kind = body.get('kind')
        require(kind in ('unresolved','absent','retained'), 'ordinary_workspace_transport_disposition')
        observed = (None if kind == 'unresolved' else WorkspaceAbsent(hint, pin) if
                    kind == 'absent' else body.get('receipt'))
        require((kind != 'retained' or type(observed) is dict) and
                raw == _response(request, hint, pin, observed), 'ordinary_workspace_transport_receipt')
        return observed

    return observe


def bind_native_workspace_read_ingress(*, native_uid, control_uid, release_sha256,
                                        resolve_reviewed, observe_native, evidence_ingress=None, timeout=5):
    """Read through the native custodian's exact resolver and original observer."""
    release = pinned_sha(release_sha256)
    require(_uid(native_uid) != _uid(control_uid) and callable(resolve_reviewed)
            and callable(observe_native) and (evidence_ingress is None or callable(evidence_ingress))
            and type(timeout) is int and 1 <= timeout <= 60,
            'ordinary_workspace_transport_binding')

    def serve(sock):
        with sock:
            require(os.geteuid() == native_uid and sock.family == socket.AF_UNIX
                    and sock.type == socket.SOCK_STREAM, 'ordinary_workspace_transport_role')
            _peer_equals(sock, control_uid)
            raw = _read_deadline(sock, timeout)
            record = decode(raw, limit=_LIMIT)
            if evidence_ingress is not None and evidence_ingress(sock, raw, record):
                return
            require(type(record) is dict and record.keys() == {'schema','hint','workspace_sha256'}
                    and record['schema'] == _SCHEMA, 'ordinary_workspace_transport_request')
            hint = _hint(wire(record['hint']), _ADMISSION, release)
            pin = _validated_review(hint, resolve_reviewed(hint))
            require(raw == _request(release, hint, pin), 'ordinary_workspace_transport_scope')
            sock.sendall(_response(raw, hint, pin, observe_native(hint, expected_workspace_sha256=pin)))

    return serve


def bind_evidenced_native_workspace_read(*, native_uid, control_uid, release_sha256,
                                         evidence, journal_root, workspace_roots, evidence_ingress=None,
                                         timeout=5):
    """Compose the enrolled native read-only mount without exposing a writer."""
    from .ordinary_admission_evidence import OrdinaryAdmissionEvidence
    from .ordinary_owner_runtime import bind_evidenced_workspace_observer

    require(type(evidence) is OrdinaryAdmissionEvidence, 'ordinary_workspace_transport_binding')
    roots = dict(workspace_roots)
    observe = bind_evidenced_workspace_observer(evidence=evidence, root=journal_root,
                                               workspace_roots=roots, classify_absence=True)
    return bind_native_workspace_read_ingress(native_uid=native_uid, control_uid=control_uid,
        release_sha256=release_sha256, timeout=timeout, observe_native=observe,
        resolve_reviewed=lambda hint: evidence.workspace_for_mount(hint, roots),
        evidence_ingress=evidence_ingress)
