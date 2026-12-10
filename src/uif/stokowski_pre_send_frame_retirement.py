"""Retire a proven pre-send Core initialization, without claiming model delivery."""
import asyncio,base64,hashlib,json,os
from dataclasses import asdict
from pathlib import Path
from .effect_authority import Completion,ReleaseRequest,pinned_sha
from .handoff_store import decode,digest,require,wire
from .shared_issue_coordinator import _fence
from .stokowski_cloudflare.remote_authority import _lease
from .stokowski_cloudflare.native_composition import _retain_handoff_original
from .stokowski_author_terminal_proof import _read_original
SUFFIX='.pre-send-frame-retirement'
FIELD='native_pre_send_frame_retirement'

def read_frame(publication,workspace):
    fd=publication._open_scoped_directory(workspace,('.stokowski',))
    try:
        return publication._read_regular_bytes('settlement.json',max_bytes=256*1024,dir_fd=fd)
    finally:os.close(fd)

def validate_pre_send_frame(raw,admission,final_lease,material,technical_bytes):
    require(hashlib.sha256(technical_bytes).hexdigest()==material['before_author_evidence_sha256'],
        'pre_send_frame_technical_pin')
    technical=decode(technical_bytes,limit=1024*1024);record=decode(raw,limit=256*1024)
    grant=admission.assignment;fence=final_lease.fence
    require(technical['schema']=='uif.technical-pre-provider-worker-failure/1'
        and admission.project=='UIF' and technical['issue_id']==grant.scope.key.issue_id
        and technical['generic_core_settlement_preserved'] is True
        and technical['generic_core_settlement_sha256']==hashlib.sha256(raw).hexdigest()
        and technical['marker_sha256']==material['admission_original_sha256']
        and technical['fence_sha256']==digest(asdict(fence))
        and technical['generation']==fence.generation
        and technical['control_flow']['observed_invocation_sender_invoke_not_entered'] is True
        and technical['control_flow']['native_save_not_reached_after_guard_exception'] is True,
        'pre_send_frame_technical_binding')
    expected={'attempt_id':grant.attempts[0],'scope_sha256':grant.scope_sha256,
        'workspace_sha256':admission.placement_sha256}
    require(record.get('scoped_author_original')==expected and record.get('scoped_author_delivery') is True
        and record.get('issue_id')==grant.scope.key.issue_id and record.get('identifier')==admission.issue_identifier
        and record.get('scope_sha256')==grant.scope_sha256 and record.get('state')=='investigate'
        and record.get('kind')=='worker' and record.get('phase')=='transition'
        and record.get('original_status')=='pending' and type(record.get('run')) is int and record['run']>0
        and record.get('attempt') in (None,0) and record.get('report_posted') is False
        and record.get('result_text')=='' and all(record.get(k) is None for k in (
            'event','target','report','publication_event','assessed_input','session_id'))
        and not any(k in record for k in ('provider_intent','provider_receipt','attempted','expected_report_body',
            'post_disposition','publication_receipt','native_terminal_original','native_terminal_receipt'))
        and type(record.get('metrics')) is dict and all(v==0 for v in record['metrics'].values()),
        'pre_send_frame_not_initialization')
    require(material['schema']=='uif.claimed-author-stopped-completion/1'
        and material['disposition']=='stopped-before-author'
        and material['fence']==asdict(fence) and material['attempt_id']==grant.attempts[0]
        and fence.scope==grant.scope and fence.source==grant.source,
        'pre_send_frame_original_binding')
    return record

def _fingerprint(admission):
    return digest({'project':admission.project,'identifier':admission.issue_identifier,
        'assignment':asdict(admission.assignment),'workspace':str(admission.workspace),
        'directory':list(admission.workspace_directory),'paths':list(admission.approved_paths),
        'placement_sha256':admission.placement_sha256})

