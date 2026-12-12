"""Independent evidence for an already retired normal terminal original."""
import asyncio
from dataclasses import asdict
from pathlib import Path
from .effect_authority import pinned_sha
from .handoff_store import digest,require,wire,decode
from .stokowski_native_terminal_settlement import NativeTerminalOriginal,NativeTerminalReceipt


def continuation_fingerprint(proof):
    return digest({'installation_sha256':proof.installation_sha256,'control_identity':asdict(proof.control_identity),
        'assignment':asdict(proof.assignment),'fence':asdict(proof.claim.lease.fence),
        'stage_attempts':proof.stage_attempts,'candidate_sha256':proof.candidate_sha256,
        'grant_sha256':proof.grant_sha256,'control_request_id':proof.control_request_id,'receipt_sha256':proof.receipt_sha256})

SCHEMA='uif.native-normal-terminal-completion/1'
FIELDS={'schema','current','stage_attempts','continuation_sha256','candidate_sha256','terminal_original',
        'terminal_receipt','settlement_sha256','linear_assignment_sha256','acceptance','canonical_sha256'}
def parse_normal_terminal_completion(value):
    require(type(value) is dict and set(value)==FIELDS and value['schema']==SCHEMA,'normal_terminal_shape')
    return decode(wire(value),limit=65536)
def normal_terminal_completion_document(value):return parse_normal_terminal_completion(value)
def normal_terminal_completion_sha256(value):return digest(parse_normal_terminal_completion(value))
def validate_normal_terminal_completion(value,proof):
    parse_normal_terminal_completion(value)
    original=NativeTerminalOriginal(**value['terminal_original']);receipt=NativeTerminalReceipt(**value['terminal_receipt'])
    require(value['current']=={'project':proof.claim.project,'attempt_id':dict(proof.stage_attempts)['publish'],
            'fence':asdict(proof.claim.lease.fence)} and value['stage_attempts']==[list(p) for p in proof.stage_attempts]
        and value['continuation_sha256']==continuation_fingerprint(proof)
        and value['candidate_sha256']==proof.candidate_sha256
        and (original.project,original.issue_id,original.issue_identifier,original.scope_sha256,original.repository,
             original.candidate,original.run)==('UIF',proof.assignment.scope.key.issue_id,proof.candidate.binding.issue,
             proof.assignment.scope_sha256,proof.assignment.source.repository,proof.candidate.binding.candidate,
             proof.candidate.binding.run)
        and receipt.operation==original.operation and receipt.original_sha256==digest(asdict(original))
        and receipt.outcome=='applied','normal_terminal_original_changed')
    for field in ('settlement_sha256','linear_assignment_sha256','canonical_sha256'):pinned_sha(value[field])
    pinned_sha(receipt.receipt_sha256)
    require(type(value['acceptance']) is dict,'normal_terminal_acceptance_changed')
    expected={'issue_id':original.issue_id,'candidate':original.candidate,'accepted':True,
              'witness_sha256':value['acceptance'].get('witness_sha256')}
    require(value['acceptance']==expected,'normal_terminal_acceptance_changed')
    pinned_sha(expected['witness_sha256'])
    return value

def build_native_normal_terminal_completion(*,composition,publication,owner,read_retired_terminal,read_deployed_acceptance=None):
    require(read_deployed_acceptance is None or callable(read_deployed_acceptance),
            'normal_terminal_binding')
    require(all(callable(x) for x in (owner,read_retired_terminal)), 'normal_terminal_binding')
    async def capture(hint):
        core=owner(hint)
        def current():
            proof=composition.normal_delivery_proof(hint.issue_id)
            require(proof is not None and core.project_name==hint.project=='UIF'
                and proof.assignment.scope_sha256==hint.scope_sha256
                and hint.issue_id not in core.running and hint.issue_id not in core.claimed
                and hint.issue_id not in core._slot_held
                and (hint.issue_id not in core._tasks or core._tasks[hint.issue_id].done()),'normal_terminal_not_retired')
            claim=composition.remote.read_claim('UIF',hint.issue_id,False)
            require(claim is not None and claim.attempt_id==dict(proof.stage_attempts)['publish']
                and claim.lease.fence==proof.claim.lease.fence
                and composition.remote.verify_claim(composition.remote.identity,claim) is True
                and claim.lease.expires_at>composition.remote.clock().timestamp(),'normal_terminal_claim_changed')
            return proof,claim
        proof,claim=await asyncio.to_thread(current)
        row=await read_retired_terminal(hint,proof)
        require(type(row) is dict and set(row)=={'original','receipt','settlement_sha256','linear_assignment_sha256','deployment_proof'},
                'normal_terminal_retained_reader')
        original=NativeTerminalOriginal(**row['original'])
        path=proof.workspace
        record=await asyncio.to_thread(publication.read,path,Path('.stokowski/settlement.json'))
        require(record.get('phase')=='complete' and record.get('terminal_retired') is True
            and record.get('state')=='publish' and record.get('issue_id')==hint.issue_id
            and record.get('scope_sha256')==hint.scope_sha256
            and record.get('native_terminal_original')==row['original']
            and record.get('native_terminal_receipt')==row['receipt']
            and record.get('terminal_readback')=={'id':original.issue_id,'state':original.target_state}
            and digest(record)==row['settlement_sha256'],'normal_terminal_core_original_changed')
        # The authenticated retired reader already brackets its causal Linear
        # observations with independently qualified deployment observations.
        # Reuse those exact facts, rather than rerunning six executable probes.
        deployed=row['deployment_proof']
        require(type(deployed) is dict and set(deployed)=={'schema','acceptance','canonical_sha256'}
            and deployed['schema']=='uif.retired-terminal-deployment-evidence/1','normal_terminal_deployment_reader')
        value={'schema':SCHEMA,'current':{'project':claim.project,'attempt_id':claim.attempt_id,'fence':asdict(claim.lease.fence)},
            'stage_attempts':[list(p) for p in proof.stage_attempts],'continuation_sha256':continuation_fingerprint(proof),
            'candidate_sha256':proof.candidate_sha256,'terminal_original':row['original'],'terminal_receipt':row['receipt'],
            'settlement_sha256':row['settlement_sha256'],'linear_assignment_sha256':row['linear_assignment_sha256'],
            'acceptance':deployed['acceptance'],'canonical_sha256':deployed['canonical_sha256']}
        validate_normal_terminal_completion(value,proof)
        again,_=await asyncio.to_thread(current)
        require(continuation_fingerprint(again)==continuation_fingerprint(proof)
            and await asyncio.to_thread(publication.read,path,Path('.stokowski/settlement.json'))==record,'normal_terminal_original_changed')
        return value
    return capture
