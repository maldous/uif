"""Immutable Foo factory adapter for a genuine Root-prepared Author source.

Install this reviewed source outside the canonical UIF Python package. The
canonical route owner remains unchanged and still evaluates every request.
No working-source file, issue comment or publication receipt is manufactured.
"""
from dataclasses import replace
from functools import wraps
import os
import stat

from uif.native_model_adapter import Unavailable
from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner
from uif.stokowski_scoped_author_permission import scoped_author_admission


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


def bind_scoped_source_ports(ports):
    """Wrap only the already-enrolled Foo post-roster permission installer."""
    from uif.stokowski_foo_author_runtime import FooAuthorRuntimePorts
    if type(ports) is not FooAuthorRuntimePorts or not callable(ports.install_permission):
        raise ValueError('Expected the enrolled Foo scoped permission installer')
    install_permission=ports.install_permission
    def install(orchestration,publication,prepared):
        installed=install_permission(orchestration,publication,prepared)
        if installed is True:_install_source_view()
        return installed
    return replace(ports,install_permission=install)