def _parse_admission(row):
    from .effect_authority import SourcePin
    from .stokowski_cloudflare.ordinary_control_inputs import _scope
    from .stokowski_cloudflare.remote_authority import NativeAssignment
    from .stokowski_writable_native_admission import WritableNativeAuthorAdmission
    value=dict(row);a=dict(value['assignment'])
    a.update(scope=_scope(a['scope']),source=SourcePin(**a['source']),attempts=tuple(a['attempts']))
    if a.get('previous') is not None:a['previous']=_lease(a['previous'])
    value.update(assignment=NativeAssignment(**a),workspace=Path(value['workspace']),
        workspace_directory=tuple(value['workspace_directory']),approved_paths=tuple(value['approved_paths']))
    return WritableNativeAuthorAdmission(**value)

def _registered(remote,lease,material,installation):
    from .effect_authority import ReleaseReceipt,transition_request_sha256
    completion=Completion(lease.fence,False,digest(material))
    value=remote.transport.request('/v1/completion/read',{'current':asdict(lease)},allow_absent=True)
    if value is None:return None
    require(value==asdict(completion),'pre_send_frame_completion_unverified')
    request=ReleaseRequest(remote.identity,completion,digest({'release':asdict(completion)}))
    receipt=remote.observe_release_in_realm(request,installation)
    if receipt is None:return None
    require(type(receipt) is ReleaseReceipt and receipt.completion==completion
        and (receipt.request_kind,receipt.request_id,receipt.request_sha256)
            ==(request.kind,request.request_id,transition_request_sha256(request)),
        'pre_send_frame_release_unverified')
    return completion,receipt

def _archive(workspace,directory,key):
    raw=_read_original(workspace,directory,pinned_sha(key)+SUFFIX)
    value=decode(raw,limit=512*1024)
    require(wire(value)==raw and value.get('schema')=='uif.native-pre-send-frame-retirement/1',
        'pre_send_frame_archive_changed')
    return raw,value

def _verify_archive(workspace,directory,key,remote,installation):
    raw,value=_archive(workspace,directory,key)
    require(set(value)=={'schema','installation_sha256','admission','lease','material','technical_base64',
        'original_base64','original_sha256','completion','release'}
        and value['installation_sha256']==pinned_sha(installation),'pre_send_frame_archive_scope')
    admission=_parse_admission(value['admission']);lease=_lease(value['lease']);material=value['material']
    original=base64.b64decode(value['original_base64'],validate=True)
    technical=base64.b64decode(value['technical_base64'],validate=True)
    require(admission.workspace==workspace and admission.workspace_directory==directory
        and admission.assignment.claim(remote.identity).request_id==key
        and material['claim_request_id']==key and lease.fence.owner_session==remote.identity.session_id
        and hashlib.sha256(original).hexdigest()==value['original_sha256'],'pre_send_frame_archive_binding')
    record=validate_pre_send_frame(original,admission,lease,material,technical)
    marker=_read_original(workspace,directory,key+'.author-only-admission');observed=decode(marker)
    require(hashlib.sha256(marker).hexdigest()==material['admission_original_sha256']
        and observed['admission_sha256']==_fingerprint(admission) and observed['fence']==asdict(lease.fence),
        'pre_send_frame_marker_changed')
    registered=_registered(remote,lease,material,installation)
    require(registered is not None and value['completion']==asdict(registered[0])
        and value['release']==asdict(registered[1]),'pre_send_frame_release_unknown')
    return raw,value,record,admission,lease

def _closed(record,archive_raw,value):
    return {**record,'phase':'complete',FIELD:{'archive_sha256':hashlib.sha256(archive_raw).hexdigest(),
        'original_sha256':value['original_sha256'],'request_id':value['material']['claim_request_id'],
        'fence':value['material']['fence'],'release_sha256':digest(value['release'])}}

def validated_retired_frame(publication,workspace,workspace_directory,previous_fence,remote,installation_sha256):
    try:raw=read_frame(publication,workspace)
    except FileNotFoundError:return False
    record=decode(raw,limit=256*1024);closed=record.get(FIELD)
    if type(closed) is not dict:return False
    archive,value,original,admission,lease=_verify_archive(workspace,workspace_directory,
        closed['request_id'],remote,installation_sha256)
    require(lease.fence==previous_fence and record==_closed(original,archive,value),
        'pre_send_frame_closed_changed')
    return True

