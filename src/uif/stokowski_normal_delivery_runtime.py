"""Owner readiness and authenticated same-original Native continuation."""
import asyncio
from dataclasses import dataclass
from .handoff_store import Hold, require
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_control_normal_delivery import ApprovedNormalDeliveryPlan, verify_normal_delivery_continuation
from .stokowski_writable_native_admission import WritableNativeAuthorAdmission

@dataclass(frozen=True)
class NormalDeliveryRuntimeCallbacks:
    normal_delivery_ready: object
    continue_dispatch: object
    restore: object

def bind_normal_delivery_runtime(*, composition, installation_sha256, control_identity,
        read_approved_plan, review_owner_ready, publisher_owner_ready, read_control, read_admission, scope_for,
        read_retained_admission=None, prepare_author_candidate=None,
        prepare_candidate=None, publication=None, settle_blocked_author=None):
    require(all(callable(p) for p in (read_approved_plan,review_owner_ready,publisher_owner_ready,
        read_control,read_admission,scope_for))
        and (read_retained_admission is None or callable(read_retained_admission))
        and (prepare_author_candidate is None or callable(prepare_author_candidate)),
        'normal_delivery_runtime_binding')
    require((prepare_candidate is None and publication is None) or
            (callable(prepare_candidate) and publication is not None and prepare_author_candidate is None),
            'normal_delivery_candidate_binding')
    require(settle_blocked_author is None or callable(settle_blocked_author),
            'normal_delivery_blocked_author_binding')
    if prepare_candidate is not None:
        from .stokowski_normal_candidate_checkpoint import install_normal_checkpoint_reuse
        install_normal_checkpoint_reuse(publication,composition)
        prepare_author_candidate = prepare_candidate
    retained_admission = read_admission if read_retained_admission is None else read_retained_admission
    def ready(project,issue_id,scope_sha256):
        try:
            if project != 'UIF': return False
            plan=read_approved_plan(OrdinaryAdmissionCandidate(project,issue_id,scope_sha256))
            if type(plan) is not ApprovedNormalDeliveryPlan: return False
            plan.assignment()
            return review_owner_ready(plan) is True and publisher_owner_ready(plan) is True
        except (Hold,OSError,ValueError,TypeError,KeyError): return False
    def restore(owner,issue,scope_sha256, *, before_restore=None):
        hint=OrdinaryAdmissionCandidate(owner.project_name,issue.id,scope_sha256)
        admission=retained_admission(hint.project,hint.issue_id,hint.scope_sha256)
        proof=read_control(hint,action='read')
        verify_normal_delivery_continuation(proof,admission=admission,remote=composition.remote,
            control_identity=control_identity,installation_sha256=installation_sha256,allow_stage_progression=True)
        if before_restore is not None:
            require(before_restore(proof) is True, "normal_delivery_restart_preimage")
        composition.restore_normal_delivery(owner,issue,proof)
        return proof
    async def continue_dispatch(owner,issue,attempt,admission,resume_native):
        record = getattr(attempt, 'settlement_record', None)
        if (attempt.state_name == 'investigate' and type(record) is dict
                and type(record.get('report')) is dict and record['report'].get('verdict') == 'blocked'):
            attempt.error = 'Author completed with BLOCKED verdict; original retained pending scoped continuation'
            return False if settle_blocked_author is None else await settle_blocked_author(
                owner,issue,attempt,admission)
        hint=OrdinaryAdmissionCandidate(owner.project_name,issue.id,scope_for(issue))
        action='advance' if attempt.state_name=='investigate' else 'read'
        if admission is None:
            resolve = retained_admission if action == 'read' else read_admission
            admission=await asyncio.to_thread(resolve,hint.project,hint.issue_id,hint.scope_sha256)
        require(type(admission) is WritableNativeAuthorAdmission,'normal_delivery_original_admission_absent')
        if action == 'advance' and prepare_author_candidate is not None:
            await prepare_author_candidate(owner,issue,attempt,admission)
        proof=await asyncio.to_thread(read_control,hint,action=action)
        await asyncio.to_thread(verify_normal_delivery_continuation,proof,admission=admission,
            remote=composition.remote,control_identity=control_identity,installation_sha256=installation_sha256,
            allow_stage_progression=action=='read')
        return await resume_native(owner,issue,attempt,proof)
    install=getattr(composition,"install_normal_delivery_reader",None)
    require(callable(install),"normal_delivery_native_hydrator_unavailable")
    install(restore)
    return NormalDeliveryRuntimeCallbacks(ready,continue_dispatch,restore)
