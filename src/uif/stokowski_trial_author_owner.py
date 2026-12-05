"""Orchestrate one protected author operation through enrolled owner ports."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import PurePosixPath
import re
from typing import Callable

from .native_model_adapter import OpenCodeProcess, UnconfirmedTurn
from .stokowski_trial_author_transport import TrialAuthorOriginal

_DIGEST = re.compile(r"[0-9a-f]{64}")
_COMMIT = re.compile(r"[0-9a-f]{40}")
_MAX_BYTES = 1024 * 1024


@dataclass(frozen=True)
class TrialAuthorSource:
    commit: str
    preimages: tuple[tuple[str, str | None], ...]


@dataclass(frozen=True)
class TrialAuthorPostimage:
    path: str
    before_sha256: str | None
    content: bytes


@dataclass(frozen=True)
class TrialAuthorExit:
    process: OpenCodeProcess
    unit_invocation: str
    author_uid: int
    child_tree_gone: bool
    source_commit: str
    postimages: tuple[TrialAuthorPostimage, ...]


@dataclass(frozen=True)
class TrialAuthorOwner:
    """Callbacks come from the protected release, never from the wire.

    reserve atomically consumes the existing native original and returns its
    pinned source only on the first execution. adopt applies checked bytes
    and durably acknowledges them under the same owner fence. status reads
    the original disposition without launching anything.
    """

    publisher_uid: int
    reserve: Callable
    launch: Callable
    adopt: Callable
    status: Callable
    record_no_start: Callable


def _source_files(source):
    if type(source) is not TrialAuthorSource or not _COMMIT.fullmatch(source.commit):
        raise ValueError("Trial author source commit is unbound")
    files = dict(source.preimages)
    if len(files) != len(source.preimages) or not files:
        raise ValueError("Trial author source paths are unbound")
    for name, digest in files.items():
        path = PurePosixPath(name)
        if (
            not path.parts or path.is_absolute() or str(path) != name
            or ".." in path.parts or path.parts[0] in {".git", ".stokowski"}
            or digest is not None and not _DIGEST.fullmatch(digest)
        ):
            raise ValueError("Invalid approved trial source path")
    return files


def _checked_postimages(source, files, exited, publisher_uid):
    if (
        type(exited) is not TrialAuthorExit or type(exited.process) is not OpenCodeProcess
        or exited.process.started is not True or type(exited.process.returncode) is not int
        or exited.process.returncode != 0 or exited.child_tree_gone is not True
        or type(exited.author_uid) is not int or exited.author_uid <= 0
        or exited.author_uid == publisher_uid
        or not isinstance(exited.unit_invocation, str)
        or not re.fullmatch(r"[0-9a-f]{32}", exited.unit_invocation)
        or exited.source_commit != source.commit
        or type(exited.postimages) is not tuple or not exited.postimages
    ):
        raise UnconfirmedTurn("Protected author exit or original source is unconfirmed")
    names = set()
    total = 0
    for postimage in exited.postimages:
        if (
            type(postimage) is not TrialAuthorPostimage or postimage.path not in files
            or postimage.path in names or postimage.before_sha256 != files[postimage.path]
            or type(postimage.content) is not bytes
            or sha256(postimage.content).hexdigest() == postimage.before_sha256
        ):
            raise UnconfirmedTurn("Protected author postimage differs from the approved source")
        names.add(postimage.path)
        total += len(postimage.content)
        if total > _MAX_BYTES:
            raise UnconfirmedTurn("Protected author postimages exceed the retained bound")
    return exited.postimages


def bind_trial_author_owner(owner):
    """Return the resolver consumed by serve_trial_author."""
    if (
        type(owner) is not TrialAuthorOwner or type(owner.publisher_uid) is not int
        or owner.publisher_uid <= 0
        or not all(map(callable, (owner.reserve, owner.launch, owner.adopt, owner.status, owner.record_no_start)))
    ):
        raise ValueError("Invalid protected author owner binding")

    def resolve(action, original, prompt):
        if type(original) is not TrialAuthorOriginal or action not in {"status", "run"}:
            raise ValueError("Expected a protected author original")
        if action == "status":
            return owner.status(original)
        source = owner.reserve(original)
        if source is None:
            return owner.status(original)
        files = _source_files(source)
        exited = owner.launch(original, source, prompt)
        if type(exited) is OpenCodeProcess and exited.started is False:
            if exited.returncode is not None:
                raise UnconfirmedTurn("Protected author no-start receipt is inconsistent")
            owner.record_no_start(original, exited)
            result = owner.status(original)
            if result != exited:
                raise UnconfirmedTurn("Protected author no-start was not durably recorded")
            return result
        postimages = _checked_postimages(source, files, exited, owner.publisher_uid)
        # The owner rechecks its fence and trusted checkout preimages during
        # adoption. No output is returned before that original is durable.
        owner.adopt(original, source, exited.unit_invocation, postimages, exited.process)
        return owner.status(original)

    return resolve
