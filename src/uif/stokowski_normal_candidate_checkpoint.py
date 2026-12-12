"""Prepare Core's local Git checkpoint before requesting normal Review authority.

Only a completed enrolled Stock Author original may enter. The durable key is
the retained workspace receipt, so a lost Control reply reuses the same commit
and BINDING. This module never creates publication.RECORD or accepts a review.
"""
import asyncio
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

from .handoff_store import decode, digest, require, wire
from .stokowski_author_terminal_proof import _read_original, observe_author_candidate
from .stokowski_cloudflare.native_composition import _retain_handoff_original
from .stokowski_cloudflare.shared_admission import NativeClaim
from .stokowski_native_author_receipt import restore_native_author_receipt, verify_author_candidate
from .stokowski_native_provider_runner import NativeStage
from .stokowski_native_stock_author import StockNativeAuthorPort, StockNativeAuthorProof, stock_author_proof_matches
from .stokowski_trial_original import original_for_stage
from .stokowski_writable_native_admission import WritableNativeAuthorAdmission


async def _joined_read(callback):
    """Keep current()+resolver in one copied context and join a canceled read.

    current() installs the authenticated claim ContextVar used by the resolver.
    Running those two calls in separate to_thread contexts would lose that fact.
    """
    read = asyncio.create_task(asyncio.to_thread(callback))
    canceled = False
    while True:
        try:
            result = await asyncio.shield(read)
            break
        except asyncio.CancelledError:
            canceled = True
            if read.done():
                if not read.cancelled():
                    read.exception()
                raise
        except BaseException:
            if canceled:
                raise asyncio.CancelledError from None
            raise
    if canceled:
        raise asyncio.CancelledError
    return result


def install_stock_author_original_retention(orchestration,publication,composition, *, sender_ports, read_admission):
    """Retain the actual Stock reservation at Core's existing before-send save."""
    from .provider_pool import ProviderRoute
    from .stokowski_foo_author_roster_site import FooAuthorSenderPorts
    require(type(sender_ports) is FooAuthorSenderPorts and callable(read_admission), 'normal_candidate_stock_original_owner')
    from .stokowski_trial_original import retain_dynamic_ordinary_original
    def binding(owner,issue,record):
        if owner.project_name!='UIF':return None
        pair=composition._running.get()
        if pair is None:return None
        grant,original=pair
        if grant.scope.key.issue_id!=issue.id:return None
        intent=record.get('provider_intent')
        if (record.get('state')!='investigate' or type(intent) is not dict
                or (intent.get('role'),intent.get('client'))!=('author','codex')):
            return (issue.id,owner._settlement_path(issue),None,None)
        require(type(original) is NativeClaim, 'normal_candidate_stock_original_claim')
        # The inherited claim locates this original. RemoteAuthority verifies
        # the exact object returned by its latest authenticated read; ordinary
        # current/permission checks can legitimately supersede that object.
        claim=composition.remote.read_claim(original.project,original.attempt_id,True)
        require(type(claim) is NativeClaim
            and (claim.project,claim.attempt_id,claim.lease.fence)==
                (original.project,original.attempt_id,original.lease.fence)
            and composition.remote.verify_claim(composition.remote.identity,claim) is True,
            'normal_candidate_stock_original_claim')
        admission=read_admission(claim.project,issue.id,grant.scope_sha256)
        if admission is None and type(record.get('provider_receipt')) is dict:
            # A returned result must still reach Core's durable save if its
            # live authority expired meanwhile. This selects no new route and
            # only carries the already retained original forward unchanged.
            return issue.id,owner._settlement_path(issue),None,None
        require(type(admission) is WritableNativeAuthorAdmission
            and admission.workspace==owner._settlement_path(issue)
            and admission.assignment.scope_sha256==record.get('scope_sha256')==publication.scope(issue),
            'normal_candidate_stock_original_admission')
        route=sender_ports.read_terminal_route(admission,intent)
        require(type(route) is ProviderRoute and (route.provider,route.client,route.roles)==
            ('codex','codex',frozenset({'author'}))
            and intent.get('selected_route')=={**asdict(route),'roles':sorted(route.roles)},
            'normal_candidate_stock_original_route')
        return issue.id,admission.workspace,admission.assignment.scope_sha256,route
    retain_dynamic_ordinary_original(orchestration,publication,binding)


