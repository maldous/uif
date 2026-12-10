"""Fixed Foo bindings for the one native author operation."""

from dataclasses import asdict, dataclass
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import socket
import stat
import struct
from tempfile import NamedTemporaryFile, TemporaryDirectory

from .native_model_adapter import OpenCodeProcess, UnconfirmedTurn
from .provider_pool import ProviderRoute
from .stokowski_ordinary_openrouter import ExactOpenRouterOffer
from .stokowski_openrouter_author_receipts import AuthorGenerationJournal, ORDINARY_AUTHOR_MAX_REQUESTS
from .stokowski_trial_openrouter_readback import KEY_SHA256
from .stokowski_trial_original import ORDINARY_FIELD, read_settlement
from .stokowski_trial_author_owner import TrialAuthorOwner
from .stokowski_trial_author_systemd import TrialAuthorSystemd, bind_trial_account_systemd, bind_trial_author_systemd
from .stokowski_trial_author_transport import OrdinaryAuthorEndpoint, TrialAuthorEndpoint
from .stokowski_trial_core_binding import (
    CoreAuthorScope, CoreAuthorWorkspace, OrdinaryCoreAuthorScope, _verify_core_preimages, bind_core_trial_receiver,
    installed_core_main_pid, read_core_author_reservation,
)

_MAX_RECEIPT = 3 * 1024 * 1024


@dataclass(frozen=True)
class OrdinaryAuthorOwner:
    """Only the pinned Foo site supplies this exact isolated owner."""

    scope: OrdinaryCoreAuthorScope
    launch: object
    read_account: object | None = None


@dataclass(frozen=True)
class FooTrialSite:
    endpoint: TrialAuthorEndpoint
    workspace: CoreAuthorWorkspace | CoreAuthorScope | OrdinaryCoreAuthorScope
    systemd: TrialAuthorSystemd | None
    receipt_directory: Path
    snapshot_directory: Path | None = None
    ordinary_owner: OrdinaryAuthorOwner | None = None



@dataclass(frozen=True)
class OrdinaryAuthorReceiverFactory:
    """Per-issue receiver resolves only enrolled owners, not requested models."""

    endpoint: OrdinaryAuthorEndpoint
    workspace: Path
    receipt_directory: Path
    resolve_owner: object


def select_ordinary_foo_site(factory, publication):
    """Select the protected owner named by Core's retained original.

    Scope and route must agree with the independently enrolled owner's
    response. This selection does not reserve, dispatch, or grant access.
    Model, account, upstream and scope claims cannot come from the socket.
    """
    if (type(factory) is not OrdinaryAuthorReceiverFactory or os.geteuid() != 0
            or type(factory.endpoint) is not OrdinaryAuthorEndpoint
            or not isinstance(factory.workspace, Path)
            or not callable(factory.resolve_owner)
            or not re.fullmatch(r"UIF-[0-9]+", factory.workspace.name)
            or factory.workspace.parent != Path("/var/lib/uif-stokowski/native-core-workspaces/uif")
            or factory.receipt_directory != Path("/var/lib/uif-ordinary-author")
            / factory.endpoint.issue_id / "receipts"):
        raise ValueError("Ordinary author receiver factory differs from enrolled Native scope")
    _protected_directory(factory.receipt_directory)
    retained = read_settlement(publication, factory.workspace).get(ORDINARY_FIELD)
    try:
        if (type(retained) is not dict or (retained["issue_id"], retained["identifier"],
                retained["workspace"], retained["scope"]) !=
                (factory.endpoint.issue_id, factory.workspace.name,
                 str(factory.workspace), factory.endpoint.scope_sha256)
                or retained["disposition"] not in {"unresolved", "complete", "not-invoked"}):
            raise ValueError
        intent = retained["intent"]
        raw_route = intent["selected_route"]
        if type(raw_route) is not dict or raw_route.get("roles") != ["author"]:
            raise ValueError
        route = ProviderRoute(**{**raw_route, "roles": frozenset({"author"})})
        offer = ExactOpenRouterOffer(**intent["openrouter_offer"])
        if (route.repository, route.provider, route.client, intent["role"], intent["route_id"],
                intent["model"], intent["client"], offer.model, offer.role) != (
                "maldous/uif", "openrouter", "opencode", "author", route.route_id,
                route.model, "opencode", route.model, "author"
        ):
            raise ValueError
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise UnconfirmedTurn("Ordinary author receiver has no exact retained Native original") from error

    owner = factory.resolve_owner(route, offer)
    if (type(owner) is not OrdinaryAuthorOwner or type(owner.scope) is not OrdinaryCoreAuthorScope
            or not callable(owner.launch)
            or (owner.scope.route, owner.scope.issue_id, owner.scope.scope_sha256, owner.scope.workspace,
                owner.scope.publisher_uid) != (route, factory.endpoint.issue_id, factory.endpoint.scope_sha256,
                                               factory.workspace, factory.endpoint.client_uid)):
        raise UnconfirmedTurn("No independently enrolled owner for this retained Author route")
    return FooTrialSite(factory.endpoint, owner.scope, None, factory.receipt_directory, ordinary_owner=owner)

