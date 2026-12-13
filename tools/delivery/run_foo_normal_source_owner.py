"""Start the enrolled source publisher; it never executes Git as root."""
import argparse
import asyncio
import json
import os
import re
from pathlib import Path
import socket
import stat
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from uif.effect_authority import SourcePin, pinned_sha
from uif.stokowski_foo_writer_barrier import guard_send
from uif.handoff_store import Hold, digest, require, wire
from uif.stokowski_cloudflare.ordinary_native_evidence_transport import bind_native_publisher_source_client
from uif.stokowski_cloudflare.ordinary_owner_transport import _read_deadline
from uif.stokowski_cloudflare.ordinary_standing_source import (
    INITIAL_SCHEMA, MAINTENANCE_SCHEMA, SourceAuthority, parse_standing_source,
)
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_foo_admission_publication_transport import bind_control_systemd_identity
from uif.stokowski_foo_checkout_refresh_approval import bind_foo_checkout_refresh_approval
from uif.stokowski_foo_enrolled_source_refresh import ApprovedFooSourceRefresh, bind_foo_enrolled_source_refresh
from uif.stokowski_foo_normal_owner_configuration import read_foo_normal_owner_configuration
from uif.stokowski_foo_normal_source_transport import (
    bind_foo_normal_source_owner, bind_foo_source_checkout_reader, bind_foo_source_release_reader,
)


