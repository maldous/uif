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
from tempfile import NamedTemporaryFile

from .native_model_adapter import OpenCodeProcess, UnconfirmedTurn
from .stokowski_trial_author_owner import TrialAuthorOwner
from .stokowski_trial_author_systemd import TrialAuthorSystemd, bind_trial_author_systemd
from .stokowski_trial_author_transport import TrialAuthorEndpoint
from .stokowski_trial_core_binding import (
    CoreAuthorWorkspace, bind_core_trial_receiver, read_core_author_reservation,
)

_MAX_RECEIPT = 3 * 1024 * 1024


@dataclass(frozen=True)
class FooTrialSite:
    endpoint: TrialAuthorEndpoint
    workspace: CoreAuthorWorkspace
    systemd: TrialAuthorSystemd
    receipt_directory: Path


def _protected_directory(path):
    if not isinstance(path, Path) or not path.is_absolute() or path.resolve(strict=True) != path:
        raise ValueError("Foo trial receipt directory is not canonical")
    for directory in (path, *path.parents):
        owner = directory.stat()
        if not stat.S_ISDIR(owner.st_mode) or owner.st_uid != 0 or owner.st_mode & 0o022:
            raise ValueError("Foo trial receipt directory is outside protected custody")
    if path.stat().st_mode & 0o077:
        raise ValueError("Foo trial receipt directory is accessible outside its owner")


def bind_foo_trial_site(site, publication):
    """Bind a fixed checked launcher to Core and the protected original receipt."""
    if (
        type(site) is not FooTrialSite or os.geteuid() != 0
        or type(site.endpoint) is not TrialAuthorEndpoint or site.endpoint.owner_uid != 0
        or type(site.workspace) is not CoreAuthorWorkspace
        or type(site.systemd) is not TrialAuthorSystemd
        or len(site.systemd.release_artifacts) != 2
    ):
        raise ValueError("Foo trial site lacks exact protected bindings")
    _protected_directory(site.receipt_directory)
    launch = bind_trial_author_systemd(site.systemd)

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

    def adopt(original, source, invocation, files, process):
        finish(original, "adopted", process, unit_invocation=invocation,
               changed_paths=[{"path": postimage.path, "preimage_sha256": postimage.before_sha256,
                               "postimage_sha256": sha256(postimage.content).hexdigest()}
                              for postimage in files])

    def no_start(original, result):
        finish(original, "not-invoked", result)

    owner = TrialAuthorOwner(site.endpoint.client_uid, reserve, launch, adopt, status, no_start)
    receive = bind_core_trial_receiver(site.endpoint, site.workspace, publication, owner)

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
        bind_foo_trial_site(site, publication)(connection)
