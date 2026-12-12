"""Prepare an immutable canonical develop bundle under the enrolled checkout UID."""
from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import re
import stat
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic

from .effect_authority import SourcePin, pinned_sha
from .handoff_store import require
from .stokowski_foo_refill import ReleasedPublication

MAX_BUNDLE_BYTES = 16 * 1024 * 1024


@dataclass(frozen=True)
class FooCheckoutExport:
    source: SourcePin
    bundle: bytes
    bundle_sha256: str


def bind_foo_checkout_export(*, checkout_uid, scratch, observe_released):
    """Fetch only the protected repository, after a verified deployment and release.

    The caller locates an operation, never a repository, ref, Git configuration
    or filesystem path. The checkout stays private and does not publish state.
    """
    require(type(checkout_uid) is int and checkout_uid > 0 and isinstance(scratch, Path)
            and scratch.is_absolute() and scratch != Path("/") and ".." not in scratch.parts
            and callable(observe_released), "foo_checkout_export_binding")
    repository = "maldous/uif"
    origin = "https://github.com/maldous/uif.git"
    ref = "refs/heads/develop"

    def export(witness):
        require(type(witness) is ReleasedPublication
                and (witness.project, witness.repository) == ("UIF", repository)
                and witness.verified_merge is not None
                and pinned_sha(witness.release_sha256)
                and os.getresuid() == (checkout_uid,) * 3,
                "foo_checkout_export_release")
        key = pinned_sha(witness.completion_sha256)
        require(observe_released(key) == witness, "foo_checkout_export_release_changed")
        root = scratch.lstat()
        require(scratch.resolve(strict=True) == scratch and stat.S_ISDIR(root.st_mode)
                and root.st_uid == checkout_uid and stat.S_IMODE(root.st_mode) == 0o700,
                "foo_checkout_export_scratch")
        deadline = monotonic() + 30
        with TemporaryDirectory(prefix="foo-canonical-develop-", dir=scratch) as directory:
            path = Path(directory)
            repo, bundle = path / "checkout.git", path / "source.bundle"
            env = {"HOME": str(path), "LC_ALL": "C", "PATH": "/usr/bin:/bin",
                   "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
                   "GIT_TERMINAL_PROMPT": "0", "GIT_ALLOW_PROTOCOL": "https"}

            def git(*args, outside=False):
                command = ["/usr/bin/git", "-c", "core.hooksPath=/dev/null"]
                if not outside:
                    command.extend(("-C", str(repo)))
                remaining = deadline - monotonic()
                require(remaining > 0, "foo_checkout_export_timeout")
                return subprocess.run([*command, *args], env=env, check=True, timeout=remaining,
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True).stdout.strip()

            git("init", "--bare", "--", str(repo), outside=True)
            git("fetch", "--no-tags", "--no-recurse-submodules", "--", origin, ref + ":" + ref)
            head = git("rev-parse", "--verify", ref)
            tree = git("rev-parse", "--verify", ref + "^{tree}")
            require(all(re.fullmatch(r"[0-9a-f]{40}", value) for value in (head, tree)),
                    "foo_checkout_export_git_source")
            git("merge-base", "--is-ancestor", witness.verified_merge, head)
            git("bundle", "create", str(bundle), ref)
            require(git("bundle", "list-heads", str(bundle)).split() == [head, ref],
                    "foo_checkout_export_bundle_head")
            with bundle.open("rb") as stream:
                raw = stream.read(MAX_BUNDLE_BYTES + 1)
            require(0 < len(raw) <= MAX_BUNDLE_BYTES, "foo_checkout_export_bundle_size")
            require(git("ls-remote", "--refs", "--", origin, ref).split() == [head, ref]
                    and observe_released(key) == witness, "foo_checkout_export_changed")
        source = SourcePin(repository, "develop", head, head, tree)
        return FooCheckoutExport(source, raw, sha256(raw).hexdigest())

    return export
