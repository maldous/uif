"""Verify the enrolled private writer using the exact ordinary Author grant."""
import asyncio
from dataclasses import dataclass
import hashlib
from pathlib import Path
import os
import stat
import subprocess
from uuid import UUID

from .effect_authority import pinned_sha
from .handoff_store import require
from .provider_pool import ProviderRoute
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity
from .stokowski_native_author_receipt import PreparedAuthorWorkspace
from .stokowski_stock_author_grant import StockAuthorGrant
from .stokowski_stock_launch_boundary import verify_stock_writer_launch_directory
from .stokowski_stock_thread_tools import StockThreadToolEvidence, StockThreadToolPolicy


@dataclass(frozen=True)
class OrdinaryStockHost:
    release: str
    uid: int
    gid: int
    build_sha256: str
    policy_sha256: str
    workspace_root: Path
    policy: Path
    profile: Path
    binary: Path
    socket: Path


def _regular_digest(path,uid,mode,expected):
    before=path.lstat()
    if (not stat.S_ISREG(before.st_mode) or before.st_uid!=uid
            or stat.S_IMODE(before.st_mode)!=mode or before.st_nlink!=1):
        return False
    with path.open("rb") as stream:
        observed=hashlib.file_digest(stream,"sha256").hexdigest()
    after=path.lstat()
    return observed==expected and (before.st_dev,before.st_ino,before.st_mtime_ns,before.st_size)==(
        after.st_dev,after.st_ino,after.st_mtime_ns,after.st_size)


def bind_ordinary_stock_host_observer(config):
    """Observe the current incarnation, not an install-time PID or an issue pair."""
    import re
    require(type(config) is OrdinaryStockHost and type(config.release) is str
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*",config.release)
            and all(type(v) is int and v>0 for v in (config.uid,config.gid))
            and all(isinstance(p,Path) and p.is_absolute() and ".." not in p.parts for p in
                    (config.workspace_root,config.policy,config.profile,config.binary,config.socket)),
            "ordinary_stock_host_binding")
    build,policy=pinned_sha(config.build_sha256),pinned_sha(config.policy_sha256)
    def selected():
        fields=("MainPID","InvocationID","User","Group","ActiveState","ProtectHome","NoNewPrivileges")
        argv=["/usr/bin/systemctl","show",config.release+".service"]
        for field in fields: argv.extend(("-p",field))
        d=dict(x.split("=",1) for x in subprocess.check_output(argv,text=True,timeout=5).splitlines())
        require(set(d)==set(fields) and all(d[k]==v for k,v in
            {"User":str(config.uid),"Group":str(config.gid),"ActiveState":"active",
             "ProtectHome":"yes","NoNewPrivileges":"yes"}.items()),"ordinary_stock_host_unit")
        return ControlProcessIdentity(int(d["MainPID"]),d["InvocationID"])

    def observe(peer_pid):
        identity=selected()
        require(type(peer_pid) is int and peer_pid==identity.pid,"ordinary_stock_host_peer")
        for parent in config.policy.parents:
            info=parent.lstat()
            require(stat.S_ISDIR(info.st_mode) and info.st_uid==0 and not info.st_mode&0o022,
                    "ordinary_stock_host_policy_directory")
        require(_regular_digest(config.policy,0,0o444,policy),"ordinary_stock_host_policy")
        info=config.profile.lstat()
        target=(config.profile/"config.toml").lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid==config.uid and stat.S_IMODE(info.st_mode)==0o700
                and stat.S_ISREG(target.st_mode) and target.st_uid==config.uid
                and stat.S_IMODE(target.st_mode)==0o400 and target.st_size==0 and target.st_nlink==1,
                "ordinary_stock_host_mount_target")
        proc=Path(f"/proc/{peer_pid}")
        require(_regular_digest(proc/"root"/str(config.profile).lstrip("/")/"config.toml",0,0o444,policy),
                "ordinary_stock_host_mounted_policy")
        with (proc/"exe").open("rb") as stream:
            require(hashlib.file_digest(stream,"sha256").hexdigest()==build,"ordinary_stock_host_binary")
        args=[str(config.binary),"-c",'forced_login_method="chatgpt"',"-c",
              'cli_auth_credentials_store="file"',"app-server","--listen","unix://"+str(config.socket)]
        require((proc/"cmdline").read_bytes().split(b"\0")==[*(x.encode() for x in args),b""],
                "ordinary_stock_host_command")
        status=dict(x.split(":",1) for x in (proc/"status").read_text().splitlines() if ":" in x)
        cwd=verify_stock_writer_launch_directory(config.release).stat()
        visible=(proc/"cwd").stat()
        require(status.get("Uid","").split()==[str(config.uid)]*4
                and status.get("Gid","").split()==[str(config.gid)]*4
                and status.get("NoNewPrivs","").strip()=="1"
                and (cwd.st_dev,cwd.st_ino)==(visible.st_dev,visible.st_ino)
                and selected()==identity,"ordinary_stock_host_invocation_changed")
        return identity
    return observe