def _protected_directory(path, *, private=True):
    if not isinstance(path, Path) or not path.is_absolute() or path.resolve(strict=True) != path:
        raise ValueError("Foo trial receipt directory is not canonical")
    for directory in (path, *path.parents):
        owner = directory.stat()
        if not stat.S_ISDIR(owner.st_mode) or owner.st_uid != 0 or owner.st_mode & 0o022:
            raise ValueError("Foo trial receipt directory is outside protected custody")
    if private and path.stat().st_mode & 0o077:
        raise ValueError("Foo trial receipt directory is accessible outside its owner")


def bind_foo_trial_site(site, publication):
    """Bind a fixed checked launcher to Core and the protected original receipt."""
    ordinary = type(site) is FooTrialSite and type(site.workspace) is OrdinaryCoreAuthorScope
    if (
        type(site) is not FooTrialSite or os.geteuid() != 0
        or type(site.endpoint) is not (OrdinaryAuthorEndpoint if ordinary else TrialAuthorEndpoint)
        or site.endpoint.owner_uid != 0
        or type(site.workspace) not in {CoreAuthorScope, CoreAuthorWorkspace, OrdinaryCoreAuthorScope}
        or (ordinary and (
            type(site.ordinary_owner) is not OrdinaryAuthorOwner
            or site.ordinary_owner.scope != site.workspace
            or not callable(site.ordinary_owner.launch)
            or (site.ordinary_owner.read_account is not None
                and not callable(site.ordinary_owner.read_account))
            or site.systemd is not None or site.snapshot_directory is not None
            or (site.endpoint.issue_id, site.endpoint.scope_sha256, site.endpoint.client_uid)
            != (site.workspace.issue_id, site.workspace.scope_sha256, site.workspace.publisher_uid)
            or site.receipt_directory != Path("/var/lib/uif-ordinary-author") / site.workspace.issue_id / "receipts"
        ))
        or (not ordinary and (
            site.ordinary_owner is not None or type(site.systemd) is not TrialAuthorSystemd
            or len(site.systemd.release_artifacts) != 2
            or (type(site.workspace) is CoreAuthorScope and not isinstance(site.snapshot_directory, Path))
        ))
    ):
        raise ValueError("Foo trial site lacks exact protected bindings")
    _protected_directory(site.receipt_directory)
    if ordinary:
        launch = site.ordinary_owner.launch
        read_account = site.ordinary_owner.read_account
    else:
        launch = bind_trial_author_systemd(site.systemd)
        read_account = bind_trial_account_systemd(site.systemd)
    if site.snapshot_directory is not None:
        _protected_directory(site.snapshot_directory.parent, private=False)

    def launch_selected(original, source, prompt):
        snapshot = site.snapshot_directory
        if snapshot is not None:
            preimages = dict(source.preimages)
            if snapshot.exists():
                _protected_directory(snapshot, private=False)
                _verify_core_preimages(snapshot, preimages)
            else:
                with TemporaryDirectory(dir=snapshot.parent) as temporary:
                    material = Path(temporary) / "snapshot"
                    material.mkdir(mode=0o755)
                    material.chmod(0o755)
                    for name, expected in source.preimages:
                        dest = material / name
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        for parent in dest.parents:
                            if parent == material:
                                break
                            parent.chmod(0o755)
                        if expected is None:
                            continue
                        path = site.workspace.workspace / name
                        if path.resolve(strict=True) != path:
                            raise UnconfirmedTurn("Core trial snapshot path changed")
                        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                        with os.fdopen(fd, "rb") as file:
                            if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
                                raise UnconfirmedTurn("Core trial snapshot is not a regular file")
                            data = file.read(1024 * 1024 + 1)
                        if len(data) > 1024 * 1024 or sha256(data).hexdigest() != expected:
                            raise UnconfirmedTurn("Core trial snapshot preimage changed")
                        dest.write_bytes(data)
                        dest.chmod(0o444)
                    material.rename(snapshot)
        if ordinary:
            intent = read_settlement(publication, site.workspace.workspace)["provider_intent"]
            if (intent["invocation"], intent["route_id"], intent["role"]) != (
                original.invocation, site.workspace.route_id, "author",
            ):
                raise UnconfirmedTurn("Ordinary author original changed before launch")
            offer = ExactOpenRouterOffer(**intent["openrouter_offer"])
            if (offer.model, offer.role) != (site.workspace.route.model, "author"):
                raise UnconfirmedTurn("Ordinary author offer differs from its enrolled route")
            return launch(original, source, prompt, offer=intent["openrouter_offer"])
        return launch(original, source, prompt)

    def locator(original):
        if not re.fullmatch(r"[0-9a-f]{32}", original.invocation):
            raise ValueError("Foo trial original has an invalid operation identity")
        return site.receipt_directory / (original.invocation + ".json")

    def read(original):
        try:
            fd = os.open(locator(original), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return None
        with os.fdopen(fd, "rb") as file:
            metadata = os.fstat(file.fileno())
            if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != 0
                    or metadata.st_mode & 0o077 or metadata.st_nlink != 1):
                raise UnconfirmedTurn("Foo trial original receipt has invalid custody")
            data = file.read(_MAX_RECEIPT + 1)
        if len(data) > _MAX_RECEIPT:
            raise UnconfirmedTurn("Foo trial original receipt exceeds its bound")
        value = json.loads(data)
        if type(value) is not dict or value.get("original") != asdict(original):
            raise UnconfirmedTurn("Foo trial original receipt identity differs")
        return value

    def save(original, value):
        data = json.dumps({"original": asdict(original), **value}, sort_keys=True,
                          separators=(",", ":")).encode()
        if len(data) > _MAX_RECEIPT:
            raise UnconfirmedTurn("Foo trial original result exceeds its receipt bound")
        temp = None
        try:
            with NamedTemporaryFile(dir=site.receipt_directory, delete=False) as file:
                temp = Path(file.name)
                file.write(data)
                file.flush()
                os.fsync(file.fileno())
            temp.replace(locator(original))
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
        directory = os.open(site.receipt_directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)

    def reserve(original):
        if read(original) is not None:
            return None
        source = read_core_author_reservation(site.workspace, publication, original)
        save(original, {"state": "reserved", "source": asdict(source)})
        return source

    def status(original):
        receipt = read(original)
        if receipt is None or receipt["state"] == "reserved":
            return None
        if receipt["state"] not in {"adopted", "not-invoked"}:
            raise UnconfirmedTurn("Foo trial original has an unknown disposition")
        result = OpenCodeProcess(**receipt["result"])
        if result.started is not (receipt["state"] == "adopted"):
            raise UnconfirmedTurn("Foo trial original result differs from its disposition")
        return result

    def finish(original, state, result, **extra):
        receipt = read(original)
        if receipt is None or receipt["state"] != "reserved":
            raise UnconfirmedTurn("Foo trial original is no longer reserved")
        save(original, {"state": state, "source": receipt["source"], "result": asdict(result), **extra})

    def verify_generations(original):
        intent = read_settlement(publication, site.workspace.workspace)["provider_intent"]
        if intent["invocation"] != original.invocation:
            raise UnconfirmedTurn("Ordinary author original changed")
        journal = AuthorGenerationJournal(
            site.receipt_directory, original, ExactOpenRouterOffer(**intent["openrouter_offer"]),
            credential_epoch_sha256=KEY_SHA256, max_requests=ORDINARY_AUTHOR_MAX_REQUESTS,
        )
        return journal.verified_receipt()

    def adopt(original, source, invocation, files, process):
        evidence = {"generation_evidence": verify_generations(original)} if ordinary else {}
        finish(original, "adopted", process, unit_invocation=invocation, **evidence,
               changed_paths=[{"path": postimage.path, "preimage_sha256": postimage.before_sha256,
                               "postimage_sha256": sha256(postimage.content).hexdigest()}
                              for postimage in files])

    def no_start(original, result):
        finish(original, "not-invoked", result)

    owner = TrialAuthorOwner(site.endpoint.client_uid, reserve, launch_selected, adopt, status, no_start)
    receive = bind_core_trial_receiver(
        site.endpoint, site.workspace, publication, owner,
        read_account=read_account,
        verify_before_adopt=verify_generations if ordinary else None,
    )

    def handle(connection):
        # Serialize the protected original's launch and receipt, including
        # across socket-activated listener restarts or overlapping requests.
        fd = os.open(site.receipt_directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            return receive(connection)
        finally:
            os.close(fd)

    return handle


def receive_foo_trial_socket(site, publication):
    """Serve one systemd Accept=yes connection, without starting a listener."""
    if os.environ.get("LISTEN_PID") != str(os.getpid()) or os.environ.get("LISTEN_FDS") != "1":
        raise ValueError("Foo trial site requires its enrolled socket activation")
    with socket.socket(fileno=3) as connection:
        if connection.family != socket.AF_UNIX or connection.getsockname() != str(site.endpoint.path):
            raise ValueError("Foo trial site received a different socket")
        if type(site) is OrdinaryAuthorReceiverFactory:
            peer_pid, peer_uid, _ = struct.unpack("iII", connection.getsockopt(
                socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("iII"),
            ))
            if peer_pid <= 0 or peer_uid != site.endpoint.client_uid or installed_core_main_pid() != peer_pid:
                raise PermissionError("Ordinary author factory peer is not current Native Core")
            site = select_ordinary_foo_site(site, publication)
        bind_foo_trial_site(site, publication)(connection)


def render_foo_trial_receiver(*, configuration, configuration_sha256, package,
                              package_sha256, publication_source, publication_sha256):
    """Render an argument-free receiver from the exact protected release files."""
    files = (
        (configuration, configuration_sha256),
        (package, package_sha256),
        (publication_source, publication_sha256),
    )
    if any(
        not isinstance(path, Path) or not path.is_absolute()
        or not re.fullmatch(r"/[A-Za-z0-9_./-]+", str(path)) or ".." in path.parts
        or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
        for path, digest in files
    ):
        raise ValueError("Expected absolute paths and exact Foo receiver release pins")
    pinned = tuple((str(path), digest) for path, digest in files)
    return f'''#!/usr/bin/python3 -I
from hashlib import file_digest, sha256
import os
from pathlib import Path
import stat
import struct
import sys
from types import ModuleType

if os.geteuid() != 0 or len(sys.argv) != 1 or not sys.flags.isolated:
    raise SystemExit("Expected fixed isolated Foo receiver")

def pinned_file(name, digest):
    path = Path(name)
    if path.resolve(strict=True) != path:
        raise SystemExit("Foo receiver artifact is not canonical")
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022 or info.st_nlink != 1:
        raise SystemExit("Foo receiver artifact lacks root custody")
    for parent in path.parents:
        info = parent.stat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            raise SystemExit("Foo receiver artifact parent lacks root custody")
    with path.open("rb") as source:
        if file_digest(source, "sha256").hexdigest() != digest:
            raise SystemExit("Foo receiver artifact digest differs")
    return path

configuration, package, core = (pinned_file(*item) for item in {pinned!r})
sys.path.insert(0, str(package))
from uif.stokowski_trial_foo_site import receive_foo_trial_socket
publication = ModuleType("_pinned_stokowski_publication")
raw = core.read_bytes()
if sha256(raw).hexdigest() != {publication_sha256!r}:
    raise SystemExit("Foo receiver Core publication digest differs")
exec(compile(raw, str(core), "exec"), publication.__dict__)
namespace = {{"__file__": str(configuration), "__name__": "_pinned_foo_trial_site"}}
raw = configuration.read_bytes()
if sha256(raw).hexdigest() != {configuration_sha256!r}:
    raise SystemExit("Foo receiver configuration digest differs")
exec(compile(raw, str(configuration), "exec"), namespace)
receive_foo_trial_socket(namespace["site"], publication)
'''.encode("ascii")


def render_foo_trial_units(*, socket_path, receiver, group, ordinary_issue_id=None):
    """Return static units with no enablement or startup instruction."""
    if (
        not isinstance(socket_path, Path) or not isinstance(receiver, Path)
        or not all(path.is_absolute() and ".." not in path.parts and
                   re.fullmatch(r"/[A-Za-z0-9_./-]+", str(path)) for path in (socket_path, receiver))
        or not isinstance(group, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", group)
    ):
        raise ValueError("Invalid fixed Foo receiver socket mapping")
    if ordinary_issue_id is None:
        service, label = "uif1374-protected-author", "UIF-1374"
    else:
        OrdinaryAuthorEndpoint(socket_path, 0, 1000, ordinary_issue_id, "a" * 64)
        service, label = f"uif-ordinary-author-{ordinary_issue_id}", "Ordinary UIF"
    return {
        f"{service}.socket": (
            f"[Unit]\nDescription={label} protected author ingress\n\n"
            f"[Socket]\nListenStream={socket_path}\nAccept=yes\n"
            f"SocketUser=root\nSocketGroup={group}\nSocketMode=0660\nDirectoryMode=0755\n"
        ),
        f"{service}@.service": (
            f"[Unit]\nDescription={label} protected author operation\n\n"
            f"[Service]\nType=exec\nUser=root\nExecStart=/usr/bin/python3 -I -B {receiver}\n"
            "NoNewPrivileges=yes\nUMask=0077\n"
        ),
    }