def _member(key, suffix=''):
    return key+'.normal-candidate'+suffix


def _read(workspace, directory, key, suffix=''):
    return decode(_read_original(workspace, directory, _member(key,suffix)),limit=256*1024)


def _retain(workspace,key,value,suffix=''):
    return _retain_handoff_original(workspace/'.git/uif-original-effects',_member(key,suffix),wire(value),256*1024)


def _git(publication,path,*args):
    return publication.git(path,*args)


def _retain_checkpoint_baseline(publication, workspace, source, authority):
    """Seed an absent tracking ref from the independently current admitted source.

    Retained Native workspaces predate the detached preparer's tracking ref.
    This normal checkpoint boundary owns only an absent ref, never a checkout,
    working-source selection or previously owned integration reference.
    """
    from .stokowski_native_author_receipt import _git_process
    repo, base, origin = publication.target(authority)
    require((repo, base, origin) == (source.repository, source.branch,
        'https://github.com/' + source.repository + '.git')
        and _git(publication, workspace, 'remote', 'get-url', '--all', 'origin') == origin,
        'normal_candidate_baseline_origin')
    canonical = _git(publication, workspace, 'ls-remote', '--exit-code', 'origin',
        'refs/heads/' + base).split()
    require(canonical == [source.head, 'refs/heads/' + base]
        and _git(publication, workspace, 'rev-parse', source.head + '^{tree}') == source.tree,
        'normal_candidate_baseline_source_changed')
    _git(publication, workspace, 'merge-base', '--is-ancestor', source.head, 'HEAD')
    reference = 'refs/remotes/origin/' + base
    observed = _git_process(workspace, 'show-ref', '--verify', '--quiet', reference)
    require(observed.returncode in (0, 1), 'normal_candidate_baseline_ref_observation')
    if observed.returncode == 1:
        result = _git_process(workspace, 'update-ref', reference, source.head, '0' * 40)
        require(result.returncode == 0, 'normal_candidate_baseline_ref_cas')
    require(_git(publication, workspace, 'rev-parse', reference + '^{commit}') == source.head,
        'normal_candidate_baseline_ref_changed')


def install_normal_checkpoint_reuse(publication,composition):
    previous=publication.checkpoint
    installed=getattr(previous,'_uif_normal_checkpoint',None)
    if installed is not None:
        require(installed is composition,'normal_candidate_checkpoint_owner_changed')
        return
    def checkpoint(path,issue,run,authority,comments):
        proof=composition.normal_delivery_proof(issue.id)
        if proof is None:return previous(path,issue,run,authority,comments)
        path=Path(path);binding=asdict(proof.candidate.binding)
        pair=composition._running.get()
        require(pair is not None and pair[0]==proof.assignment
            and pair[1].attempt_id==dict(proof.stage_attempts)['independent-review']
            and pair[1].lease.fence==proof.claim.lease.fence
            and path==proof.workspace and run==binding['run']
            and publication.scope(issue)==binding['scope_sha256']
            and publication.human_context(comments)==binding['human_context_sha256']
            and authority.get('role')=='review','normal_candidate_review_owner')
        saved=_read(path,proof.workspace_directory,proof.candidate.author_terminal_sha256)
        require(saved['binding']==binding and publication.read(path,publication.BINDING)==binding
            and _git(publication,path,'rev-parse','HEAD')==binding['candidate']
            and _git(publication,path,'branch','--show-current')==binding['branch']
            and _git(publication,path,'rev-parse','HEAD^{tree}')==proof.candidate.candidate_tree,
            'normal_candidate_review_checkpoint_changed')
        return binding
    checkpoint._uif_normal_checkpoint=composition
    checkpoint._uif_normal_original=previous
    publication.checkpoint=checkpoint


