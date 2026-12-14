"""Process-independent admission barrier for enrolled Foo send paths.

This seals future local admissions. A crashed writer can leave a request
accepted elsewhere. Only its actual owner can reconcile that original.
Consequently the coupled installer still requires its independent exclusion,
Accounting, remote quiescence and custody observations.
"""
from contextlib import contextmanager, nullcontext
from dataclasses import asdict, dataclass
import fcntl
from hashlib import sha256
import os
from pathlib import Path

from .effect_authority import pinned_sha
from .handoff_store import Hold, decode, digest, require, wire
from .quota_handoff import token
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity
from .stokowski_foo_held_cutover import HeldOverlayIntent, HeldReservation

_active = _active_successor = _pending_successor = None


def selected_owner_release(binding, config):
    """Require both sides of the enrolled mapping, including for inverse startup."""
    row = binding.row
    physical = getattr(config, 'physical_release_sha256', None)
    split = row.get('schema') in ('uif.foo-isolated-readers/2', 'uif.foo-isolated-readers/3')
    require(split == (physical is not None)
            and split == ('owner_release_binding_sha256' in row), 'foo_writer_release_mapping')
    if not split:
        return config.release_sha256
    require(row['owner_release_binding_sha256'] == pinned_sha(config.release_sha256)
            and row['release_sha256'] == pinned_sha(physical) != config.release_sha256
            and binding.barrier == config.writer_barrier
            and row['operation_sha256'] == binding.barrier.operation_sha256
            and row['installation_sha256'] == config.installation_sha256,
            'foo_writer_release_mapping')
    return physical


@dataclass(frozen=True)
class SuccessorSendReadback:
    """An enrolled, authenticated successor observation, never CLI input."""

    operation_sha256: str
    selection_sha256: str
    release_sha256: str
    identity: ControlProcessIdentity
    paused_projects: tuple[str, ...]
    reservations: tuple[HeldReservation, ...]

    def __post_init__(self):
        for value in (self.operation_sha256, self.selection_sha256, self.release_sha256):
            pinned_sha(value)
        require(type(self.identity) is ControlProcessIdentity
                and type(self.paused_projects) is tuple
                and all(token(project) for project in self.paused_projects)
                and self.paused_projects == tuple(sorted(set(self.paused_projects)))
                and type(self.reservations) is tuple and self.reservations
                and all(type(row) is HeldReservation for row in self.reservations)
                and tuple(row.fence_sha256 for row in self.reservations)
                    == tuple(sorted({row.fence_sha256 for row in self.reservations})),
                'foo_writer_successor_readback')


@dataclass(frozen=True)
class ImmutableSealEvidence:
    """Read-only proof of one original seal. It grants no sending authority."""

    barrier_sha256: str
    operation_sha256: str
    manifest_sha256: str
    seal_sha256: str

    def __post_init__(self):
        for value in asdict(self).values():
            pinned_sha(value)


