"""Enrolled Control issues one accepted completion from independent retired evidence."""
from dataclasses import asdict
import os
from pathlib import Path
from .effect_authority import AuthorityIdentity,pinned_sha
from .handoff_store import digest,require,wire
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_cloudflare.native_composition import _retain_handoff_original
from .stokowski_control_normal_delivery import NormalDeliveryContinuation
from .stokowski_normal_terminal_completion import validate_normal_terminal_completion,normal_terminal_completion_sha256

def bind_normal_terminal_completion(*,read_continuation,read_terminal,transport,journal_root,
        control_identity,installation_sha256,control_uid):
    return _bind_completion(read_continuation=read_continuation, read_terminal=read_terminal,
        transport=transport, journal_root=journal_root, control_identity=control_identity,
        installation_sha256=installation_sha256, control_uid=control_uid,
        receipt_digest=lambda row, proof: normal_terminal_completion_sha256(
            validate_normal_terminal_completion(row, proof)),
        namespace='normal-terminals', operation_schema='uif.normal-terminal-control-completion/1')


def bind_normal_publication_completion(*, read_continuation, read_publication, transport, journal_root,
                                       control_identity, installation_sha256, control_uid):
    """Select ordinary Git+deployment evidence; never mark Linear Done."""
    from .stokowski_foo_publication_completion import validate_publication_completion

    return _bind_completion(read_continuation=read_continuation, read_terminal=read_publication,
        transport=transport, journal_root=journal_root, control_identity=control_identity,
        installation_sha256=installation_sha256, control_uid=control_uid,
        receipt_digest=lambda row, proof: digest(validate_publication_completion(row, proof)),
        namespace='normal-publications', operation_schema='uif.normal-publication-control-completion/1')


def _bind_completion(*, read_continuation, read_terminal, transport, journal_root,
                     control_identity, installation_sha256, control_uid,
                     receipt_digest, namespace, operation_schema):
    installation=pinned_sha(installation_sha256)
    require(type(control_identity) is AuthorityIdentity and all(callable(x) for x in (read_continuation,read_terminal))
        and callable(getattr(transport,'request',None)),'normal_terminal_control_binding')
    root=Path(journal_root)/namespace
    def issue(hint,expected_terminal_sha256):
        require(os.geteuid()==control_uid and type(hint) is OrdinaryAdmissionCandidate and hint.project=='UIF',
                'normal_terminal_control_owner')
        expected=pinned_sha(expected_terminal_sha256);proof=read_continuation(hint)
        require(type(proof) is NormalDeliveryContinuation and proof.control_identity==control_identity
            and proof.installation_sha256==installation and proof.assignment.scope.key.issue_id==hint.issue_id
            and proof.assignment.scope_sha256==hint.scope_sha256 and proof.claim.project==hint.project
            and proof.claim.attempt_id==dict(proof.stage_attempts)['publish'],'normal_terminal_control_original')
        completion={'fence':asdict(proof.claim.lease.fence),'accepted':True,'receipt_sha256':expected}
        fact={'kind':'completion','completion':completion}
        operation=digest({'schema':operation_schema,'installation_sha256':installation,
            'control':asdict(control_identity),'control_request_id':proof.control_request_id,'fact':fact})
        body={'request_id':operation,'fact':fact};record=wire(body)
        name=operation+'.completion';new=not (root/name).exists()
        if new:
            capture=read_terminal(hint,proof)
            require(receipt_digest(capture,proof)==expected,'normal_terminal_capture_changed')
        reserved=_retain_handoff_original(root,name,record,16384)
        if reserved.created:
            require(new,'normal_terminal_original_disappeared');reply=transport.request('/v1/attest',body)
        else:
            reply=transport.request('/v1/transition/original',{'installation_sha256':installation,
                'session_id':control_identity.session_id,'request_id':operation},allow_absent=True)
        require(reply=={'fact_sha256':digest(fact)},'normal_terminal_attestation_unconfirmed')
        return {'completion':completion}
    return issue