def _resume_staged_checkpoint(publication, workspace, issue, run, authority, comments,
                              writer, source, intent, key, assert_current):
    """Finish only this retained pre-commit checkpoint, never an Author turn.

    Core already switched branch and staged the receipt's exact postimages. An
    immutable progress original precedes commit; lost commit replies reconcile
    the exact single-parent commit before saving Core's ordinary BINDING.
    """
    import re, uuid
    from .stokowski_author_terminal_proof import _core_report
    from .stokowski_native_author_receipt import _filesystem_state, _tree_state
    repo, base, origin=publication.target(authority)
    require((repo,base,origin)==(source.repository,source.branch,'https://github.com/'+source.repository+'.git'),
            'normal_candidate_resume_repository')
    branch=_git(publication,workspace,'branch','--show-current')
    require(re.fullmatch('stokowski/'+re.escape(issue.identifier.lower())+'/[0-9a-f]{32}',branch) is not None,
            'normal_candidate_resume_branch')
    try:progress=_read(workspace,writer.workspace_directory,key,'.checkpoint')
    except FileNotFoundError:progress=None
    head=_git(publication,workspace,'rev-parse','HEAD^{commit}')
    if progress is None or head==source.head:
        require(head==source.head and _git(publication,workspace,'rev-parse','HEAD^{tree}')==source.tree,
                'normal_candidate_resume_head')
        report=_core_report(workspace,writer)
        flags=('--no-ext-diff','--no-textconv','--ignore-submodules=none','--no-renames','--name-only','-z')
        changed=tuple(filter(None,_git(publication,workspace,'diff','--cached',*flags,head,'--').split('\0')))
        require(changed==tuple(s.path for s in writer.changed) and bool(changed)
            and not _git(publication,workspace,'diff',*flags,'--'), 'normal_candidate_resume_index')
        untracked=set(filter(None,_git(publication,workspace,'ls-files','--others','-z').split('\0')))
        allowed={'.stokowski/settlement.json','.stokowski/working-source.json'}
        if report is not None:allowed.add('.stokowski/report.json')
        require(untracked<=allowed,'normal_candidate_resume_untracked')
        require(all(s.startswith('H ') for s in _git(publication,workspace,'ls-files','-v','-z').split('\0') if s),
                'normal_candidate_resume_index_flags')
        post={s.path:s for s in writer.changed}
        for prior in writer.preimage:
            expected=post.get(prior.path,prior)
            require(_tree_state(workspace,head,prior.path,writer.max_file_bytes)==prior
                and _filesystem_state(workspace,writer.workspace_directory,prior.path,writer.max_file_bytes)==expected,
                    'normal_candidate_resume_postimage')
            entry=_git(publication,workspace,'ls-files','--stage','-z','--',prior.path)
            expected_entry='' if expected.mode is None else expected.mode+' '+expected.git_blob+' 0\t'+prior.path+'\0'
            require(entry==expected_entry.rstrip(),'normal_candidate_resume_staged_postimage')
        require(_core_report(workspace,writer)==report,'normal_candidate_resume_report_changed')
    if progress is None:
        binding=dict(issue=issue.identifier,issue_id=issue.id,state='independent-review',run=run,
            scope_sha256=publication.scope(issue),branch=branch,repo=repo,base=base,kind='git',
            invocation=uuid.uuid4().hex,integration_baseline=source.head,
            human_context_sha256=publication.human_context(comments))
        progress={'schema':'uif.normal-checkpoint-progress/1','intent':intent,'binding':binding}
        assert_current()
        _retain(workspace,key,progress,'.checkpoint')
    require(progress['schema']=='uif.normal-checkpoint-progress/1' and progress['intent']==intent
        and progress['binding']['branch']==branch,'normal_candidate_resume_original')
    binding=progress['binding']
    require(binding['human_context_sha256']==publication.human_context(comments)
        and binding['scope_sha256']==publication.scope(issue) and binding['run']==run,
        'normal_candidate_resume_context')
    if head==source.head:
        assert_current()
        _git(publication,workspace,'commit','-m',f'{issue.identifier}: native review candidate')
        head=_git(publication,workspace,'rev-parse','HEAD^{commit}')
    require(_git(publication,workspace,'rev-list','--parents','-n','1',head)==head+' '+source.head
        and _git(publication,workspace,'log','-1','--format=%B')==f'{issue.identifier}: native review candidate',
        'normal_candidate_resume_commit')
    require(not _git(publication,workspace,'diff','--no-ext-diff','--no-textconv','--name-only')
        and not _git(publication,workspace,'diff','--cached','--no-ext-diff','--no-textconv','--name-only'),
        'normal_candidate_resume_uncommitted')
    report=_core_report(workspace,writer)
    allowed={'.stokowski/settlement.json','.stokowski/working-source.json'}
    if report is not None:allowed.add('.stokowski/report.json')
    require(set(filter(None,_git(publication,workspace,'ls-files','--others','-z').split('\0')))<=allowed,
        'normal_candidate_resume_untracked')
    post={s.path:s for s in writer.changed}
    for prior in writer.preimage:
        require(_filesystem_state(workspace,writer.workspace_directory,prior.path,writer.max_file_bytes)==post.get(prior.path,prior),
            'normal_candidate_resume_postimage')
    result={**binding,'candidate':head}
    return result