class SuccessorSendBinding:
    """Read-side send guard bound to one sealed, reviewed successor."""

    def __init__(self, barrier, record, seal, *, expected_projects, read_successor, verify_exclusion):
        require(type(barrier) is WriterBarrier and type(record) is dict
                and type(seal) is bytes
                and type(expected_projects) is tuple and 'UIF' in expected_projects
                and all(token(project) for project in expected_projects)
                and expected_projects == tuple(sorted(set(expected_projects)))
                and callable(read_successor) and callable(verify_exclusion),
                'foo_writer_successor_binding')
        self.barrier, self.record, self.seal = barrier, record, seal
        self.expected_projects = expected_projects
        self.read_successor, self.verify_exclusion = read_successor, verify_exclusion

    def _eligible(self, value):
        require(type(value) is SuccessorSendReadback
                and value.operation_sha256 == self.record['operation_sha256']
                and value.selection_sha256 == self.record['selection_sha256']
                and value.release_sha256 == self.record['release_sha256']
                and asdict(value.identity) == self.record['identity']
                and value.paused_projects == tuple(self.record['paused_projects'])
                and digest([asdict(row) for row in value.reservations]) == self.record['reservations_sha256']
                and value.paused_projects == tuple(project for project in self.expected_projects if project != 'UIF')
                and digest({'projects': self.expected_projects,
                            'reservations': [asdict(row) for row in value.reservations]})
                    == self.record['custody_sha256']
                and self.verify_exclusion() is True,
                'foo_writer_successor_changed')

    @contextmanager
    def sending(self):
        """Re-observe the selected successor around every guarded send."""
        with self.barrier._lock(fcntl.LOCK_SH) as fd:
            require(self.barrier._successor_record(fd, self.barrier.leaf) == self.seal
                    and self.barrier._successor_record(fd) == wire(self.record),
                    'foo_writer_successor_seal_changed')
            before = self.read_successor()
            self._eligible(before)
            try:
                yield
            finally:
                after = self.read_successor()
                self._eligible(after)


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

    @property
    def successor_leaf(self):
        return 'held-successor-' + self.installation_sha256 + '.json'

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
        require(type(intent) is HeldOverlayIntent
                and intent.installation_sha256 == self.installation_sha256
                and intent.operation_sha256 == self.operation_sha256, 'foo_writer_intent')
        return wire(dict(schema='uif.foo-local-writer-seal/1', barrier_sha256=self.pin,
                         intent_sha256=digest(asdict(intent)), manifest_sha256=pinned_sha(manifest)))

    def _successor_record(self, fd, leaf=None):
        from .stokowski_cloudflare.ordinary_provisioning import _read_record_at
        return _read_record_at(fd, self.successor_leaf if leaf is None else leaf, 0)

    def _decode_successor(self, raw):
        value = decode(raw, limit=4096)
        require(raw == wire(value) and set(value) == {
                    'schema', 'barrier_sha256', 'operation_sha256', 'manifest_sha256',
                    'seal_sha256', 'selection_sha256', 'release_sha256', 'identity',
                    'paused_projects', 'reservations_sha256', 'custody_sha256'}
                and value['schema'] == 'uif.foo-successor-writer-admission/1'
                and value['barrier_sha256'] == self.pin
                and type(value['identity']) is dict and set(value['identity']) == {'pid', 'invocation'}
                and type(value['paused_projects']) is list,
                'foo_writer_successor_record')
        for key in ('operation_sha256', 'manifest_sha256', 'seal_sha256', 'selection_sha256', 'release_sha256',
                    'reservations_sha256', 'custody_sha256'):
            pinned_sha(value[key])
        ControlProcessIdentity(**value['identity'])
        paused = tuple(value['paused_projects'])
        require(paused == tuple(sorted(set(paused))), 'foo_writer_successor_record')
        return value

    def successor_entered(self):
        """Whether any valid successor admission original exists for this barrier."""
        with self._lock(fcntl.LOCK_SH) as fd:
            raw = self._successor_record(fd)
            if raw is None:
                return False
            self._decode_successor(raw)
            return True

    def _successor(self, intent, manifest, selection, readback, expected_projects):
        require(type(intent) is HeldOverlayIntent
                and intent.installation_sha256 == self.installation_sha256
                and intent.operation_sha256 == self.operation_sha256
                and type(readback) is SuccessorSendReadback
                and readback.identity.invocation != intent.predecessor_invocation
                and readback.operation_sha256 == intent.operation_sha256
                and readback.selection_sha256 == pinned_sha(selection)
                and readback.release_sha256 == intent.successor_release_sha256
                and type(expected_projects) is tuple and 'UIF' in expected_projects
                and all(token(project) for project in expected_projects)
                and expected_projects == tuple(sorted(set(expected_projects)))
                and readback.paused_projects == tuple(project for project in expected_projects if project != 'UIF'),
                'foo_writer_successor_eligibility')
        require(digest({'projects': expected_projects,
                        'reservations': [asdict(row) for row in readback.reservations]})
                == intent.custody_sha256, 'foo_writer_successor_custody')
        return dict(schema='uif.foo-successor-writer-admission/1', barrier_sha256=self.pin,
                    operation_sha256=intent.operation_sha256, manifest_sha256=pinned_sha(manifest),
                    seal_sha256=sha256(self._record(intent, manifest)).hexdigest(),
                    selection_sha256=pinned_sha(selection), release_sha256=intent.successor_release_sha256,
                    identity=asdict(readback.identity), paused_projects=list(readback.paused_projects),
                    reservations_sha256=digest([asdict(row) for row in readback.reservations]),
                    custody_sha256=intent.custody_sha256)

    def activate_successor(self, intent, manifest, selection, *, expected_projects,
                           read_successor, verify_exclusion):
        """Durably admit only the exact selected successor beside its old seal."""
        from .stokowski_cloudflare.ordinary_provisioning import _publish_at
        require(callable(read_successor) and callable(verify_exclusion),
                'foo_writer_successor_binding')
        seal = self._record(intent, manifest)
        with self._lock(fcntl.LOCK_EX) as fd:
            require(os.getresuid() == (0, 0, 0) and verify_exclusion() is True
                    and self._successor_record(fd, self.leaf) == seal,
                    'foo_writer_successor_owner')
            first = self._successor(intent, manifest, selection, read_successor(), expected_projects)
            raw = wire(first)
            existing = self._successor_record(fd, self.successor_leaf)
            if existing is None:
                require(self._successor(intent, manifest, selection, read_successor(), expected_projects) == first
                        and self._successor_record(fd, self.leaf) == seal and verify_exclusion() is True,
                        'foo_writer_successor_changed')
                _publish_at(fd, self.successor_leaf, raw, 0)
            else:
                require(existing == raw, 'foo_writer_successor_already_sealed')
            require(self._successor(intent, manifest, selection, read_successor(), expected_projects) == first
                    and self._successor_record(fd, self.leaf) == seal
                    and self._successor_record(fd) == raw and verify_exclusion() is True,
                    'foo_writer_successor_changed')
        return SuccessorSendBinding(self, first, seal, expected_projects=expected_projects,
                                    read_successor=read_successor,
                                    verify_exclusion=verify_exclusion)

    def bind_successor(self, intent, manifest, *, expected_projects, read_successor, verify_exclusion):
        """Read the immutable admission in a fresh process, without reopening it."""
        seal = self._record(intent, manifest)
        with self._lock(fcntl.LOCK_SH) as fd:
            require(self._successor_record(fd, self.leaf) == seal, 'foo_writer_successor_seal_changed')
            raw = self._successor_record(fd)
            require(raw is not None, 'foo_writer_successor_missing')
            record = self._decode_successor(raw)
            require(record['operation_sha256'] == intent.operation_sha256
                    and record['manifest_sha256'] == pinned_sha(manifest)
                    and record['release_sha256'] == intent.successor_release_sha256
                    and record['custody_sha256'] == intent.custody_sha256
                    and record['seal_sha256'] == sha256(seal).hexdigest(),
                    'foo_writer_successor_record')
        binding = SuccessorSendBinding(self, record, seal, expected_projects=expected_projects,
                                       read_successor=read_successor,
                                       verify_exclusion=verify_exclusion)
        first, second = read_successor(), read_successor()
        require(self._successor(intent, manifest, record['selection_sha256'], first, expected_projects)
                == record, 'foo_writer_successor_record')
        binding._eligible(first)
        require(second == first, 'foo_writer_successor_changed')
        return binding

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

    def read_immutable_seal_evidence(self, intent, manifest):
        """Read the protected original without taking, testing or granting a lock.

        Native and Probe use this while a successor owns the exclusive barrier.
        The result is a proof record only. It cannot enter ``sending``, admit a
        successor, or be converted into a writer permit.
        """
        from .stokowski_cloudflare.ordinary_provisioning import _protected_directory, _read_record_at
        expected = self._record(intent, manifest)
        with _protected_directory(self.directory, 0) as fd:
            info = os.fstat(fd)
            # _protected_directory has already proved root ownership, no
            # mutable permissions and exact 0755 mode. Keep the enrolled inode
            # check local to this barrier as well.
            require((info.st_dev, info.st_ino) == (self.device, self.inode),
                    'foo_writer_directory_changed')
            # Deliberately do not flock and do not inspect successor_leaf.
            require(_read_record_at(fd, self.leaf, 0) == expected,
                    'foo_writer_immutable_seal_changed')
            current = os.fstat(fd)
            require((current.st_dev, current.st_ino) == (self.device, self.inode),
                    'foo_writer_directory_changed')
        return ImmutableSealEvidence(barrier_sha256=self.pin,
            operation_sha256=self.operation_sha256, manifest_sha256=pinned_sha(manifest),
            seal_sha256=sha256(expected).hexdigest())


