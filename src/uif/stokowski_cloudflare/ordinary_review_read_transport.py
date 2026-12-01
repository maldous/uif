"""Read exact retained verdicts without granting Control reviewer-directory access."""
from dataclasses import asdict
from hashlib import sha256
import os
import socket

from ..effect_authority import AuthorityIdentity, pinned_sha
from ..handoff_store import decode, require, wire
from ..quota_handoff import token
from .ordinary_owner_transport import OwnerEndpoint, _COMPLETION, _hint, _packet, _peer_equals, _read_deadline, _uid
from .ordinary_review_evidence import AuthenticatedOrdinaryReview
from .ordinary_review_journal import ReviewCustody, _same_realm, observe_review_verdict

_SCHEMA = 'uif.ordinary-review-read/1'
_LIMIT = 8192


def _request(release, signal):
    return wire({'schema': _SCHEMA, 'notice':decode(_packet(_COMPLETION, release, signal),limit=_LIMIT)})


def _reply(request, verdict):
    require(verdict is None or type(verdict) is AuthenticatedOrdinaryReview, 'ordinary_review_read_verdict')
    return wire({'schema':_SCHEMA,'request_sha256':sha256(request).hexdigest(),
                 'verdict':asdict(verdict) if verdict is not None else None})


def bind_reviewer_verdict_read_ingress(*, custody, control_uid, release_sha256, timeout=5):
    """Read only the enrolled reviewer's exact private original under that UID."""
    release = pinned_sha(release_sha256)
    require(type(custody) is ReviewCustody and _uid(control_uid) not in (custody.native_uid,custody.reviewer_uid)
            and type(timeout) is int and 1 <= timeout <= 60, 'ordinary_review_read_binding')

    def serve(connection):
        with connection:
            require(os.geteuid()==custody.reviewer_uid and connection.family==socket.AF_UNIX
                    and connection.type==socket.SOCK_STREAM, 'ordinary_review_read_role')
            _peer_equals(connection, control_uid)
            raw = _read_deadline(connection, timeout)
            request = decode(raw,limit=_LIMIT)
            require(type(request) is dict and request.keys()=={'schema','notice'}
                    and request['schema']==_SCHEMA, 'ordinary_review_read_request')
            signal = _hint(wire(request['notice']), _COMPLETION, release)
            require(raw==_request(release,signal),'ordinary_review_read_request')
            _same_realm(custody,signal)
            connection.sendall(_reply(raw, observe_review_verdict(custody,signal)))

    return serve


def bind_reviewer_verdict_read_client(*, endpoint, reviewer, control_uid, release_sha256, timeout=5):
    """Accept a missing, negative or positive exact verdict only from the enrolled peer."""
    release = pinned_sha(release_sha256)
    require(type(endpoint) is OwnerEndpoint and type(reviewer) is AuthorityIdentity
            and endpoint.uid != _uid(control_uid) and type(timeout) is int and 1 <= timeout <= 60,
            'ordinary_review_read_binding')

    def observe(signal):
        require(os.geteuid()==control_uid,'ordinary_review_read_role')
        sent = _request(release,signal)
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as connection:
            connection.settimeout(timeout)
            connection.connect(str(endpoint.path))
            _peer_equals(connection,endpoint.uid)
            connection.sendall(sent)
            connection.shutdown(socket.SHUT_WR)
            raw = _read_deadline(connection,timeout)
        result = decode(raw,limit=_LIMIT)
        require(type(result) is dict and result.keys()=={'schema','request_sha256','verdict'}
                and result['request_sha256']==sha256(sent).hexdigest(), 'ordinary_review_read_reply')
        fields = result['verdict']
        verdict = None
        if fields is not None:
            require(type(fields) is dict and fields.keys()=={
                'reviewer','signal','native_original_id','intent_sha256','result_sha256',
                'report_sha256','accepted'} and fields['reviewer']==asdict(reviewer)
                and fields['signal']==asdict(signal) and type(fields['accepted']) is bool,
                'ordinary_review_read_verdict')
            verdict = AuthenticatedOrdinaryReview(reviewer, signal, token(fields['native_original_id']),
                pinned_sha(fields['intent_sha256']), pinned_sha(fields['result_sha256']),
                pinned_sha(fields['report_sha256']),fields['accepted'])
        require(raw==_reply(sent,verdict),'ordinary_review_read_reply')
        return verdict

    return observe
