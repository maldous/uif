"""Serve the real Foo destination verifier on the enrolled listener."""
import argparse
from pathlib import Path
import os
import socket
import stat
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"src"))
from uif.handoff_store import Hold, digest, require
from uif.stokowski_cloudflare.ordinary_owner_transport import _read_deadline
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_foo_admission_publication_transport import bind_control_systemd_identity
from uif.stokowski_foo_production_readbacks import (
    FooSelectedDestination, bind_foo_deployment_readback_owner, bind_foo_systemd_active_deployment,
)


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--profile",type=Path,required=True)
    p.add_argument("--profile-sha256",required=True)
    p.add_argument("--process-listener", action="store_true")
    p.add_argument("--check", action="store_true")
    args=p.parse_args()
    profile=protected_record(args.profile)
    require(type(profile) is dict and set(profile)=={"schema","socket","native_uid","native_unit",
            "owner_unit","destination_unit","selection_path","receipt_root","entry_path","repository"}
            and profile["schema"]=="uif.foo-deployment-readback-site/1"
            and digest(profile)==args.profile_sha256,"foo_deployment_readback_profile")
    endpoint=Path(profile["socket"])
    require(endpoint.is_absolute() and ".." not in endpoint.parts,"foo_deployment_readback_listener")
    destination=FooSelectedDestination(profile["repository"],profile["destination_unit"],
        Path(profile["selection_path"]),Path(profile["receipt_root"]),Path(profile["entry_path"]))
    reader=bind_foo_systemd_active_deployment(destination=destination)
    if args.check:
        return
    require(os.getresuid()==(0,0,0), "foo_deployment_readback_role")
    selected=bind_control_systemd_identity(profile["owner_unit"])()
    require(selected.pid==os.getpid(),"foo_deployment_readback_self")
    if args.process_listener:
        from uif.stokowski_foo_process_listener import owner_listener, OwnerEndpoint
        listener=owner_listener(OwnerEndpoint(endpoint,0),profile["native_uid"])
    else:
        require(os.environ.get("LISTEN_PID")==str(os.getpid()) and os.environ.get("LISTEN_FDS")=="1",
                "foo_deployment_readback_activation")
        listener=socket.socket(fileno=3)
    handle=bind_foo_deployment_readback_owner(native_uid=profile["native_uid"],
        observe_native=bind_control_systemd_identity(profile["native_unit"]),
        owner_invocation=selected.invocation,read_active_deployment=reader)
    with listener as server:
        node=endpoint.lstat()
        require(stat.S_ISSOCK(node.st_mode) and (node.st_uid,node.st_gid,stat.S_IMODE(node.st_mode))
                ==(0,profile["native_uid"],0o660),"foo_deployment_readback_socket_owner")
        require(server.family==socket.AF_UNIX and server.type==socket.SOCK_STREAM
                and server.getsockopt(socket.SOL_SOCKET,socket.SO_ACCEPTCONN)
                and server.getsockname()==str(endpoint),"foo_deployment_readback_listener")
        while True:
            connection,_=server.accept()
            with connection:
                try:
                    req=_read_deadline(connection,5,limit=4096)
                    connection.settimeout(5)
                    connection.sendall(handle(connection,req))
                except (Hold,OSError):
                    pass


if __name__=="__main__":
    main()