def enroll_writer(barrier, *, deferred=None):
    """Launcher-only enrollment. Sealed owners may start for paused readback."""
    global _active, _pending_successor
    require(_active is None and type(barrier) is WriterBarrier
            and (deferred is None or type(deferred) is DeferredSuccessor
                 and deferred.barrier == barrier), 'foo_writer_enrollment')
    with barrier._lock(fcntl.LOCK_SH):
        _active = barrier
        _pending_successor = deferred


def enroll_successor_writer(binding):
    """Launcher-only enrollment of a durably authenticated successor binding."""
    global _active_successor
    require(_active_successor is None and type(binding) is SuccessorSendBinding
            and _active == binding.barrier,
            'foo_writer_successor_enrollment')
    # Binding creation rereads the immutable admission. Its first send will
    # reread it and the live selected successor again under the shared lock.
    _active_successor = binding


@dataclass(frozen=True)
class DeferredSuccessor:
    """Reopen the admission under the original seal on each send, including the first."""

    barrier: WriterBarrier
    intent: HeldOverlayIntent
    manifest: str
    selection: str
    expected_projects: tuple[str, ...]
    reader_factory: object

    def __post_init__(self):
        require(type(self.barrier) is WriterBarrier and type(self.intent) is HeldOverlayIntent
                and callable(self.reader_factory) and type(self.expected_projects) is tuple
                and 'UIF' in self.expected_projects
                and tuple(sorted(set(self.expected_projects))) == self.expected_projects,
                'foo_writer_successor_factory')
        self.barrier._record(self.intent, self.manifest)
        pinned_sha(self.selection)

    def check_scope(self, binding, config):
        row = binding.row
        require(binding.barrier == config.writer_barrier == self.barrier
                and row.get('isolated_direction') == 'forward'
                and row['installation_sha256'] == self.intent.installation_sha256 == config.installation_sha256
                and row['operation_sha256'] == self.intent.operation_sha256
                and row['release_sha256'] == self.intent.successor_release_sha256
                == selected_owner_release(binding, config)
                and row['selection_sha256'] == self.selection, 'foo_writer_successor_scope')

    @contextmanager
    def sending(self):
        require(self.barrier.successor_entered(), 'foo_writer_successor_missing')
        readers = self.reader_factory()
        require(type(readers) is tuple and len(readers) == 2 and all(callable(item) for item in readers),
                'foo_writer_successor_factory')
        binding = self.barrier.bind_successor(self.intent, self.manifest,
            expected_projects=self.expected_projects, read_successor=readers[0], verify_exclusion=readers[1])
        require(binding.record['selection_sha256'] == self.selection, 'foo_writer_successor_scope')
        with binding.sending():
            yield


def guard_send(barrier=None):
    """Enter only the enrolled successor for this barrier, never a global bypass."""
    require(barrier is None or type(barrier) is WriterBarrier, 'foo_writer_guard_binding')
    if _pending_successor is not None and (barrier is None or _pending_successor.barrier == barrier):
        return _pending_successor.sending()
    if _active_successor is not None and (barrier is None or _active_successor.barrier == barrier):
        return _active_successor.sending()
    if barrier is not None:
        return barrier.sending()
    return nullcontext() if _active is None else _active.sending()


def successor_ready():
    """Check admission without sending. A raw or absent enrollment cannot start a tick."""
    deferred = _pending_successor
    if type(deferred) is not DeferredSuccessor or deferred.barrier != _active:
        return False
    if not deferred.barrier.successor_entered():
        return False
    with deferred.sending():
        return True