def bind_first_standing_source(*, config, source_root, approval_root, journal_root,
                               observe_source, verify_configuration):
    """Consume an operator-retained exact first transition; never synthesize release proof.

    The existing source approval root holds first-standing-source.json. Its plan
    and stage pins must already be adopted and live-validated by metadata. The
    same source-root lock as the normal publisher serializes pointer replacement.
    A durable original fences every subsequent first transition, including retry
    after a lost reply. Normal publications permanently exclude this path.
    """
    import fcntl
    from dataclasses import asdict
    from tempfile import NamedTemporaryFile
    from uif.stokowski_foo_checkout_refresh_approval import _retain
    from uif.stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
    from uif.stokowski_foo_plan_ready import Selection

    authority = SourceAuthority('maldous/uif')
    approval_path = approval_root / 'first-standing-source.json'
    original_path = journal_root / 'first-standing-source.original'
    selected = source_root / 'UIF.json'

    def bootstrap(selection, verify_selection):
        with guard_send():
            return guarded_bootstrap(selection, verify_selection)

    def guarded_bootstrap(selection, verify_selection):
        require(type(selection) is Selection and selection.installation == config.installation_sha256
                and selection.project == 'UIF', 'foo_first_source_selection')
        try:
            row = protected_record(approval_path)
        except FileNotFoundError:
            return False
        require(type(row) is dict and set(row) == {'schema', 'installation_sha256',
                'release_sha256', 'selection', 'predecessor_sha256', 'source'}
                and row['schema'] == 'uif.foo-approved-first-standing-source/1'
                and (row['installation_sha256'], row['release_sha256'], row['selection']) ==
                    (config.installation_sha256, config.release_sha256, asdict(selection)),
                'foo_first_source_approval')
        source = SourcePin(**row['source'])
        target = {'schema': 'uif.ordinary-standing-source/1', 'project': 'UIF', 'source': asdict(source)}
        parse_standing_source(target, 'UIF', authority)
        require(digest(asdict(source)) == selection.source, 'foo_first_source_pin')
        predecessor = pinned_sha(row['predecessor_sha256'])
        require(os.getresuid() == (0, 0, 0), 'foo_first_source_owner')
        fd = os.open(source_root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            info = os.fstat(fd)
            require(source_root.resolve(strict=True) == source_root and source_root.stat() == info
                    and info.st_uid == 0 and not info.st_mode & 0o022,
                    'foo_first_source_custody')
            verify_configuration()
            verify_selection()
            previous = protected_record(selected)
            parse_standing_source(previous, 'UIF', authority)
            require(previous['schema'] == 'uif.ordinary-standing-source/1', 'foo_first_source_published')
            # A prior normal publication or ambiguous intent cannot be bypassed.
            require(not any(name.endswith(('.publish-intent', '.published'))
                            for name in os.listdir(journal_root)), 'foo_first_source_published')
            try:
                original = protected_record(original_path)
            except FileNotFoundError:
                original = None
            require(original is None or original == row, 'foo_first_source_original')
            if original is not None and previous == target:
                return True
            require(digest(previous) == predecessor, 'foo_first_source_predecessor')
            current = observe_source(source)
            require(type(current) is CurrentOrdinarySource and current.source == source
                    and current.current_develop == source.base, 'foo_first_source_current')
            pinned_sha(current.bundle_sha256)
            require(protected_record(approval_path) == row and protected_record(selected) == previous,
                    'foo_first_source_changed')
            verify_configuration()
            verify_selection()
            _retain(journal_root, original_path.name, wire(row))
            require(protected_record(original_path) == row, 'foo_first_source_original')
            prior_info = selected.lstat()
            require(stat.S_ISREG(prior_info.st_mode) and prior_info.st_uid == 0
                    and prior_info.st_nlink == 1 and not prior_info.st_mode & 0o022,
                    'foo_first_source_custody')
            with NamedTemporaryFile(dir=source_root, prefix='.first-source-', delete=False) as temp:
                try:
                    temp.write(wire(target)); temp.flush()
                    os.fchown(temp.fileno(), prior_info.st_uid, prior_info.st_gid)
                    os.fchmod(temp.fileno(), stat.S_IMODE(prior_info.st_mode))
                    os.fsync(temp.fileno())
                    require(selected.lstat() == prior_info and protected_record(selected) == previous
                            and protected_record(approval_path) == row
                            and observe_source(source) == current, 'foo_first_source_changed')
                    verify_configuration()
                    verify_selection()
                    os.replace(temp.name, selected)
                    os.fsync(fd)
                finally:
                    Path(temp.name).unlink(missing_ok=True)
            require(protected_record(selected) == target, 'foo_first_source_readback')
            return True
        finally:
            os.close(fd)

    return bootstrap



def bind_initial_standing_queue(*, source_root, journal_root, event_root,
                                select_standing_source, site, verify_configuration):
    """Retry paired initial approvals on the real standing source, never bootstrap it."""
    from dataclasses import asdict
    from uif.stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource

    def snapshot():
        verify_configuration()
        row = protected_record(source_root / 'UIF.json')
        if (any(re.fullmatch(r'[a-f0-9]{64}\.(notice|delivered)', name)
                for name in os.listdir(event_root))
                or row.get('schema') not in (INITIAL_SCHEMA, MAINTENANCE_SCHEMA)
                or any(name.endswith(('.publish-intent', '.published'))
                       for name in os.listdir(journal_root))):
            return None
        parse_standing_source(row, 'UIF', SourceAuthority('maldous/uif'))
        return row

    async def reconcile_initial():
        row = snapshot()
        if row is None:
            return 0
        # Inbox pairs and already-adopted heads are durable local evidence.
        # Do not stream the full Native source on idle or completed ticks.
        pending = False
        for hint in site.candidates():
            try:
                if site.matched_heads(hint) < 2:
                    pending = True
                    break
            except (OSError, ValueError, KeyError, TypeError):
                # One conflicting/held subject must not starve a later pair.
                continue
        if not pending:
            return 0
        source = parse_standing_source(row, 'UIF', SourceAuthority('maldous/uif'))
        current = await select_standing_source('UIF')
        require(type(current) is CurrentOrdinarySource and current.source == source
                and current.current_develop == source.base
                and (row['schema'] != MAINTENANCE_SCHEMA or current.bundle_sha256 == row['bundle_sha256']),
                'foo_initial_queue_current')

        def verify():
            require(snapshot() == row, 'foo_initial_queue_changed')

        verify()
        return await site.reconcile(initial_source=digest(asdict(source)), verify_initial=verify)

    return reconcile_initial


def bind_service(config, profile, pin, *, metadata=None, retirement=None):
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
    refresh, observe, select_async = bind_foo_enrolled_source_refresh(project="UIF",authority=authority,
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
        with guard_send():
            await prepare(witness)
            return await refresh(witness)

    receive = bind_foo_normal_source_owner(installation_sha256=config.installation_sha256,
        release_sha256=config.release_sha256,repository=authority.repository,
        native_uid=config.native_workspace_endpoint.uid,observe_native=native,
        observe_release=observe_release,refresh_source=prepare_and_refresh,observe_refresh=observe)
    if metadata is None:
        return endpoint, owner, receive
    from uif.stokowski_foo_metadata_site import bind_foo_source_metadata_site
    row, verify = metadata
    require(set(row) == {"schema", "source_profile_sha256", "owner_sha256", "approval_root",
                         "stage_approval_root", "outbox", "event_root"}
            and row["schema"] == "uif.foo-source-metadata/1" and row["source_profile_sha256"] == pin,
            "foo_source_metadata_profile")
    paths = [Path(row[k]) for k in ("approval_root", "stage_approval_root", "outbox", "event_root")]
    require(all(path.is_absolute() and path != Path("/") and ".." not in path.parts
                and not path.is_relative_to(other) and not other.is_relative_to(path)
                for i,path in enumerate(paths) for other in paths[i+1:] + list(roots.values())),
            "foo_source_metadata_overlap")
    retained = {} if retirement is None else {'retained_source_records': retirement.records}
    site = bind_foo_source_metadata_site(config=config, approval_root=paths[0], **retained,
        stage_approval_root=paths[1], outbox_root=paths[2], observe_source=source,
        observe_release=observe_release, observe_refresh=observe, select_standing_source=select_async,
        observe_identity=owner, verify_configuration=verify,
        bootstrap_first_source=bind_first_standing_source(config=config,
            source_root=roots['source_root'], approval_root=roots['approval_root'],
            journal_root=roots['publication_journal'], observe_source=source,
            verify_configuration=verify))
    async def reconcile_retirement():
        if retirement is not None:
            await retirement.reconcile(site)

    async def reconcile_first():
        # Startup can precede both Native readiness and the approval. Do not
        # issue a second transition after the first original has committed.
        approval = roots['approval_root'] / 'first-standing-source.json'
        original = roots['publication_journal'] / 'first-standing-source.original'
        if not approval.exists():
            return
        record = protected_record(approval)
        selected = protected_record(roots['source_root'] / 'UIF.json')
        if (selected['schema'] != 'uif.ordinary-standing-source/1'
                or digest(selected) != record['predecessor_sha256']
                or original.exists() and protected_record(original) != record
                or any(name.endswith(('.publish-intent', '.published'))
                       for name in os.listdir(roots['publication_journal']))):
            return
        await site.prelaunch()

    site.reconcile_initial = bind_initial_standing_queue(
        source_root=roots['source_root'], journal_root=roots['publication_journal'], event_root=paths[3],
        select_standing_source=select_async, site=site, verify_configuration=verify)
    site.reconcile_first = reconcile_first
    site.reconcile_retirement = None if retirement is None else reconcile_retirement
    return endpoint, owner, receive, site, paths[3]


def bind_configured_maintenance(*, config, profile, profile_sha256, enrollment_path,
                                enrollment_sha256, verify_owner_configuration,
                                observe_native, project, authority, release_events):
    """Fix both the action and its approval at the existing owner entrypoint."""
    from uif.stokowski_foo_source_maintenance import bind_source_maintenance

    pin = pinned_sha(enrollment_sha256)
    enrollment = protected_record(enrollment_path)
    require(type(enrollment) is dict and set(enrollment) == {
            "schema", "profile_sha256", "installation_sha256", "release_sha256",
            "project", "repository", "action", "approval_path", "approval_sha256", "journal_root"}
            and enrollment["schema"] == "uif.foo-source-maintenance-enrollment/1"
            and digest(enrollment) == pin
            and (enrollment["profile_sha256"], enrollment["installation_sha256"],
                 enrollment["release_sha256"], enrollment["project"], enrollment["repository"])
                == (pinned_sha(profile_sha256), config.installation_sha256,
                    config.release_sha256, project, authority.repository)
            and enrollment["action"] in {"verify", "apply"},
            "foo_source_maintenance_enrollment")
    journal = Path(enrollment["journal_root"])
    approval = Path(enrollment["approval_path"])
    roots = [Path(profile[k]) for k in ("source_root", "publication_journal",
             "refresh_journal", "approval_root")]
    require(enrollment_path.is_absolute() and ".." not in enrollment_path.parts
            and all(not enrollment_path.is_relative_to(root) for root in roots + [journal])
            and all(not journal.is_relative_to(root) and not root.is_relative_to(journal)
                    for root in roots)
            and not approval.is_relative_to(journal),
            "foo_source_maintenance_enrollment_paths")

    def verify_binding():
        require(digest(profile) == profile_sha256
                and protected_record(enrollment_path) == enrollment
                and verify_owner_configuration() is not False,
                "foo_source_maintenance_enrollment_changed")

    verify_binding()
    verify, apply = bind_source_maintenance(project=project, authority=authority,
        installation=config.installation_sha256, release=config.release_sha256,
        source_root=roots[0], publication_journal=roots[1], refresh_journal=roots[2],
        release_events=release_events, native_uid=config.native_workspace_endpoint.uid,
        checkout_approvals=roots[3], maintenance_journal=journal,
        approval_path=approval, approval_sha256=enrollment["approval_sha256"],
        verify_configuration=verify_binding, observe_source=observe_native)

    def run():
        current = verify()
        if enrollment["action"] == "verify":
            return current
        return apply()

    return run


def main(*, successor=None):
    parser = argparse.ArgumentParser()
    for argument in ("configuration","profile"):
        parser.add_argument("--"+argument,type=Path,required=True)
        parser.add_argument("--"+argument+"-sha256",required=True)
    parser.add_argument("--metadata", type=Path)
    parser.add_argument("--metadata-sha256")
    parser.add_argument("--retirement-enrollment", type=Path)
    parser.add_argument("--retirement-enrollment-sha256")
    parser.add_argument("--maintenance-enrollment", type=Path)
    parser.add_argument("--maintenance-enrollment-sha256")
    parser.add_argument("--process-listener", action="store_true")
    parser.add_argument("--check",action="store_true")
    args=parser.parse_args()
    config=read_foo_normal_owner_configuration(args.configuration,args.configuration_sha256)
    profile=protected_record(args.profile)
    require((args.metadata is None) == (args.metadata_sha256 is None), "foo_source_metadata_pin")
    site = retirement = None
    require((args.retirement_enrollment is None) == (args.retirement_enrollment_sha256 is None),
            'foo_source_retirement_pin')
    if args.retirement_enrollment is not None:
        from uif.stokowski_foo_retirement_owner import RetirementOwner
        require(args.metadata is not None, 'foo_source_retirement_metadata')
        retirement = RetirementOwner(config, profile, args.retirement_enrollment,
                                     args.retirement_enrollment_sha256)
    if args.metadata is None:
        endpoint,owner,receive=bind_service(config,profile,args.profile_sha256)
    else:
        row = protected_record(args.metadata)
        def verify():
            require(digest(row) == pinned_sha(args.metadata_sha256) and row["owner_sha256"] == args.configuration_sha256
                    and protected_record(args.metadata) == row and protected_record(args.profile) == profile
                    and read_foo_normal_owner_configuration(args.configuration,args.configuration_sha256) == config,
                    "foo_source_metadata_changed")
        verify()
        endpoint,owner,receive,site,events=bind_service(config,profile,args.profile_sha256,metadata=(row,verify),retirement=retirement)
    def optional_maintenance():
        require((args.maintenance_enrollment is None) == (args.maintenance_enrollment_sha256 is None),
                "foo_source_maintenance_enrollment_pin")
        if args.maintenance_enrollment is None:
            return None
        require(site is not None, "foo_source_maintenance_metadata")
        def verify_maintenance_owner():
            require(protected_record(args.profile) == profile
                    and read_foo_normal_owner_configuration(args.configuration, args.configuration_sha256) == config,
                    "foo_source_maintenance_configuration")
            if not args.check:
                require(os.getresuid() == (0, 0, 0) and owner().pid == os.getpid(),
                        "foo_source_service_owner")

        return bind_configured_maintenance(config=config, profile=profile,
            profile_sha256=args.profile_sha256, enrollment_path=args.maintenance_enrollment,
            enrollment_sha256=args.maintenance_enrollment_sha256,
            verify_owner_configuration=verify_maintenance_owner,
            observe_native=bind_native_publisher_source_client(
                endpoint=config.native_workspace_endpoint, release_sha256=config.release_sha256),
            project="UIF", authority=SourceAuthority("maldous/uif"), release_events=events)

    maintenance = None
    try:
        maintenance = optional_maintenance()
    except (Hold, OSError, ValueError, KeyError, TypeError, TimeoutError) as error:
        if args.check:
            raise
        print(json.dumps({"status": "source-maintenance-enrollment-held",
                          "error_type": type(error).__name__}), flush=True)
    if args.check:
        print(json.dumps({"status":"source-owner-configured","effects":False}))
        return
    require(os.getresuid()==(0,0,0) and owner().pid==os.getpid(), "foo_source_service_owner")
    from uif.stokowski_foo_normal_owner_configuration import enroll_configured_writer
    enroll_configured_writer(config, successor)
    if args.process_listener:
        from uif.stokowski_foo_process_listener import owner_listener, OwnerEndpoint
        listener = owner_listener(OwnerEndpoint(endpoint, 0), profile["native_gid"])
    else:
        require(os.environ.get("LISTEN_PID")==str(os.getpid()) and os.environ.get("LISTEN_FDS")=="1",
                "foo_source_service_activation")
        listener = socket.socket(fileno=3)

    async def serve(server):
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
    async def run(server):
        if site is None:
            return await serve(server)
        # Run alongside the socket loop. Never hold a refresh reply while
        # waiting for Native. Its durable notices also survive a lost reply.
        async def reconcile():
            await site.prelaunch()
            await site.run(asyncio.Event(), event_root=events, reconcile_first=site.reconcile_first,
                           reconcile_retirement=site.reconcile_retirement,
                           reconcile_initial=site.reconcile_initial)
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(serve(server))
            tasks.create_task(reconcile())

    with listener as server:
        directory, node=endpoint.parent.lstat(),endpoint.lstat()
        require(stat.S_ISDIR(directory.st_mode) and stat.S_ISSOCK(node.st_mode)
                and (directory.st_uid,directory.st_gid,stat.S_IMODE(directory.st_mode)) ==
                    (0,profile["native_gid"],0o710)
                and (node.st_uid,node.st_gid,stat.S_IMODE(node.st_mode)) ==
                    (0,profile["native_gid"],0o660), "foo_source_service_socket_owner")
        require(owner().pid == os.getpid(), "foo_source_service_owner")
        require(server.family==socket.AF_UNIX and server.type==socket.SOCK_STREAM
                and server.getsockname()==str(endpoint)
                and server.getsockopt(socket.SOL_SOCKET,socket.SO_ACCEPTCONN),
                "foo_source_service_inherited_socket")
        if maintenance is not None:
            try:
                with guard_send():
                    print(json.dumps(maintenance(), sort_keys=True), flush=True)
            except (Hold, OSError, ValueError, KeyError, TypeError, TimeoutError) as error:
                # An optional maintenance original cannot disable the normal owner.
                print(json.dumps({"status": "source-maintenance-held",
                                  "error_type": type(error).__name__}), flush=True)
        asyncio.run(run(server))


if __name__=="__main__":
    main()
