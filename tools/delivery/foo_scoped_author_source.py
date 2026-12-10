"""Immutable Foo factory adapter for a genuine Root-prepared Author source.

Install this reviewed source outside the canonical UIF Python package. The
canonical route owner remains unchanged and still evaluates every request.
No working-source file, issue comment or publication receipt is manufactured.
"""
from dataclasses import replace
from functools import wraps
import os
import json
from pathlib import Path
import stat

from uif.native_model_adapter import Unavailable
from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner
from uif.stokowski_scoped_author_permission import scoped_author_admission
from uif.stokowski_native_provider_runner import NativeStage


def _state_namespace(admission):
    """Prepare the actual normal metadata namespace beneath the verified inode."""
    workspace=admission.workspace
    fd=os.open(workspace,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
    try:
        root=os.fstat(fd)
        if (root.st_dev,root.st_ino)!=admission.workspace_directory or root.st_uid!=os.geteuid():
            raise Unavailable('Scoped Root source workspace changed')
        try:
            os.mkdir('.stokowski',0o700,dir_fd=fd)
        except FileExistsError:
            pass
        else:
            os.fsync(fd)
        child=os.open('.stokowski',os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=fd)
        try:
            info=os.fstat(child)
            if not stat.S_ISDIR(info.st_mode) or info.st_uid!=root.st_uid or info.st_mode&0o022:
                raise Unavailable('Scoped Root source metadata custody changed')
        finally:os.close(child)
        current=workspace.stat(follow_symlinks=False)
        if (current.st_dev,current.st_ino)!=(root.st_dev,root.st_ino):
            raise Unavailable('Scoped Root source workspace changed')
    finally:os.close(fd)


class _RootSourceView:
    def __init__(self,publication,stage,admission):
        self._publication=publication
        self._stage=stage
        self._admission=admission

    def __getattr__(self,name):return getattr(self._publication,name)

    def _read_working_source(self,path):
        admission=scoped_author_admission(self._stage)
        if admission!=self._admission or path!=admission.workspace:
            raise Unavailable('Scoped Root source original changed')
        try:
            # Existing metadata is authoritative: never hide, replace or
            # reinterpret a persisted Core source record, even if malformed.
            return self._publication._read_working_source(path)
        except FileNotFoundError:
            source=admission.assignment.source
            # This transient read-contract projection describes the actual
            # independently approved and observed prepared placement. It
            # explicitly names its Root provenance and invents no Core
            # source-comment identity or human-context evidence.
            return {'source_observation_schema':'uif.root-writable-source-observation/1',
                'source_observation_authority':'enrolled-Control-decision-and-Native-placement',
                'placement_sha256':admission.placement_sha256,
                'phase':'prepared','issue_id':self._stage.issue_id,
                'scope_sha256':self._stage.scope_sha256,'run':self._stage.run,
                'selection':{'repo':source.repository,'ref':'refs/heads/'+source.branch,
                             'commit':source.head}}


def _install_source_view():
    native_bind=OrdinaryRouteOwner.bind
    if getattr(native_bind,'_scoped_root_source_view',False):return

    @wraps(native_bind)
    def bind(owner,publication,**options):
        ordinary=native_bind(owner,publication,**options)
        async def observe(stage):
            admission=scoped_author_admission(stage)
            if admission is None:return await ordinary(stage)
            _state_namespace(admission)
            # Invoke the real canonical owner, including any subsequently
            # authored and accepted launch checks, with only this typed view.
            return await native_bind(owner,_RootSourceView(publication,stage,admission),**options)(stage)
        return observe
    bind._scoped_root_source_view=True
    OrdinaryRouteOwner.bind=bind



def _scoped_prompt(prompt,runner,cfg,workspace,issue,attempt):
    """Describe only the live typed Root grant already proven by permission."""
    if runner!='codex' or cfg.permission_mode not in ('auto','workspace-write'):
        return prompt
    prefix='## Current native controller stage binding\n'
    if not prompt.startswith(prefix):return prompt
    try:binding=json.loads(prompt[len(prefix):].split('\n',1)[0])
    except (ValueError,TypeError):raise Unavailable('Scoped Author prompt binding is malformed')
    if binding.get('project')!='UIF' or binding.get('stage')!='investigate':return prompt
    stage=NativeStage(issue.id,issue.identifier,'investigate','author',binding.get('run'),
        attempt.attempt or 0,binding.get('scope_sha256'),cfg.permission_mode,Path(workspace),managed=True)
    admission=scoped_author_admission(stage)
    if admission is None:return prompt  # Unselected legacy work retains its inputs.
    info=admission.workspace.stat(follow_symlinks=False)
    if (admission.workspace.resolve(strict=True)!=admission.workspace
            or (info.st_dev,info.st_ino)!=admission.workspace_directory
            or binding.get('issue_uuid')!=issue.id or binding.get('identifier')!=issue.identifier):
        raise Unavailable('Scoped Author prompt placement changed')
    source=admission.assignment.source
    observed={'schema':'uif.scoped-author-effective-input/1','issue_id':issue.id,
        'identifier':issue.identifier,'scope_sha256':stage.scope_sha256,'stage':'investigate',
        'run':stage.run,'attempt':stage.attempt,'effective_permission_mode':cfg.permission_mode,
        'workspace':str(admission.workspace),'workspace_directory':list(admission.workspace_directory),
        'approved_relative_paths':list(admission.approved_paths),'repository':source.repository,
        'integration_branch':source.branch,'prepared_commit':source.head,'prepared_tree':source.tree,
        'placement_sha256':admission.placement_sha256,
        'authority':'existing enrolled Control writable decision and verified Native placement'}
    task={'title':issue.title,'description':issue.description or ''}
    return prompt+('\n\n## Effective enrolled Author input\n'+json.dumps(observed,sort_keys=True)
        +'\nThe earlier configured plan declaration describes workflow configuration. '
        'For THIS exact Author invocation, the enrolled owner has verified workspace-write '
        'at the prepared source and inode above. Make product changes only to the exact '
        'approved relative paths. This input describes the existing grant; it creates no '
        'new authority. Keep all other sandbox, source, custody and lifecycle checks. '
        'Do not write Git metadata, switch/reset/fetch source, access '
        'credentials or perform network, publication, deployment, acceptance or Linear '
        'state changes. The existing controller owns those separately. Run relevant '
        'available local checks; report unavailable evidence honestly. Return the normal '
        'structured stage report, including remaining original requirements. A completed '
        'Author stage is not deployed or accepted delivery.\n'
        +'\n## Exact current Linear user task\n'+json.dumps(task,ensure_ascii=False,sort_keys=True)+'\n')


def _install_prompt_view(orchestration):
    previous=orchestration.run_turn
    if getattr(previous,'_scoped_root_prompt_view',False):return previous
    @wraps(previous)
    async def run(runner,cfg,hooks,prompt,workspace,issue,attempt,on_event=None,on_pid=None,env=None):
        grounded=_scoped_prompt(prompt,runner,cfg,workspace,issue,attempt)
        return await previous(runner,cfg,hooks,grounded,workspace,issue,attempt,
            on_event=on_event,on_pid=on_pid,env=env)
    run._scoped_root_prompt_view=True
    orchestration.run_turn=run
    return run

def bind_scoped_source_ports(ports):
    """Wrap only the already-enrolled Foo post-roster permission installer."""
    from uif.stokowski_foo_author_runtime import FooAuthorRuntimePorts
    if type(ports) is not FooAuthorRuntimePorts or not callable(ports.install_permission):
        raise ValueError('Expected the enrolled Foo scoped permission installer')
    install_permission=ports.install_permission
    def install(orchestration,publication,prepared):
        # Install inside the permission wrapper: it establishes the actual
        # typed admission and effective mode before this input is constructed.
        previous=orchestration.run_turn
        wrapper=_install_prompt_view(orchestration)
        installed=install_permission(orchestration,publication,prepared)
        if installed is not True and orchestration.run_turn is wrapper:
            orchestration.run_turn=previous
        if installed is True:_install_source_view()
        return installed
    return replace(ports,install_permission=install)