async def prepare_normal_author_candidate(*,composition,publication,port,owner,issue,attempt,admission):
    """Local controller preparation, with no model, issue or Control mutation."""
    require(type(port) is StockNativeAuthorPort and type(admission) is WritableNativeAuthorAdmission,
            'normal_candidate_enrolled_author')
    task=asyncio.current_task();workspace=admission.workspace
    def local():
        require(task is not None and not task.done() and not task.cancelling()
            and owner.project_name==admission.project=='UIF'
            and owner.running.get(issue.id) is attempt and owner._tasks.get(issue.id) is task
            and issue.id in owner.claimed and issue.id not in owner.completed
            and issue.id not in owner._pending_gates and issue.id in owner._slot_held
            and owner.pool is not None and not owner.pool.is_paused('UIF')
            and attempt.state_name=='investigate'
            and owner._issue_current_state.get(issue.id)=='investigate'
            and owner._issue_state_runs.get(issue.id)==attempt.settlement_record.get('run')
            and publication.scope(issue)==admission.assignment.scope_sha256,
            'normal_candidate_native_owner')
    local()
    latest=await owner._publication_current_issue(issue)
    require(latest.id==issue.id and latest.identifier==issue.identifier
        and publication.scope(latest)==publication.scope(issue),'normal_candidate_issue_changed')
    comments=await owner._publication_comments(issue.id)
    review=owner._states_for(latest)['independent-review']
    authority=owner._delivery_authority(review.publication)
    require(authority.get('role')=='review','normal_candidate_review_policy')
    install_normal_checkpoint_reuse(publication,composition)
    def prepare():
        local()
        stage=NativeStage(issue.id,issue.identifier,'independent-review','review',
            attempt.settlement_record['run'],0,admission.assignment.scope_sha256,'plan',workspace)
        original=original_for_stage(publication,stage,port.route,ordinary=True)
        require(type(original) is dict and original.get('disposition') in {'unresolved','complete'}
            and original.get('run')==stage.run,'normal_candidate_author_result_missing')
        provider=attempt.settlement_record.get('provider_receipt')
        require(type(provider) is dict and all(provider.get(k)==v for k,v in original['intent'].items())
            and (original['disposition']=='unresolved' or original['receipt']==provider),
            'normal_candidate_author_result_missing')
        proof=StockNativeAuthorProof(**provider['stock_author_proof'])
        require(stock_author_proof_matches(proof,port.route,stage,provider['invocation'],provider['session_id'])
            and attempt.settlement_record.get('provider_receipt')==provider,
            'normal_candidate_author_result_changed')
        raw=provider['author_workspace_receipt'].encode('ascii');key=sha256(raw).hexdigest()
        writer=restore_native_author_receipt(raw,route=port.route,operation=proof.invocation,session_id=proof.thread_id)
        require(proof.result_sha256==sha256(attempt.settlement_record['result_text'].encode()).hexdigest()
            and proof.source_commit==writer.base_commit
            and proof.attempt==writer.attempt==(attempt.settlement_record.get('attempt') or 0),
            'normal_candidate_author_result_text_changed')
        grant=admission.assignment
        require((writer.issue_id,writer.identifier,writer.scope_sha256,writer.base_commit,
            writer.workspace_directory,tuple(s.path for s in writer.preimage))==
            (issue.id,issue.identifier,grant.scope_sha256,grant.source.head,
             admission.workspace_directory,admission.approved_paths) and writer.changed,
            'normal_candidate_author_scope')
        claim=composition.remote.read_claim('UIF',issue.id,False)
        require(type(claim) is NativeClaim and composition.remote.verify_claim(composition.remote.identity,claim) is True
            and claim.lease.fence.scope==grant.scope and claim.lease.fence.source==grant.source
            and claim.lease.expires_at>composition.remote.clock().timestamp(),
            'normal_candidate_current_claim')
        identity={k:original[k] for k in ('issue_id','identifier','workspace','scope','run','attempt','intent')}
        intent={'schema':'uif.native-normal-candidate-intent/1','key':key,'original_sha256':digest(identity),
            'provider_sha256':digest(provider),
            'assignment_sha256':digest(asdict(grant)),'fence':asdict(claim.lease.fence),
            'authority_sha256':digest(authority),'human_context_sha256':publication.human_context(comments)}
        require(not (workspace/publication.RECORD).exists(),'normal_candidate_prior_acceptance_present')
        try:saved=_read(workspace,admission.workspace_directory,key)
        except FileNotFoundError:saved=None
        if saved is not None:
            require(saved['intent']==intent,'normal_candidate_original_changed')
            binding=saved['binding']
            require(publication.read(workspace,publication.BINDING)==binding,'normal_candidate_binding_changed')
        else:
            try:prior_intent=_read(workspace,admission.workspace_directory,key,'.intent')
            except FileNotFoundError:prior_intent=None
            _retain(workspace,key,intent,'.intent')
            if (workspace/publication.BINDING).exists():
                binding=publication.read(workspace,publication.BINDING)
            else:
                require(claim.attempt_id==grant.attempts[0],'normal_candidate_author_claim_advanced')
                _retain_checkpoint_baseline(publication,workspace,grant.source,authority)
                staged=_git(publication,workspace,'diff','--cached','--name-only')
                try:progress=_read(workspace,admission.workspace_directory,key,'.checkpoint')
                except FileNotFoundError:progress=None
                if prior_intent is not None and (staged or progress is not None):
                    require(prior_intent==intent,'normal_candidate_resume_original')
                    def effect_current():
                        local()
                        fresh=composition.remote.read_claim('UIF',issue.id,False)
                        require(type(fresh) is NativeClaim and fresh.lease.fence==claim.lease.fence
                            and composition.remote.verify_claim(composition.remote.identity,fresh) is True
                            and fresh.lease.expires_at>composition.remote.clock().timestamp(),
                            'normal_candidate_resume_current_fence')
                    binding=_resume_staged_checkpoint(publication,workspace,latest,stage.run,authority,comments,writer,grant.source,intent,key,effect_current)
                    verify_author_candidate(workspace,stage,port.route,writer,binding)
                    effect_current()
                    publication.save(workspace,publication.BINDING,binding)
                else:
                    observe_author_candidate(workspace,writer,expected_tree=grant.source.tree)
                    checkpoint=getattr(publication.checkpoint,'_uif_normal_original',publication.checkpoint)
                    binding=checkpoint(workspace,latest,stage.run,authority,comments)
            verify_author_candidate(workspace,stage,port.route,writer,binding)
            require(binding['human_context_sha256']==intent['human_context_sha256'],
                    'normal_candidate_human_context_changed')
            saved={'schema':'uif.native-normal-candidate/1','intent':intent,'binding':binding,'provider':provider}
            _retain(workspace,key,saved)
        verify_author_candidate(workspace,stage,port.route,writer,binding)
        require(original_for_stage(publication,stage,port.route,ordinary=True)==original,
                'normal_candidate_author_result_changed')
        current=composition.remote.read_claim('UIF',issue.id,False)
        require(type(current) is NativeClaim and current.lease.fence==claim.lease.fence
            and current.lease.expires_at>composition.remote.clock().timestamp(),
            'normal_candidate_fence_changed')
        local()
        return binding
    result=await _joined_read(prepare)
    local()
    return result


