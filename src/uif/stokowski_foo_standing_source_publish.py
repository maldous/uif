"""Publish the existing protected standing-source pointer as its checkout owner."""
from contextlib import contextmanager
from dataclasses import asdict
import fcntl
import os
from pathlib import Path
import stat
from tempfile import NamedTemporaryFile

from .effect_authority import pinned_sha
from .handoff_store import decode, digest, require, wire
from .quota_handoff import token
from .stokowski_cloudflare.native_composition import (
    _handoff_directory, _retain_handoff_original, _retained_handoff_bytes,
)
from .stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
from .stokowski_cloudflare.ordinary_standing_source import (
    PUBLICATION_SCHEMA, SourceAuthority, _root, parse_standing_source,
)
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_refill import RefillSourceReceipt

_LIMIT = 8192


@contextmanager
def _owner_lock(root):
    require(os.geteuid() == 0, "standing_source_publisher_owner")
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        check = root.lstat()
        active = os.fstat(fd)
        require((check.st_dev, check.st_ino, check.st_uid) == (active.st_dev, active.st_ino, 0)
                and not active.st_mode & 0o022, "standing_source_publisher_root")
        yield fd
    finally:
        os.close(fd)


def _private_original(journal_root, name):
    try:
        with _handoff_directory(journal_root) as fd:
            raw = _retained_handoff_bytes(fd, name, _LIMIT)
    except FileNotFoundError:
        return None
    value = decode(raw, limit=_LIMIT)
    require(raw == wire(value), "standing_source_publication_original")
    return value


def _replace_standing_source(fd, selected, previous, journal_root, intent_name, intent,
                             verify_current, *, recheck=None):
    """Under the source owner lock, retain the exact intent before replacing the pointer."""
    record = intent["record"]
    require(digest(previous) == intent["previous_sha256"] and verify_current() is True
            and protected_record(selected) == previous, "standing_source_publisher_changed")
    previous_info = os.stat(selected.name, dir_fd=fd, follow_symlinks=False)
    require(stat.S_ISREG(previous_info.st_mode) and previous_info.st_uid == 0
            and previous_info.st_nlink == 1 and not previous_info.st_mode & 0o022,
            "standing_source_publisher_custody")
    _retain_handoff_original(journal_root, intent_name, wire(intent), _LIMIT)
    with NamedTemporaryFile(dir=selected.parent, prefix=".source-", delete=False) as temp:
        try:
            temp.write(wire(record))
            temp.flush()
            os.fchown(temp.fileno(), previous_info.st_uid, previous_info.st_gid)
            os.fchmod(temp.fileno(), stat.S_IMODE(previous_info.st_mode))
            os.fsync(temp.fileno())
            if recheck is not None:
                recheck()
            require(os.stat(selected.name, dir_fd=fd, follow_symlinks=False) == previous_info,
                    "standing_source_publisher_changed")
            os.replace(Path(temp.name).name, selected.name, src_dir_fd=fd, dst_dir_fd=fd)
            os.fsync(fd)
        finally:
            Path(temp.name).unlink(missing_ok=True)
    require(protected_record(selected) == record, "standing_source_publisher_readback")


def bind_standing_source_publisher(*, project, authority, source_root, journal_root, verify_current):
    """Return publisher and exact-original reader for the standing-source owner.

    The root owner already owns the selected pointer. The independent verifier
    checks current Git and bundle custody. The pointer carries its operation
    so recovery can distinguish our replacement from another owner's copy.
    """
    token(project)
    require(type(authority) is SourceAuthority and isinstance(journal_root, Path)
            and journal_root.is_absolute() and callable(verify_current),
            "standing_source_publisher_binding")
    root = _root(source_root)
    selected = root / (project + ".json")

    def document(receipt):
        require(type(receipt) is RefillSourceReceipt, "standing_source_publication_receipt")
        record = {"schema": PUBLICATION_SCHEMA, "project": project, **asdict(receipt)}
        parse_standing_source(record, project, authority)
        return record

    def complete(operation, record):
        source = parse_standing_source(record, project, authority)
        require(record.get("schema") == PUBLICATION_SCHEMA and record.get("operation") == operation,
                "standing_source_publication_original")
        _retain_handoff_original(journal_root, operation + ".published", wire(record), _LIMIT)
        return RefillSourceReceipt(operation, source, record["release_sha256"])

    def observe(operation):
        operation = pinned_sha(operation)
        with _owner_lock(root) as fd:
            intent = _private_original(journal_root, operation + ".publish-intent")
            if intent is None:
                return None
            expected = intent["record"]
            receipt = _private_original(journal_root, operation + ".published")
            if receipt is None:
                if protected_record(selected) != expected:
                    return None
                os.fsync(fd)
                return complete(operation, expected)
            require(receipt == expected, "standing_source_publication_original")
            return complete(operation, receipt)

    def publish(receipt, approved, *, expected_predecessor):
        record = document(receipt)
        require(type(approved) is CurrentOrdinarySource and approved.source == receipt.source
                and approved.current_develop == receipt.source.base, "standing_source_publisher_approval")
        pinned_sha(approved.bundle_sha256)
        operation = receipt.operation
        from .stokowski_foo_writer_barrier import guard_send
        with guard_send(), _owner_lock(root) as fd:
            previous = protected_record(selected)
            parse_standing_source(previous, project, authority)
            expected = pinned_sha(expected_predecessor)
            intent = {"record": record, "previous_sha256": expected}
            observed = _private_original(journal_root, operation + ".publish-intent")
            published = _private_original(journal_root, operation + ".published")
            if published is not None:
                require(observed == intent and published == record,
                        "standing_source_publication_original")
                return complete(operation, published)
            if observed is not None:
                require(observed == intent, "standing_source_publication_original")
                if previous == record:
                    os.fsync(fd)
                    return complete(operation, record)
                # The selected pointer is our only effect. An unchanged exact
                # predecessor and absent receipt under the sole writer's lock
                # prove this original has not replaced it.
            _replace_standing_source(fd, selected, previous, journal_root,
                operation + ".publish-intent", intent, lambda: verify_current(approved))
            return complete(operation, record)

    return publish, observe
