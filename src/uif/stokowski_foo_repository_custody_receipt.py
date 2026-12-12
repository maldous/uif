"""Retain the exact repository receipt after the enrolled mount freeze and readback."""
from dataclasses import asdict
from hashlib import sha256
import os
from pathlib import Path
import re
import stat

from .effect_authority import pinned_sha
from .handoff_store import digest, require, wire
from .stokowski_cloudflare.native_composition import _retain_handoff_original
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity
from .stokowski_foo_normal_git_custody import NormalGitCustodyOriginal, custody_original_document
from .stokowski_foo_publisher_isolation import PublisherIsolationReadback
from .stokowski_github_publisher_runtime import RepositoryMetadataReceipt

_MAX_CONFIG = 8192


def _approved_local_config(raw):
    # Git init + canonical origin, with the separately allowed clone-time
    # tracking stanza. No additional config can be executed by Publisher.
    return re.fullmatch(
        rb'\[core\]\n\trepositoryformatversion = 0\n\tfilemode = (true|false)\n'
        rb'\tbare = false\n\tlogallrefupdates = true\n\[remote "origin"\]\n'
        rb'\turl = https://github\.com/maldous/uif(?:\.git)?\n'
        rb'(?:\ttagOpt = --no-tags\n)?'
        rb'(?:\tfetch = \+refs/heads/(?:(?:develop:refs/remotes/origin/develop)|'
        rb'(?:\*:refs/remotes/origin/\*))\n)?'
        rb'(?:\[branch "develop"\]\n\tremote = origin\n\tmerge = refs/heads/develop\n)?'
        rb'(?:\[user\]\n\tname = [A-Za-z0-9 ._-]{1,128}\n'
        rb'\temail = [A-Za-z0-9._+@-]{1,128}\n)?',
        raw) is not None


def _metadata(process_root, original):
    # Never enter a workspace or invoke Git as the custody owner.
    workspace = process_root / original.workspace.relative_to("/")
    directory = workspace.lstat()
    require(stat.S_ISDIR(directory.st_mode)
            and (directory.st_dev, directory.st_ino) == original.workspace_directory,
            "foo_repository_custody_workspace")
    git = workspace / ".git"
    entry = git.lstat()
    require(stat.S_ISDIR(entry.st_mode) and not entry.st_mode & 0o022,
            "foo_repository_custody_git_directory")
    require(not any(os.path.lexists(git / name) for name in
                    ("config.worktree", "commondir", "objects/info/alternates", "info/grafts",
                     "refs/replace")), "foo_repository_custody_shared_git")
    path = git / "config"
    fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                and not info.st_mode & 0o022 and 0 < info.st_size <= _MAX_CONFIG,
                "foo_repository_custody_config_type")
        raw = stream.read(_MAX_CONFIG + 1)
        require(len(raw) == info.st_size and _approved_local_config(raw)
                and info == path.lstat() == os.fstat(stream.fileno()) and git.lstat() == entry,
                "foo_repository_custody_config")
    return entry.st_dev, entry.st_ino, info.st_dev, info.st_ino, sha256(raw).hexdigest()


def bind_foo_repository_custody_receipt(*, configuration, enrollment, publisher_profile):
    """Use only the protected Publisher identity and exact enrolled workspace."""
    native_uid = configuration.native_workspace_endpoint.uid
    pin = pinned_sha(enrollment["publisher_identity_sha256"])
    root = Path(enrollment["receipt_root"])
    execution = publisher_profile["execution"]
    require(root.is_absolute() and root != Path("/") and ".." not in root.parts
            and (execution["publisher_identity_sha256"], execution["uid"], execution["workspace_root"]) ==
                (pin, native_uid, str(configuration.workspace_root)),
            "foo_repository_custody_profile")

    def retain(original, native, *, writer, isolation, assert_current):
        require(os.getresuid() == (0, 0, 0)
                and type(original) is NormalGitCustodyOriginal
                and original.workspace.parent == configuration.workspace_root
                and type(writer) is ControlProcessIdentity and type(native) is ControlProcessIdentity
                and type(isolation) is PublisherIsolationReadback and callable(assert_current)
                and isolation.publisher_config_sha256 == execution["publisher_git_config_sha256"],
                "foo_repository_custody_readback")
        author_proc, native_proc = (Path("/proc") / str(p.pid) for p in (writer, native))
        require((author_proc / "ns/mnt").stat().st_ino == isolation.writer_namespace
                and (native_proc / "ns/mnt").stat().st_ino == isolation.publisher_namespace,
                "foo_repository_custody_namespace")
        actual = _metadata(native_proc / "root", original)
        require(_metadata(author_proc / "root", original) == actual,
                "foo_repository_custody_workspace_changed")
        # The caller verifies the exact writer mount is read-only, the
        # publisher view is writable, and both enrolled identities are current.
        assert_current()
        receipt = RepositoryMetadataReceipt(original.workspace, native_uid, pin, *actual, True, True, True)
        subject = custody_original_document(original) | {
            "native_invocation": native.invocation, "installation_sha256": configuration.installation_sha256}
        key = digest(subject)
        name = "custody-" + key + ".json"
        row = {"schema": "uif.foo-normal-custody-publisher-readback/1", "subject_sha256": key,
               "receipt": asdict(receipt) | {"workspace": str(original.workspace)}}
        _retain_handoff_original(root, name, wire(row), 8192)
        require(protected_record(root / name) == row and _metadata(native_proc / "root", original) == actual,
                "foo_repository_custody_receipt_changed")
        assert_current()
        return receipt

    return retain
