"""Root readback of the enrolled Publisher's credential and configuration boundary."""
from dataclasses import dataclass
from hashlib import file_digest
import os
from pathlib import Path
import stat

from .effect_authority import pinned_sha
from .handoff_store import require
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity

_MAX_CONFIG = 256 * 1024


@dataclass(frozen=True)
class PublisherIsolationReadback:
    writer_namespace: int
    publisher_namespace: int
    publisher_home: tuple[int, int]
    publisher_config: tuple[int, int]
    publisher_config_sha256: str


def _inode(info):
    return (info.st_dev, info.st_ino)


def _relative(value):
    path = Path(value)
    require(path.is_absolute() and path != Path("/") and ".." not in path.parts,
            "foo_publisher_isolation_path")
    return path.relative_to("/")


def _root_owned_config(root, path, expected):
    target = root / path
    for item in path.parents:
        current = (root / item).lstat() if item != Path(".") else root.stat()
        require(stat.S_ISDIR(current.st_mode) and current.st_uid == 0 and not current.st_mode & 0o022,
                "foo_publisher_isolation_config_directory")
    fd = os.open(target, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_nlink == 1
                and not info.st_mode & 0o022 and 0 < info.st_size <= _MAX_CONFIG,
                "foo_publisher_isolation_config_mode")
        require(file_digest(stream, "sha256").hexdigest() == expected
                and os.fstat(stream.fileno()) == info and target.lstat() == info,
                "foo_publisher_isolation_config_pin")
    return _inode(info)


def _required_process_role(process, uid):
    with (process / "status").open() as stream:
        lines = [line for line in stream.read(8193).splitlines() if ":" in line]
    fields = {k: tuple(v.split()) for k, v in (line.split(":", 1) for line in lines)}
    require(fields.get("Uid") == (str(uid),) * 4 and fields.get("NoNewPrivs") == ("1",)
            and int(fields.get("CapEff", ("-1",))[0], 16) == 0
            and int(fields.get("CapPrm", ("-1",))[0], 16) == 0
            and int(fields.get("CapInh", ("-1",))[0], 16) == 0
            and int(fields.get("CapAmb", ("-1",))[0], 16) == 0,
            "foo_publisher_isolation_author_role")


def bind_foo_publisher_isolation(*, configuration, profile_path, profile_sha256, observe_native):
    """Use the selected Publisher profile, never paths supplied by an Author."""
    from .handoff_store import digest
    pinned_sha(profile_sha256)
    row = protected_record(profile_path)
    require(type(row) is dict and row.get("schema") == "uif.foo-normal-git-publisher-profile/1"
            and digest(row) == profile_sha256 and callable(observe_native)
            and (row.get("installation_sha256"), row.get("release_sha256")) ==
                (configuration.installation_sha256, configuration.release_sha256),
            "foo_publisher_isolation_profile")
    execution = row["execution"]
    home = _relative(execution["home"])
    config = _relative(execution["publisher_git_config"])
    config_pin = pinned_sha(execution["publisher_git_config_sha256"])
    native_uid = configuration.native_workspace_endpoint.uid
    require(type(native_uid) is int and native_uid > 0 and execution["uid"] == native_uid
            and execution["workspace_root"] == str(configuration.workspace_root)
            and home not in config.parents and config != home,
            "foo_publisher_isolation_execution")

    def witness(*, writer, writer_uid, observe_writer):
        require(os.getresuid() == (0, 0, 0) and type(writer_uid) is int and writer_uid > 0
                and type(writer) is ControlProcessIdentity and callable(observe_writer)
                and observe_writer() == writer, "foo_publisher_isolation_author")
        native = observe_native()
        require(type(native) is ControlProcessIdentity and native.pid != writer.pid,
                "foo_publisher_isolation_native")
        current_writer, current_native = (Path("/proc") / str(p.pid) for p in (writer, native))
        writer_ns, native_ns = ((p / "ns/mnt").stat().st_ino for p in (current_writer, current_native))
        require(writer_ns != native_ns, "foo_publisher_isolation_namespace")
        _required_process_role(current_writer, writer_uid)
        writer_root, native_root = current_writer / "root", current_native / "root"
        def masked_home():
            try:
                (writer_root / home).lstat()
            except FileNotFoundError:
                return True
            return False

        native_home = (native_root / home).lstat()
        require(stat.S_ISDIR(native_home.st_mode) and native_home.st_uid == native_uid,
                "foo_publisher_isolation_home")
        # Git and gh use the pinned Publisher HOME. A different but writable
        # home is not equivalent to masking the Publisher path completely.
        require(masked_home(), "foo_publisher_isolation_home_visible")
        native_config = _root_owned_config(native_root, config, config_pin)
        require(_root_owned_config(writer_root, config, config_pin) == native_config,
                "foo_publisher_isolation_config_view")
        require(observe_native() == native and observe_writer() == writer
                and (current_writer / "ns/mnt").stat().st_ino == writer_ns
                and (current_native / "ns/mnt").stat().st_ino == native_ns
                and masked_home() and (native_root / home).lstat() == native_home
                and protected_record(profile_path) == row,
                "foo_publisher_isolation_changed")
        return PublisherIsolationReadback(writer_ns, native_ns, _inode(native_home), native_config, config_pin)

    return witness