def retirement_journal_names(workspace,workspace_directory,proofs,remote,installation_sha256):
    allowed=set()
    for proof in proofs:
        key=proof.request_id
        try:raw,value,record,admission,lease=_verify_archive(workspace,workspace_directory,key,remote,installation_sha256)
        except FileNotFoundError:continue
        require(lease.fence.generation==proof.generation
            and value['material']['admission_original_sha256']==proof.sha256,
            'pre_send_frame_ancestor_retirement_changed')
        allowed.add(key+SUFFIX)
    return allowed

def retire_pre_send_frame(*,composition,publication,owner,issue,attempt,admission,final_lease,material,
                          technical_bytes,installation_sha256):
    """No release/claim send. Retire Core only after authentic stopped release."""
    actual,loop=composition.ordinary_native_broker()._owner('UIF')
    require(os.geteuid()==1000 and actual is owner and asyncio.get_running_loop() is loop
        and owner.project_name=='UIF' and owner.running.get(issue.id) is attempt
        and attempt.state_name=='investigate' and attempt.session_id is None
        and not getattr(attempt,'started_at',None),'pre_send_frame_owner_changed')
    task=owner._tasks.get(issue.id)
    require(task is None or task is asyncio.current_task() or task.done(),'pre_send_frame_worker_active')
    require((issue.id,issue.identifier,publication.scope(issue))==
        (admission.assignment.scope.key.issue_id,admission.issue_identifier,admission.assignment.scope_sha256),
        'pre_send_frame_issue_changed')
    key=admission.assignment.claim(composition.remote.identity).request_id
    raw=read_frame(publication,admission.workspace);record=decode(raw,limit=256*1024)
    if FIELD not in record:
        original=validate_pre_send_frame(raw,admission,final_lease,material,technical_bytes)
        registered=_registered(composition.remote,final_lease,material,installation_sha256)
        if registered is None:return False
        require(getattr(attempt,'settlement_record',None)==original,'pre_send_frame_superseded')
        value={'schema':'uif.native-pre-send-frame-retirement/1',
            'installation_sha256':pinned_sha(installation_sha256),
            'admission':asdict(admission)|{'workspace':str(admission.workspace)},'lease':asdict(final_lease),
            'material':material,'technical_base64':base64.b64encode(technical_bytes).decode('ascii'),
            'original_base64':base64.b64encode(raw).decode('ascii'),'original_sha256':hashlib.sha256(raw).hexdigest(),
            'completion':asdict(registered[0]),'release':asdict(registered[1])}
        archive_raw=wire(value)
        _retain_handoff_original(admission.workspace/'.git/uif-original-effects',key+SUFFIX,archive_raw,512*1024)
        require(read_frame(publication,admission.workspace)==raw and owner.running.get(issue.id) is attempt,
            'pre_send_frame_superseded')
        record=_closed(original,archive_raw,value)
        # Core's save guard requires the owning attempt to hold this exact object.
        # This provisional pointer conveys no completion until disk readback below.
        prior_record=attempt.settlement_record
        attempt.settlement_record=record
        try:
            owner._save_settlement(issue,record)
        except BaseException:
            if owner.running.get(issue.id) is attempt and attempt.settlement_record is record:
                attempt.settlement_record=prior_record
            # A successful write with a lost acknowledgement is reconciled through
            # the exact archive/closed-frame branch on the next owner poll.
            raise
    else:
        archive_raw,value,original,observed_admission,lease=_verify_archive(admission.workspace,
            admission.workspace_directory,key,composition.remote,installation_sha256)
        require(observed_admission==admission and lease==final_lease and record==_closed(original,archive_raw,value),
            'pre_send_frame_closed_changed')
        require(getattr(attempt,'settlement_record',None) in (original,record),'pre_send_frame_superseded')
    require(read_frame(publication,admission.workspace)==wire(record)
        or publication.read(admission.workspace,Path('.stokowski/settlement.json'))==record,
        'pre_send_frame_retirement_unretained')
    require(owner.running.get(issue.id) is attempt,'pre_send_frame_superseded')
    attempt.settlement_record=record
    attempt.status='controller-settled'
    owner._finish_worker_bookkeeping(issue,attempt)
    owner.claimed.discard(issue.id)
    return True
