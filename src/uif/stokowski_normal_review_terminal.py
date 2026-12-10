"""Read the registered hosted review; never execute or attest a new review."""
import asyncio
from dataclasses import asdict
from hashlib import sha256
import json
from .effect_authority import pinned_sha
from .handoff_store import digest, require, wire, decode
SCHEMA='uif.native-normal-review-terminal/1'
_FIELDS={'schema','current','stage_attempts','continuation_sha256','candidate_sha256','binding',
'accepted_review','run','settlement_sha256','review_original_sha256','review_result_sha256',
'author_receipt_sha256','reviewer_route','author_route'}
def continuation_fingerprint(proof):
    return digest({'installation_sha256':proof.installation_sha256,'control_identity':asdict(proof.control_identity),
        'assignment':asdict(proof.assignment),'fence':asdict(proof.claim.lease.fence),
        'stage_attempts':proof.stage_attempts,'candidate_sha256':proof.candidate_sha256,
        'grant_sha256':proof.grant_sha256,'control_request_id':proof.control_request_id,'receipt_sha256':proof.receipt_sha256})
def parse_normal_review_terminal(document):
    require(type(document) is dict and set(document)==_FIELDS and document['schema']==SCHEMA,'normal_review_terminal_shape')
    return decode(wire(document),limit=65536)
def normal_review_terminal_document(capture):return parse_normal_review_terminal(capture)
def normal_review_terminal_sha256(capture):return digest(parse_normal_review_terminal(capture))
def validate_normal_review_terminal(capture,proof):
    from .provider_pool import ProviderRoute
    from .stokowski_native_git_publisher import validated_git_publication_binding
    parse_normal_review_terminal(capture);stages=dict(proof.stage_attempts)
    require(capture['current']=={'project':proof.claim.project,'attempt_id':stages['independent-review'],
        'fence':asdict(proof.claim.lease.fence)} and capture['stage_attempts']==[list(p) for p in proof.stage_attempts]
        and capture['continuation_sha256']==continuation_fingerprint(proof)
        and capture['candidate_sha256']==proof.candidate_sha256
        and validated_git_publication_binding(capture['binding'])==proof.candidate.binding
        and type(capture['run']) is int and capture['run']==proof.candidate.binding.run,'normal_review_terminal_original_changed')
    report=capture['accepted_review'];routing=report.get('routing') if type(report) is dict else None
    require(type(report) is dict and report.get('verdict') in ('approve','accept','stands-up')
        and type(routing) is dict
        and all(type(routing.get(k)) is type(v) and routing[k]==v for k,v in capture['binding'].items())
        and routing.get('scope')=='full-original-issue' and routing.get('scope_complete') is True
        and routing.get('unresolved_findings')==[] and routing.get('remaining_human_decision') is False
        and type(report.get('claims')) is list and bool(report['claims'])
        and all(type(c) is dict and all(type(c.get(k)) is str and c[k].strip()
            for k in ('claim','evidence','source')) for c in report['claims']),
        'normal_review_terminal_acceptance_changed')
    for field in ('settlement_sha256','review_original_sha256','review_result_sha256','author_receipt_sha256'):pinned_sha(capture[field])
    a=ProviderRoute(**{**capture['author_route'],'roles':frozenset(capture['author_route']['roles'])})
    r=ProviderRoute(**{**capture['reviewer_route'],'roles':frozenset(capture['reviewer_route']['roles'])})
    require('author' in a.roles and r.roles==frozenset({'review'}) and a.route_id!=r.route_id
        and a.model!=r.model and a.account_sha256!=r.account_sha256
        and (a.workspace_id,a.project_id,a.repository)==(r.workspace_id,r.project_id,r.repository)
        ==(proof.assignment.scope.key.workspace_id,proof.assignment.scope.key.project_id,proof.assignment.source.repository),
        'normal_review_terminal_independence')
    return capture