def read_normal_candidate(*,publication,port,hint,admission):
    """Expose a genuine local checkpoint to Control without inventing Core acceptance."""
    from .stokowski_control_normal_delivery import NativeNormalDeliveryCandidate
    from .stokowski_native_git_publisher import validated_git_publication_binding
    require(type(port) is StockNativeAuthorPort and type(admission) is WritableNativeAuthorAdmission
        and admission.assignment.scope.key.issue_id==hint.issue_id
        and admission.assignment.scope_sha256==hint.scope_sha256,'normal_candidate_read_scope')
    binding=publication.read(admission.workspace,publication.BINDING)
    stage=NativeStage(binding['issue_id'],binding['issue'],'independent-review','review',binding['run'],0,
        binding['scope_sha256'],'plan',admission.workspace)
    original=original_for_stage(publication,stage,port.route,ordinary=True)
    require(type(original) is dict and original.get('disposition') in {'unresolved','complete'},
            'normal_candidate_read_original')
    from .stokowski_trial_original import read_settlement
    record=read_settlement(publication,admission.workspace)
    provider=original.get('receipt') if original['disposition']=='complete' else record.get('provider_receipt')
    require(type(provider) is dict and all(provider.get(k)==v for k,v in original['intent'].items()),
            'normal_candidate_read_provider')
    raw=provider['author_workspace_receipt'].encode('ascii');key=sha256(raw).hexdigest()
    saved=_read(admission.workspace,admission.workspace_directory,key)
    identity={k:original[k] for k in ('issue_id','identifier','workspace','scope','run','attempt','intent')}
    require(saved['binding']==binding and saved['provider']==provider
        and saved['intent']['original_sha256']==digest(identity)
        and saved['intent']['provider_sha256']==digest(provider),'normal_candidate_read_changed')
    proof=StockNativeAuthorProof(**provider['stock_author_proof'])
    require(stock_author_proof_matches(proof,port.route,stage,provider['invocation'],provider['session_id']),
            'normal_candidate_read_stock_proof')
    writer=restore_native_author_receipt(raw,route=port.route,operation=proof.invocation,session_id=proof.thread_id)
    verify_author_candidate(admission.workspace,stage,port.route,writer,binding)
    tree=_git(publication,admission.workspace,'rev-parse',binding['candidate']+'^{tree}')
    return NativeNormalDeliveryCandidate(validated_git_publication_binding(binding),tree,
        admission.assignment.attempts[0],key,admission.workspace_directory)
