"""Close the actual Git send path before restarting an admitted Publish.

The release owner and both Native incarnations share the same protected
directory. The permanent seal applies to one run, even on loss of the reply.
No claim or external publication is created or renewed here.
"""
from contextlib import contextmanager
from dataclasses import asdict, dataclass
import fcntl
import os
from pathlib import Path

from .effect_authority import pinned_sha
from .handoff_store import Hold, digest, require, wire
from .stokowski_cloudflare.ordinary_provisioning import (
    _protected_directory, _publish_at, _read_record_at,
)
from .stokowski_foo_normal_install_handoff import Intent
from .stokowski_normal_terminal_completion import continuation_fingerprint


@dataclass(frozen=True)
class PublishFence:
    directory: Path
    installation_sha256: str
    device: int
    inode: int

    def __post_init__(self):
        pinned_sha(self.installation_sha256)
        require(isinstance(self.directory, Path) and self.directory.is_absolute()
                and self.directory != Path("/") and ".." not in self.directory.parts
                and type(self.device) is int and self.device >= 0
                and type(self.inode) is int and self.inode > 0, "foo_publish_fence_directory")

    @contextmanager
    def _lock(self, mode):
        with _protected_directory(self.directory, 0) as fd:
            try:
                fcntl.flock(fd, mode | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise Hold("foo_publish_in_flight") from exc
            info = os.fstat(fd)
            require((info.st_dev, info.st_ino) == (self.device, self.inode),
                    "foo_publish_fence_replaced")
            yield fd

    def _leaf(self, binding):
        # Do not let a different operation or candidate sidestep this run.
        key = digest([self.installation_sha256, binding.repo, binding.issue_id,
                      binding.scope_sha256, binding.run])
        return "published-" + key + ".json"

    @contextmanager
    def sending(self, binding):
        with self._lock(fcntl.LOCK_SH) as fd:
            require(_read_record_at(fd, self._leaf(binding), 0) is None,
                    "foo_publish_already_sealed")
            yield

    def _record(self, intent, proof):
        require(type(intent) is Intent and proof.installation_sha256 == self.installation_sha256
                and proof.claim.project == "UIF"
                and proof.claim.attempt_id == dict(proof.stage_attempts)["publish"]
                and continuation_fingerprint(proof) == intent.locator.continuation_sha256,
                "foo_publish_fence_original")
        return wire({"schema": "uif.foo-publish-seal/1",
                     "intent_sha256": digest(asdict(intent)),
                     "continuation_sha256": continuation_fingerprint(proof),
                     "attempt_sha256": digest(proof.claim.attempt_id),
                     "checkpoint_sha256": intent.prepared.checkpoint_sha256,
                     "previous": asdict(intent.prepared.prior.process)})

    def seal(self, intent, proof):
        require(os.geteuid() == 0, "foo_publish_fence_owner")
        raw = self._record(intent, proof)
        with self._lock(fcntl.LOCK_EX) as fd:
            _publish_at(fd, self._leaf(proof.candidate.binding), raw, 0)

    def frozen(self, intent, proof):
        with self._lock(fcntl.LOCK_SH) as fd:
            return _read_record_at(fd, self._leaf(proof.candidate.binding), 0) == self._record(intent, proof)

    def permits_restore(self, expected, proof):
        from .handoff_store import decode
        with self._lock(fcntl.LOCK_SH) as fd:
            raw = _read_record_at(fd, self._leaf(proof.candidate.binding), 0)
            if raw is None:
                return False
            row = decode(raw, limit=4096)
            return (proof.installation_sha256 == self.installation_sha256
                    and row["schema"] == "uif.foo-publish-seal/1"
                    and row["intent_sha256"] == getattr(expected, "intent_sha256", row["intent_sha256"])
                    and row["continuation_sha256"] == expected.continuation_sha256
                    == continuation_fingerprint(proof)
                    and row["checkpoint_sha256"] == expected.checkpoint_sha256
                    and row["previous"] == asdict(expected.previous)
                    and row["attempt_sha256"] == digest(expected.publish_attempt_id))