def _original_comments(current,expected):
    from .stokowski_native_provider_runner import _canonical_json
    require(type(current) is list and len(current)<=256,'normal_review_terminal_comments');matches=[]
    for start in range(len(current)+1):
        for end in range(start,len(current)+1):
            value=current[start:end]
            if sha256(_canonical_json(value,'review comments')).hexdigest()==expected and value not in matches:matches.append(value)
    require(len(matches)==1,'normal_review_terminal_comments');return matches[0]

def build_native_normal_review_terminal(*,composition,publication,owner,read_reviewers,read_author):
    """Bind actual Core, enrolled retained hosted ports and sealed author resolver."""
    require(all(callable(x) for x in (owner,read_reviewers,read_author)),'normal_review_terminal_binding')
    async def capture(hint):
        from .native_model_adapter import TurnKey
        from .stokowski_local_candidate_review import LocalCandidateReview
        from .stokowski_native_provider_runner import (ModelCall,NativeStage,NativeIssueObservation,
            NativeReviewReservation,_protected_review_records,_canonical_json)
        from .stokowski_ordinary_hosted_ports import OrdinaryStockReviewerPort
        from .stokowski_ordinary_hosted_review_recovery import (_stored_observation,_author_directory,_pin,_provider_intent)
        from .stokowski_cloudflare.native_composition import _handoff_directory,_retained_handoff_bytes
        from .stokowski_ordinary_openrouter import ExactOpenRouterOffer
        from .stokowski_trial_hosted_site import ordinary_endpoint
        from .stokowski_trial_hosted_transport import bind_ordinary_completion_readback
        from .stokowski_uif1359_composition import native_review_context
        from .stokowski_normal_delivery_native import lookup
        from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
        require(type(hint) is OrdinaryAdmissionCandidate and hint.project=='UIF','normal_review_terminal_hint')
        core=owner(hint)
        require(core is not None and core.project_name==hint.project,'normal_review_terminal_owner')
        def current_claim():
            found=lookup(composition,hint.issue_id)
            require(found is not None,'normal_review_terminal_continuation');proof=found[0]
            claim=composition.remote.read_claim(hint.project,hint.issue_id,False)
            require(claim is not None and claim.attempt_id==dict(proof.stage_attempts)['independent-review']
                and claim.lease.fence==proof.claim.lease.fence
                and composition.remote.verify_claim(composition.remote.identity,claim) is True
                and claim.lease.expires_at>composition.remote.clock().timestamp()
                and hint.scope_sha256==proof.assignment.scope_sha256,'normal_review_terminal_claim')
            return proof,claim
        proof,claim=await asyncio.to_thread(current_claim)
        issue=await core._linear.fetch_issue(hint.issue_id,core.cfg.tracker.project_slug)
        require(issue is not None and publication.scope(issue)==hint.scope_sha256,'normal_review_terminal_issue')
        path=proof.workspace;checkpoint,raw=_protected_review_records(publication,path)
        record=json.loads(raw);original=record.get('ordinary_hosted_review_request')
        require(type(original) is dict and original.get('schema')=='uif.ordinary-hosted-review-original/1',
            'normal_review_terminal_registered_original')
        turn=TurnKey(**original['turn']);stage=NativeStage(issue.id,issue.identifier,turn.stage,'review',
            turn.run,turn.attempt,hint.scope_sha256,'plan',path)
        require((record.get('issue_id'),record.get('identifier'),record.get('state'),record.get('run'),
            record.get('attempt') or 0,record.get('scope_sha256'),record.get('kind'),record.get('phase'),
            record.get('target'),record.get('original_status'),record.get('report_posted'))
            ==(issue.id,issue.identifier,'independent-review',turn.run,turn.attempt,hint.scope_sha256,
                'worker','complete','publish','succeeded',True)
            and turn.issue_id==issue.id and turn.stage=='independent-review'
            and turn.run==proof.candidate.binding.run and original['checkpoint_sha256']==_pin(checkpoint),
            'normal_review_terminal_incomplete')
        matches=[p for p in read_reviewers() if type(p) is OrdinaryStockReviewerPort
            and {**asdict(p.route),'roles':sorted(p.route.roles)}==original['route']]
        require(len(matches)==1,'normal_review_terminal_reviewer_unbound');port=matches[0]
        offer=ExactOpenRouterOffer(**original['offer'])
        require(port.enrollment.source_sha256==original['enrollment_sha256']
            and record.get('provider_intent')==_provider_intent(port.route,turn,offer),
            'normal_review_terminal_registration_changed')
        observation=_stored_observation(original,port.route,offer)
        with _handoff_directory(_author_directory(path)) as fd:
            author=_retained_handoff_bytes(fd,original['author_sha256']+'.json',1024*1024)
        require(_pin(author)==original['author_sha256'],'normal_review_terminal_author_changed')
        initial=(issue.id,issue.identifier,issue.state,issue.title,issue.description)
        async def current():
            fresh_proof,fresh_claim=await asyncio.to_thread(current_claim)
            latest=await core._publication_current_issue(issue);comments=await core._publication_comments(issue.id)
            authority=core._delivery_authority(core._states_for(latest)['independent-review'].publication)
            latest_checkpoint,latest_raw=_protected_review_records(publication,path)
            require(fresh_claim.lease.fence==claim.lease.fence
                and continuation_fingerprint(fresh_proof)==continuation_fingerprint(proof)
                and (latest.id,latest.identifier,latest.state,latest.title,latest.description)==initial
                and publication.scope(latest)==hint.scope_sha256 and latest_checkpoint==checkpoint and latest_raw==raw
                and publication.human_context(comments)==json.loads(checkpoint)['human_context_sha256']
                and _pin(_canonical_json(authority,'review authority'))==original['authority_sha256'],
                'normal_review_terminal_current_changed')
            return latest,_canonical_json(_original_comments(comments,original['comments_sha256']),'review comments'),_canonical_json(authority,'review authority')
        latest,comments,authority=await current()
        reservation=NativeReviewReservation(stage,NativeIssueObservation(*initial),checkpoint,comments,
            authority,author,publication.human_context(json.loads(comments)),current)
        author_port=await read_author(stage,reservation)
        require(author_port is not None and {**asdict(author_port.route),'roles':sorted(author_port.route.roles)}
            ==original['author_route'],'normal_review_terminal_author_unbound')
        async def context(call):
            await current()
            return await native_review_context(publication,call,reservation,observation,author_port)
        reader=bind_ordinary_completion_readback(ordinary_endpoint('review'),port.route,'review',ordinary_offer=offer,enrollment=port.enrollment)
        async def read_result(call):
            require(_pin(call.prompt.encode())==original['prompt_sha256'],'normal_review_terminal_prompt_changed')
            return await reader(call)
        result=await LocalCandidateReview(publication,context,read_result,port.max_prompt_bytes)(ModelCall(turn,stage,'',None,None,current))
        report=json.loads(result.text.split('```json\n',1)[1].rsplit('```',1)[0])
        require(record.get('result_text')==result.text and record.get('report')==report
            and record.get('session_id')==result.session_id
            and record.get('provider_receipt')=={**_provider_intent(port.route,turn,offer),'session_id':result.session_id},
            'normal_review_terminal_result_changed')
        publish_authority=core._delivery_authority(core._states_for(issue)['publish'].publication)
        accepted=await asyncio.to_thread(publication.accepted,path,issue,turn.run,publish_authority)
        require(accepted['binding']==asdict(proof.candidate.binding) and accepted['accepted_review']==report,
            'normal_review_terminal_acceptance_changed')
        await current()
        return validate_normal_review_terminal({'schema':SCHEMA,'current':{'project':claim.project,'attempt_id':claim.attempt_id,
            'fence':asdict(claim.lease.fence)},'stage_attempts':[list(p) for p in proof.stage_attempts],
            'continuation_sha256':continuation_fingerprint(proof),'candidate_sha256':proof.candidate_sha256,
            'binding':accepted['binding'],'accepted_review':report,'run':turn.run,'settlement_sha256':_pin(raw),
            'review_original_sha256':digest(original),'review_result_sha256':digest(asdict(result)),
            'author_receipt_sha256':original['author_sha256'],'reviewer_route':original['route'],
            'author_route':original['author_route']},proof)
    return capture
