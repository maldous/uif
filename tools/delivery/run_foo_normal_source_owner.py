"""Start the enrolled source publisher; it never executes Git as root."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import socket
import stat
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from uif.effect_authority import SourcePin, pinned_sha
from uif.handoff_store import Hold, digest, require
from uif.stokowski_cloudflare.ordinary_native_evidence_transport import bind_native_publisher_source_client
from uif.stokowski_cloudflare.ordinary_owner_transport import _read_deadline
from uif.stokowski_cloudflare.ordinary_standing_source import SourceAuthority, parse_standing_source
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_foo_admission_publication_transport import bind_control_systemd_identity
from uif.stokowski_foo_checkout_refresh_approval import bind_foo_checkout_refresh_approval
from uif.stokowski_foo_enrolled_source_refresh import ApprovedFooSourceRefresh, bind_foo_enrolled_source_refresh
from uif.stokowski_foo_normal_owner_configuration import read_foo_normal_owner_configuration
from uif.stokowski_foo_normal_source_transport import (
    bind_foo_normal_source_owner, bind_foo_source_checkout_reader, bind_foo_source_release_reader,
)


def bind_service(config, profile, pin):
    require(type(profile) is dict and set(profile) == {"schema", "installation_sha256", "release_sha256",
            "socket", "source_unit", "native_unit", "native_gid", "source_root", "approval_root",
            "publication_journal", "refresh_journal"}
            and (profile["schema"],profile["installation_sha256"],profile["release_sha256"]) ==
                ("uif.foo-normal-source-owner-profile/1", config.installation_sha256, config.release_sha256)
            and digest(profile) == pinned_sha(pin) and type(profile["native_gid"]) is int
            and profile["native_gid"] > 0, "foo_source_service_profile")
    roots = {name:Path(profile[name]) for name in ("source_root","approval_root",
             "publication_journal","refresh_journal")}
    for name,path in roots.items():
        require(path.is_absolute() and path != Path("/") and ".." not in path.parts,
                "foo_source_service_root")
        info = path.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022
                and (name not in ("publication_journal", "refresh_journal")
                     or stat.S_IMODE(info.st_mode) == 0o700), "foo_source_service_custody")
    require(all(not a.is_relative_to(b) and not b.is_relative_to(a)
                for i,a in enumerate(roots.values()) for b in list(roots.values())[i+1:]),
            "foo_source_service_separate_roots")
    endpoint = Path(profile["socket"])
    require(endpoint.is_absolute() and ".." not in endpoint.parts
            and endpoint not in {e.path for e in (config.native_workspace_endpoint,
                                                  config.publisher_endpoint,config.control_endpoint)},
            "foo_source_service_socket")
    authority = SourceAuthority("maldous/uif")
    parse_standing_source(protected_record(roots["source_root"]/"UIF.json"),"UIF",authority)
    native = bind_control_systemd_identity(profile["native_unit"])
    owner = bind_control_systemd_identity(profile["source_unit"])

    def read_approval(operation):
        op = pinned_sha(operation)
        try:
            row = protected_record(roots["approval_root"]/("approved-"+op+".json"))
        except FileNotFoundError:
            return None
        require(type(row) is dict and set(row) == {"schema","installation_sha256","operation",
                "release_sha256","predecessor_sha256","source"}
                and (row["schema"],row["installation_sha256"],row["operation"]) ==
                    ("uif.foo-approved-source-refresh/1",config.installation_sha256,op),
                "foo_source_service_approval")
        return ApprovedFooSourceRefresh(op,row["release_sha256"],row["predecessor_sha256"],
                                         SourcePin(**row["source"]))

    observe_release = bind_foo_source_release_reader(endpoint=config.native_workspace_endpoint,
        installation_sha256=config.installation_sha256, release_sha256=config.release_sha256,
        observe_native=native)
    source = bind_native_publisher_source_client(endpoint=config.native_workspace_endpoint,
                                                release_sha256=config.release_sha256)
    refresh, observe, _ = bind_foo_enrolled_source_refresh(project="UIF",authority=authority,
        source_root=roots["source_root"],source_records=None,publication_journal=roots["publication_journal"],
        refresh_journal=roots["refresh_journal"],read_approval=read_approval,observe_enrolled_source=source)
    checkout = bind_foo_source_checkout_reader(endpoint=config.native_workspace_endpoint,
        installation_sha256=config.installation_sha256, release_sha256=config.release_sha256,
        observe_native=native)
    prepare = bind_foo_checkout_refresh_approval(installation=config.installation_sha256,
        source_root=roots["source_root"], approval_root=roots["approval_root"],
        authority=authority, read_approval=read_approval, read_checkout=checkout,
        observe_release=observe_release, observe_source=source)

    async def prepare_and_refresh(witness):
        await prepare(witness)
        return await refresh(witness)

    receive = bind_foo_normal_source_owner(installation_sha256=config.installation_sha256,
        release_sha256=config.release_sha256,repository=authority.repository,
        native_uid=config.native_workspace_endpoint.uid,observe_native=native,
        observe_release=observe_release,refresh_source=prepare_and_refresh,observe_refresh=observe)
    return endpoint, owner, receive


def main():
    parser = argparse.ArgumentParser()
    for argument in ("configuration","profile"):
        parser.add_argument("--"+argument,type=Path,required=True)
        parser.add_argument("--"+argument+"-sha256",required=True)
    parser.add_argument("--check",action="store_true")
    args=parser.parse_args()
    config=read_foo_normal_owner_configuration(args.configuration,args.configuration_sha256)
    profile=protected_record(args.profile)
    endpoint,owner,receive=bind_service(config,profile,args.profile_sha256)
    if args.check:
        print(json.dumps({"status":"source-owner-configured","effects":False}))
        return
    require(os.getresuid()==(0,0,0) and os.environ.get("LISTEN_PID")==str(os.getpid())
            and os.environ.get("LISTEN_FDS")=="1" and owner().pid==os.getpid(),
            "foo_source_service_owner")
    directory, node=endpoint.parent.lstat(),endpoint.lstat()
    require(stat.S_ISDIR(directory.st_mode) and stat.S_ISSOCK(node.st_mode)
            and (directory.st_uid,directory.st_gid,stat.S_IMODE(directory.st_mode)) ==
                (0,profile["native_gid"],0o710)
            and (node.st_uid,node.st_gid,stat.S_IMODE(node.st_mode)) ==
                (0,profile["native_gid"],0o660), "foo_source_service_socket_owner")

    async def run(server):
        while True:
            connection,_=await asyncio.to_thread(server.accept)
            with connection:
                try:
                    raw=await asyncio.to_thread(_read_deadline,connection,5,limit=4096)
                    reply=await receive(connection,raw)
                    connection.settimeout(5)
                    await asyncio.to_thread(connection.sendall,reply)
                except (Hold,OSError,ValueError,KeyError,TypeError,TimeoutError):
                    pass
    with socket.socket(fileno=3) as server:
        require(server.family==socket.AF_UNIX and server.type==socket.SOCK_STREAM
                and server.getsockname()==str(endpoint)
                and server.getsockopt(socket.SOL_SOCKET,socket.SO_ACCEPTCONN),
                "foo_source_service_inherited_socket")
        asyncio.run(run(server))


if __name__=="__main__":
    main()
