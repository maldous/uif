"""Process-independent admission barrier for enrolled Foo send paths.

This seals future local admissions. A crashed writer can leave a request
accepted elsewhere. Only its actual owner can reconcile that original.
Consequently the coupled installer still requires its independent exclusion,
Accounting, remote quiescence and custody observations.
"""
from contextlib import contextmanager, nullcontext
from dataclasses import asdict, dataclass
import fcntl
import os
from pathlib import Path

from .effect_authority import pinned_sha
from .handoff_store import Hold, digest, require, wire

_active = None


@dataclass(frozen=True)
class WriterBarrier:
    directory: Path
    device: int
    inode: int
    installation_sha256: str
    operation_sha256: str

    def __post_init__(self):
        pinned_sha(self.installation_sha256)
        pinned_sha(self.operation_sha256)
        require(isinstance(self.directory, Path) and self.directory.is_absolute()
                and self.directory != Path('/') and '..' not in self.directory.parts
                and type(self.device) is int and self.device >= 0
                and type(self.inode) is int and self.inode > 0, 'foo_writer_directory')

    @property
    def pin(self):
        return digest(asdict(self) | {'directory': str(self.directory)})

    @property
    def leaf(self):
        # Changing the operation id must never reopen an existing seal.
        return 'held-writers-' + self.installation_sha256 + '.json'

    @contextmanager
    def _lock(self, mode):
        from .stokowski_cloudflare.ordinary_provisioning import _protected_directory
        with _protected_directory(self.directory, 0) as fd:
            try:
                fcntl.flock(fd, mode | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise Hold('foo_writer_busy') from exc
            info = os.fstat(fd)
            require((info.st_dev, info.st_ino) == (self.device, self.inode),
                    'foo_writer_directory_changed')
            yield fd

    @contextmanager
    def sending(self):
        from .stokowski_cloudflare.ordinary_provisioning import _read_record_at
        with self._lock(fcntl.LOCK_SH) as fd:
            require(_read_record_at(fd, self.leaf, 0) is None, 'foo_writer_sealed')
            yield

    def _record(self, intent, manifest):
        from .stokowski_foo_held_cutover import HeldOverlayIntent
        require(type(intent) is HeldOverlayIntent
                and intent.installation_sha256 == self.installation_sha256
                and intent.operation_sha256 == self.operation_sha256, 'foo_writer_intent')
        return wire(dict(schema='uif.foo-local-writer-seal/1', barrier_sha256=self.pin,
                         intent_sha256=digest(asdict(intent)), manifest_sha256=pinned_sha(manifest)))

    def seal(self, intent, manifest, verify_exclusion):
        """Close under the same lock held for every send. Never remove the seal."""
        from .stokowski_cloudflare.ordinary_provisioning import _publish_at
        raw = self._record(intent, manifest)
        with self._lock(fcntl.LOCK_EX) as fd:
            require(os.getresuid() == (0, 0, 0) and verify_exclusion() is True, 'foo_writer_owner')
            _publish_at(fd, self.leaf, raw, 0)
        require(self.sealed(intent, manifest) and verify_exclusion() is True, 'foo_writer_seal_changed')

    def sealed(self, intent, manifest):
        from .stokowski_cloudflare.ordinary_provisioning import _read_record_at
        expected = self._record(intent, manifest)
        with self._lock(fcntl.LOCK_SH) as fd:
            return _read_record_at(fd, self.leaf, 0) == expected


def enroll_writer(barrier):
    """Launcher-only enrollment. Sealed owners may start for paused readback."""
    global _active
    require(_active is None and type(barrier) is WriterBarrier, 'foo_writer_enrollment')
    with barrier._lock(fcntl.LOCK_SH):
        _active = barrier


def guard_send():
    # Services outside the held profile keep their original behavior.
    return nullcontext() if _active is None else _active.sending()
