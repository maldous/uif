"""Carry an enrolled writable Author original into the normal Native roster.

This is neither a grant nor a substitute working-source marker. The scoped
runtime must reopen the protected decision and prepared placement; the normal
roster and chosen sender still own account, capability and per-turn admission.
"""
from contextvars import ContextVar
from dataclasses import dataclass, replace
from functools import wraps
import asyncio
import logging

from .native_model_adapter import Unavailable
from .stokowski_cloudflare.remote_authority import NativeAssignment
from .stokowski_cloudflare.shared_admission import NativeClaim
from .stokowski_native_author_receipt import _approved_paths
from .stokowski_native_offmenu_author_runner import _owns_investigation
from .stokowski_native_provider_runner import NativeStage, NativeStagePolicy
from .stokowski_writable_native_admission import WritableNativeAuthorAdmission

logger=logging.getLogger(__name__)


@dataclass(frozen=True)
class _ScopedAuthorSource:
    owner: object
    issue: object
    attempt: object
    task: object
    admission: WritableNativeAuthorAdmission
    claim: NativeClaim
    run: int
    attempt_number: int


_source: ContextVar[_ScopedAuthorSource | None]=ContextVar('scoped_native_author_source',default=None)


def scoped_author_admission(stage):
    """Return only this actual worker's authenticated prepared admission."""
    proof=_source.get()
    if proof is None:
        return None
    admission=proof.admission
    if (type(stage) is not NativeStage or not stage.managed
            or (stage.stage,stage.role) != ('investigate','author')
            or stage.permission_mode not in ('auto','workspace-write')
            or (stage.issue_id,stage.issue_identifier,stage.scope_sha256,stage.workspace,
                stage.run,stage.attempt)
            != (proof.issue.id,proof.issue.identifier,admission.assignment.scope_sha256,
                admission.workspace,proof.run,proof.attempt_number)
            or proof.task is not asyncio.current_task()
            or not _owns_investigation(proof.owner,stage.issue_id,proof.attempt,proof.task,project='UIF')):
        raise Unavailable('Scoped Native Author source custody changed')
    return admission


def scoped_author_source(stage):
    admission=scoped_author_admission(stage)
    return None if admission is None else admission.assignment.source


def install_scoped_author_permission(orchestration, publication, *, composition,
                                    stage_policies, managed_projects):
    """Install an effect-free adapter after the successfully enrolled roster.

    Only the existing managed canonical UIF Author state is covered. Other
    projects, stages and legacy workflows keep their configured permissions.
    """
    from .stokowski_cloudflare.native_composition import NativeComposition

    policy=stage_policies.get('investigate') if type(stage_policies) is dict else None
    if (type(managed_projects) is not frozenset or 'UIF' not in managed_projects
            or type(policy) is not NativeStagePolicy or policy.role!='author' or policy.legacy):
        return False
    if (type(composition) is not NativeComposition
            or not callable(getattr(composition,'resolve_writable_author_admission',None))):
        raise ValueError('Scoped Author permission requires the enrolled writable runtime')
    native_worker=orchestration.Orchestrator._run_worker
    native_run=orchestration.run_turn
    active=ContextVar('scoped_author_permission_worker',default=None)

    @wraps(native_worker)
    async def worker(owner,issue,attempt):
        token=active.set((owner,issue,attempt,asyncio.current_task()))
        try:return await native_worker(owner,issue,attempt)
        finally:active.reset(token)

    @wraps(native_run)
    async def run(runner_type,claude_cfg,hooks_cfg,prompt,workspace_path,issue,attempt,
                  on_event=None,on_pid=None,env=None):
        selected=active.get()
        if (selected is None or selected[0].project_name!='UIF'
                or attempt.state_name!='investigate' or runner_type!='codex'
                or claude_cfg.permission_mode not in ('plan','auto','workspace-write')):
            return await native_run(runner_type,claude_cfg,hooks_cfg,prompt,workspace_path,
                issue,attempt,on_event=on_event,on_pid=on_pid,env=env)
        owner,registered_issue,registered_attempt,task=selected
        pair=composition._running.get()
        if pair is None:
            return await native_run(runner_type,claude_cfg,hooks_cfg,prompt,workspace_path,
                issue,attempt,on_event=on_event,on_pid=on_pid,env=env)
        # Core rereads the issue in its worker prologue and replaces the Python
        # object after checking its canonical scope. It may then move Ready to
        # In Progress. Bind the immutable issue input, not that object/state.
        if ((registered_issue.id,registered_issue.identifier,publication.scope(registered_issue))
                != (issue.id,issue.identifier,publication.scope(issue))
                or registered_attempt is not attempt
                or task is not asyncio.current_task()
                or not _owns_investigation(owner,issue.id,attempt,task,project='UIF')
                or str(workspace_path)!=attempt.workspace_path
                or type(pair) is not tuple or len(pair)!=2
                or type(pair[0]) is not NativeAssignment or type(pair[1]) is not NativeClaim):
            raise Unavailable('Scoped Native Author worker custody changed')
        actual_owner,loop=composition.ordinary_native_broker()._owner('UIF')
        state=owner._states_for(issue).get('investigate')
        if (actual_owner is not owner or asyncio.get_running_loop() is not loop
                or state is None or state.type!='agent' or state.runner!=runner_type
                or state.session!='fresh' or state.publication
                or getattr(state,'admission_review',False)
                or getattr(state.hooks,'on_stage_enter',None) or hooks_cfg.before_run):
            raise Unavailable('Scoped Native Author configured stage changed')
        # current() authenticates the live same-original fence. The resolver
        # independently reopens its retained Control decision and placement;
        # a bare context tuple or model label cannot grant writable mode.
        claim=composition.current(issue.id)
        admission=composition.resolve_writable_author_admission(claim)
        if admission is None:
            return await native_run(runner_type,claude_cfg,hooks_cfg,prompt,workspace_path,
                issue,attempt,on_event=on_event,on_pid=on_pid,env=env)
        if (type(admission) is not WritableNativeAuthorAdmission or type(claim) is not NativeClaim
                or admission.assignment!=pair[0] or claim.lease.fence!=pair[1].lease.fence
                or claim.attempt_id!=pair[1].attempt_id or claim.project!='UIF'
                or admission.project!='UIF' or admission.issue_identifier!=issue.identifier
                or admission.assignment.scope.key.issue_id!=issue.id
                or admission.assignment.scope_sha256!=publication.scope(issue)
                or admission.assignment.source.repository!='maldous/uif'
                or admission.assignment.source.branch!='develop'
                or admission.workspace!=workspace_path
                or workspace_path.resolve(strict=True)!=workspace_path
                or _approved_paths(admission.approved_paths)!=admission.approved_paths):
            raise Unavailable('Scoped Native Author writable original changed')
        directory=workspace_path.stat(follow_symlinks=False)
        if (directory.st_dev,directory.st_ino)!=admission.workspace_directory:
            raise Unavailable('Scoped Native Author prepared directory changed')
        run_number=owner._issue_state_runs.get(issue.id,1)
        proof=_ScopedAuthorSource(owner,issue,attempt,task,admission,claim,run_number,attempt.attempt or 0)
        token=_source.set(proof)
        try:
            configured=replace(claude_cfg,permission_mode='auto')
            logger.info('Scoped UIF Author using workspace-write issue=%s run=%s',issue.identifier,run_number)
            return await native_run(runner_type,configured,hooks_cfg,prompt,workspace_path,
                issue,attempt,on_event=on_event,on_pid=on_pid,env=env)
        finally:_source.reset(token)

    orchestration.Orchestrator._run_worker=worker
    orchestration.run_turn=run
    return True