def bind_foo_ordinary_stock_policy(*, config, route, read_author_grant, thread_tool_policy, observe_host=None):
    require(type(config) is OrdinaryStockHost and type(route) is ProviderRoute
            and route.roles==frozenset({"author"}) and callable(read_author_grant)
            and type(thread_tool_policy) is StockThreadToolPolicy,"foo_ordinary_stock_policy_binding")
    physical=observe_host or bind_ordinary_stock_host_observer(config)

    def workspace(prepared,pid):
        selected=physical(pid)
        here=prepared.workspace.lstat()
        there=(Path(f"/proc/{pid}/root")/str(prepared.workspace).lstrip("/")).stat()
        require(type(selected) is ControlProcessIdentity and selected.pid==pid
                and stat.S_ISDIR(here.st_mode) and here.st_uid==config.uid and stat.S_IMODE(here.st_mode)==0o700
                and prepared.workspace.resolve(strict=True)==prepared.workspace
                and (here.st_dev,here.st_ino)==prepared.directory==(there.st_dev,there.st_ino),
                "foo_ordinary_stock_workspace")
        return selected

    async def verify(prepared,peer_pid,*,thread_tools=None):
        if (type(prepared) is not PreparedAuthorWorkspace or prepared.route!=route
                or prepared.workspace.parent!=config.workspace_root or prepared.stage.workspace!=prepared.workspace
                or prepared.workspace.name!=prepared.stage.issue_identifier
                or prepared.workspace_exclusive is not True or prepared.sandbox_workspace_write is not True):
            return False
        try:
            physical_original=await asyncio.to_thread(workspace,prepared,peer_pid)
            grant=await read_author_grant(prepared.stage,prepared.turn)
            if (type(grant) is not StockAuthorGrant or (grant.stage,grant.turn,grant.route)!=(
                    prepared.stage,prepared.turn,route)):
                return False
            authority=grant.authority
            if (authority.operation!=prepared.turn.invocation or authority.source_base_commit!=prepared.base_commit
                    or authority.workspace_directory!=prepared.directory or authority.workspace_exclusive is not True
                    or authority.sandbox_workspace_write is not True
                    or authority.approved_paths!=tuple(item.path for item in prepared.preimage)):
                return False
            if thread_tools is not None and (type(thread_tools) is not StockThreadToolEvidence
                    or str(UUID(thread_tools.thread_id))!=thread_tools.thread_id
                    or thread_tools.workspace!=str(prepared.workspace)
                    or type(thread_tools.disabled_features) is not frozenset
                    or not thread_tool_policy.disabled_features<=thread_tools.disabled_features
                    or type(thread_tools.disabled_hook_count) is not int or thread_tools.disabled_hook_count<0):
                return False
            return (await asyncio.to_thread(workspace,prepared,peer_pid)==physical_original
                    and await read_author_grant(prepared.stage,prepared.turn)==grant)
        except (OSError,ValueError,TypeError,KeyError,AttributeError,RuntimeError,subprocess.SubprocessError):
            return False
    return verify
