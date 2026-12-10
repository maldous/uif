"""Finish an already retired normal original on the existing Native poll loop."""
import asyncio
from dataclasses import asdict
from functools import wraps
from pathlib import Path
from .effect_authority import Completion,pinned_sha
from .handoff_store import decode,digest,require,wire
from .shared_issue_coordinator import _fence
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_cloudflare.remote_authority import _lease
from .stokowski_cloudflare.native_composition import _handoff_directory,_retained_handoff_bytes,_retain_handoff_original
from .stokowski_normal_terminal_completion import validate_normal_terminal_completion,normal_terminal_completion_sha256


_HEARTBEAT_SECONDS=30

def install_normal_terminal_release(composition,orchestration,*,read_terminal,attest_completion,
        issue_scopes,issue_identifiers,publication,journal_root,installation_sha256):
    """No new scheduler, claim, terminal write, or provider invocation.

    The fixed Control port independently rereads the retired evidence. Only an
    authenticated completion read permits Native's existing exact release API.
    A durable packet allows lost-release-ACK recovery without an active claim.
    """
    scopes={key:pinned_sha(value) for key,value in issue_scopes.items()};installation=pinned_sha(installation_sha256)
    identifiers=dict(issue_identifiers)
    require(set(identifiers)==set(scopes) and all(type(name) is str and name and '/' not in name
        and name not in {'.','..'} for name in identifiers.values()),'normal_terminal_release_identifiers')
    require(scopes and callable(getattr(publication,'read',None)) and all(callable(x) for x in (read_terminal,attest_completion))
        and not getattr(composition,'_normal_terminal_release_installed',False),'normal_terminal_release_binding')
    root=Path(journal_root)/'normal-terminal-release'
    previous=orchestration.Orchestrator._tick
    lock=asyncio.Lock()
    finished=set()
    def saved(issue_id):
        try:
            with _handoff_directory(root) as fd:raw=_retained_handoff_bytes(fd,issue_id+'.json',65536)
        except FileNotFoundError:return None
        value=decode(raw,limit=65536)
        require(raw==wire(value),'normal_terminal_release_packet_changed')
        return value
    async def keep_owned(fence,attempt,window):
        # Only the already authenticated final Publish owner is renewed. This
        # grants no provider turn, slot, new claim, source or successor rights.
        def observe():
            remote=composition.remote
            claim=remote.read_claim('UIF',fence.scope.key.issue_id,False)
            require(claim is not None and claim.lease.fence==fence and claim.attempt_id==attempt
                and remote.verify_claim(remote.identity,claim) is True
                and claim.lease.expires_at>remote.clock().timestamp(),'normal_terminal_release_claim_changed')
            if claim.lease.expires_at-remote.clock().timestamp()<window:
                renewed=remote.renew(claim)
                require(renewed.lease.fence==claim.lease.fence and renewed.attempt_id==claim.attempt_id,
                    'normal_terminal_release_renewal_changed')
                claim=renewed
            require(claim.lease.expires_at-remote.clock().timestamp()>=window,
                'normal_terminal_release_window_unavailable')
            return claim
        return await asyncio.to_thread(observe)
    async def with_lease(owner,fence,attempt,operation):
        # One operation-scoped heartbeat, never a second admission scheduler.
        # All receiver/file/process ports run off-loop or asynchronously so
        # renewal and Control's independent Native callback remain runnable.
        stop=asyncio.Event()
        async def pulse():
            while True:
                try:
                    await asyncio.wait_for(stop.wait(),_HEARTBEAT_SECONDS)
                    return
                except asyncio.TimeoutError:
                    require(owner.pool is None or not owner.pool.is_paused('UIF'),
                        'normal_terminal_release_paused')
                    await keep_owned(fence,attempt,180)
        work=asyncio.create_task(operation)
        heartbeat=asyncio.create_task(pulse())
        try:
            done,_=await asyncio.wait((work,heartbeat),return_when=asyncio.FIRST_COMPLETED)
            if heartbeat in done:
                await heartbeat
                raise RuntimeError('normal_terminal_release_heartbeat_ended')
            return await work
        finally:
            stop.set()
            if not work.done():work.cancel()
            await asyncio.gather(work,heartbeat,return_exceptions=True)
    async def finish(owner,issue_id,scope):
        require(scopes.get(issue_id)==scope,'normal_terminal_release_scope')
        if issue_id in finished:return
        hint=OrdinaryAdmissionCandidate('UIF',issue_id,scope)
        packet=await asyncio.to_thread(saved,issue_id)
        if packet is None:
            if issue_id in owner.running or issue_id in owner.claimed or issue_id in owner._slot_held:
                return
            task=owner._tasks.get(issue_id)
            if task is not None and not task.done():return
            # A retired issue is absent from normal active intake after restart.
            # Read only this Root-named checkpoint before spending tracker/API
            # reads; never create ephemeral Core.completed to make it eligible.
            path=owner.cfg.workspace.resolved_root().resolve(strict=True)/identifiers[issue_id]
            record=await asyncio.to_thread(publication.read,path,Path('.stokowski/settlement.json'))
            if not (type(record) is dict and record.get('phase')=='complete'
                    and record.get('terminal_retired') is True and record.get('state')=='publish'):
                return
            from .stokowski_native_terminal_settlement import NativeTerminalOriginal,NativeTerminalReceipt
            original=NativeTerminalOriginal(**record['native_terminal_original'])
            retained=NativeTerminalReceipt(**record['native_terminal_receipt'])
            require((original.project,original.issue_id,original.issue_identifier,original.scope_sha256)
                ==('UIF',issue_id,identifiers[issue_id],scope)
                and record.get('issue_id')==issue_id and record.get('scope_sha256')==scope
                and retained.operation==original.operation and retained.original_sha256==digest(asdict(original))
                and retained.outcome=='applied','normal_terminal_release_retired_record')
            issue=await owner._ensure_linear_client().fetch_issue(issue_id,owner.cfg.tracker.project_slug)
            require(issue is not None and (issue.id,issue.identifier,issue.state)==
                (issue_id,identifiers[issue_id],original.target_state) and publication.scope(issue)==scope,
                'normal_terminal_release_retired_issue_changed')
            proof=await asyncio.to_thread(composition.normal_delivery_proof,issue_id)
            if proof is None:
                restore=getattr(composition,'request_normal_delivery_restore',None)
                require(callable(restore),'normal_terminal_release_restorer_unavailable')
                # This enrolled port observes the existing Control original and
                # Root placement off-loop. It cannot dispatch/reclaim an Author.
                restore(owner,issue,scope)
                return
            await keep_owned(proof.claim.lease.fence,dict(proof.stage_attempts)['publish'],180)
            capture=await with_lease(owner,proof.claim.lease.fence,dict(proof.stage_attempts)['publish'],read_terminal(hint))
            validate_normal_terminal_completion(capture,proof)
            expected=normal_terminal_completion_sha256(capture)
            require(proof.installation_sha256==installation,'normal_terminal_release_installation_changed')
            claim=await keep_owned(proof.claim.lease.fence,dict(proof.stage_attempts)['publish'],210)
            first=composition._normal_deliveries[issue_id][2].assignment
            packet={'schema':'uif.normal-terminal-release-original/1','issue_id':issue_id,'scope_sha256':scope,
                'installation_sha256':installation,'lease':asdict(claim.lease),'attempt_id':claim.attempt_id,
                'completion':{'fence':asdict(claim.lease.fence),'accepted':True,'receipt_sha256':expected},
                'workspace':str(proof.workspace),'workspace_directory':list(proof.workspace_directory),
                'issue_identifier':proof.candidate.binding.issue,'claim_request_id':first.claim(composition.remote.identity).request_id}
            await asyncio.to_thread(_retain_handoff_original,root,issue_id+'.json',wire(packet),65536)
        require(type(packet) is dict and set(packet)=={'schema','issue_id','scope_sha256','installation_sha256',
            'lease','attempt_id','completion','workspace','workspace_directory','issue_identifier','claim_request_id'}
            and packet['schema']=='uif.normal-terminal-release-original/1'
            and packet['issue_id']==issue_id and packet['scope_sha256']==scope
            and packet['installation_sha256']==installation,'normal_terminal_release_packet_changed')
        lease=_lease(packet['lease']);completion=Completion(_fence(packet['completion']['fence']),
            packet['completion']['accepted'],packet['completion']['receipt_sha256'])
        require(completion.accepted is True and completion.fence==lease.fence
            and completion.fence.scope.key.issue_id==issue_id
            and completion.fence.owner_session==composition.remote.identity.session_id,
            'normal_terminal_release_completion_changed')
        path=Path(packet['workspace']);info=path.lstat()
        require(path.resolve(strict=True)==path and path==owner.cfg.workspace.resolved_root().resolve(strict=True)/packet['issue_identifier']
            and [info.st_dev,info.st_ino]==packet['workspace_directory'],'normal_terminal_release_workspace_changed')
        body={'current':asdict(lease)}
        observed=await asyncio.to_thread(composition.remote.transport.request,'/v1/completion/read',body,allow_absent=True)
        if observed is None:
            await keep_owned(lease.fence,packet['attempt_id'],210)
            require(owner.pool is None or not owner.pool.is_paused('UIF'),'normal_terminal_release_paused')
            result=await with_lease(owner,lease.fence,packet['attempt_id'],
                asyncio.to_thread(attest_completion,hint,completion.receipt_sha256))
            require(result=={'completion':asdict(completion)},'normal_terminal_control_unconfirmed')
            observed=await asyncio.to_thread(composition.remote.transport.request,'/v1/completion/read',body,allow_absent=True)
        require(observed==asdict(completion),'normal_terminal_release_completion_unverified')
        require(owner.pool is None or not owner.pool.is_paused('UIF'),'normal_terminal_release_paused')
        directory=path/'.git/uif-original-effects';key=pinned_sha(packet['claim_request_id'])
        await asyncio.to_thread(_retain_handoff_original,directory,key+'.settled',wire(asdict(lease)),8192)
        receipt=await asyncio.to_thread(composition.remote.release,completion)
        require(receipt.completion==completion,'normal_terminal_release_receipt_changed')
        await asyncio.to_thread(_retain_handoff_original,directory,key+'.released',wire(asdict(receipt)),16384)
        from .stokowski_normal_delivery_native import retire
        await asyncio.to_thread(retire,composition,issue_id,receipt)
        finished.add(issue_id)
    @wraps(previous)
    async def tick(owner,*args,**kwargs):
        result=await previous(owner,*args,**kwargs)
        if (owner.project_name!='UIF' or lock.locked()
                or owner.pool is not None and owner.pool.is_paused('UIF')):return result
        async with lock:
            for issue_id,scope in scopes.items():
                try:await finish(owner,issue_id,scope)
                except asyncio.CancelledError:raise
                except (OSError,ValueError,RuntimeError,KeyError,TypeError):
                    # The actual original remains held. No report, state write,
                    # alternate completion, claim or provider retry is created.
                    continue
        return result
    orchestration.Orchestrator._tick=tick
    composition._normal_terminal_release_installed=True
    return finish
