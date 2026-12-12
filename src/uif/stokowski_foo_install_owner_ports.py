"""Installer storage and readback adapters. No activation or owner enrollment."""
from contextlib import contextmanager
from dataclasses import asdict
import fcntl
import os
from pathlib import Path
import re
import stat
from threading import RLock, get_ident

from .handoff_store import Hold, decode, require, wire
from .stokowski_cloudflare.native_composition import (
    _handoff_directory, _publish_private_original, _retained_handoff_bytes,
)
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity
from .stokowski_foo_normal_install_handoff import Active, Intent, Locator, Prepared, Restored
from .stokowski_foo_restarted_publish_readback import ExpectedRestart
from .stokowski_control_normal_delivery import NormalDeliveryContinuation
from .stokowski_normal_terminal_completion import continuation_fingerprint

_LIMIT = 65536


class ProtectedInstallOriginals:
    """Use one pre-existing private owner directory and stable host-wide lock.

    Root/owner provisioning is external. Neither the directory nor lock is
    created from an invocation. Readers use the existing production filenames.
    """

    def __init__(self, root):
        require(type(root) is type(Path()) and root.is_absolute() and root != Path("/")
                and ".." not in root.parts, "foo_install_owner_root")
        self.root = root
        self._mutex = RLock()
        self._locked = None

    @contextmanager
    def lock(self, locator):
        with self._mutex, _handoff_directory(self.root) as directory:
            require(self._locked is None, "foo_install_owner_reentrant")
            fd = os.open("installer.lock", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                         dir_fd=directory)
            try:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError as exc:
                    raise Hold("foo_install_owner_busy") from exc
                self._locked = (directory, fd, locator, get_ident())
                self._held(locator)
                yield
                self._held(locator)
            finally:
                self._locked = None
                os.close(fd)

    def _held(self, locator):
        require(self._locked is not None and type(locator) is Locator and
                re.fullmatch("[0-9a-f]{32}", locator.operation) is not None,
                "foo_install_owner_locator")
        directory, fd, active, thread = self._locked
        require(active == locator and thread == get_ident(), "foo_install_owner_locator")
        lock = os.fstat(fd)
        actual = os.stat("installer.lock", dir_fd=directory, follow_symlinks=False)
        now = self.root.lstat()
        opened = os.fstat(directory)
        require(stat.S_ISREG(lock.st_mode) and lock.st_uid == os.geteuid() and
                stat.S_IMODE(lock.st_mode) == 0o600 and lock.st_nlink == 1 and
                (lock.st_dev, lock.st_ino) == (actual.st_dev, actual.st_ino) and
                (opened.st_dev, opened.st_ino) == (now.st_dev, now.st_ino),
                "foo_install_owner_lock")
        return directory

    def _read(self, locator, name):
        try:
            raw = _retained_handoff_bytes(self._held(locator), name, _LIMIT)
        except FileNotFoundError:
            return None
        doc = decode(raw, limit=_LIMIT)
        require(type(doc) is dict and raw == wire(doc), "foo_install_owner_record")
        return doc

    def _write(self, locator, name, document):
        fd = self._held(locator)
        raw = wire(document)
        require(0 < len(raw) <= _LIMIT, "foo_install_owner_record")
        try:
            _publish_private_original(fd, name, raw, prefix=".installer-record-")
        except FileExistsError:
            pass
        require(_retained_handoff_bytes(self._held(locator), name, _LIMIT) == raw,
                "foo_install_owner_readback")
        os.fsync(fd)

    def read_intent(self, locator):
        row = self._read(locator, "intent-" + locator.operation + ".json")
        if row is None:
            return None
        require(set(row) == {"schema", "locator", "prepared"} and
                row["schema"] == "uif.foo-normal-install-intent/1", "foo_install_owner_intent")
        p = dict(row["prepared"])
        active = p.pop("prior")
        p["prior"] = Active(**{**active, "process": ControlProcessIdentity(**active["process"])})
        return Intent(Locator(**row["locator"]), Prepared(**p))

    def create_intent(self, intent):
        self._write(intent.locator, "intent-" + intent.locator.operation + ".json",
                    {"schema": "uif.foo-normal-install-intent/1", **asdict(intent)})

    def read_original(self, locator):
        return self._read(locator, "install-" + locator.operation + ".json")

    def create_original(self, locator, record):
        require(self.read_intent(locator) is not None and
                (record.get("schema"), record.get("operation"), record.get("continuation_sha256"))
                == ("uif.foo-enrolled-install-original/1", locator.operation, locator.continuation_sha256),
                "foo_install_owner_original")
        self._write(locator, "install-" + locator.operation + ".json", record)

    def record_rollback(self, intent, restored):
        require(self.read_intent(intent.locator) == intent, "foo_install_owner_rollback")
        self._write(intent.locator, "rollback-" + intent.locator.operation + ".json",
                    {"schema": "uif.foo-normal-install-rollback/1", "restored": asdict(restored)})


def bind_bounded_started_native_readback(*, originals, verify_restarted_publish,
                                          read_current, read_frozen_current):
    """Join the durable transaction to the shipped bounded Native readback.

    read_frozen_current must independently attest the exact active original is
    fenced (without changing claim, lease, epoch or authorization). An
    unavailable attester refuses before making any Native request.
    """
    require(type(originals) is ProtectedInstallOriginals and callable(verify_restarted_publish)
            and callable(read_current)
            and (read_frozen_current is None or callable(read_frozen_current)),
            "foo_install_owner_started_binding")

    def rehydrate(intent, selected):
        require(type(intent) is Intent and type(selected) is Active
                and originals.read_intent(intent.locator) == intent,
                "foo_install_owner_started_intent")
        require(read_frozen_current is not None, "foo_install_owner_active_claim_fence_unavailable")

        def current():
            proof = read_current(intent.locator)
            require(type(proof) is NormalDeliveryContinuation and
                    continuation_fingerprint(proof) == intent.locator.continuation_sha256
                    and proof.claim.attempt_id == dict(proof.stage_attempts).get("publish")
                    and read_frozen_current(intent, proof) is True,
                    "foo_install_owner_active_claim_not_fenced")
            return proof

        proof = current()
        binding = proof.candidate.binding
        expected = ExpectedRestart(binding.issue_id, binding.scope_sha256, binding.run,
            intent.prepared.prior.process, selected.process, intent.prepared.checkpoint_sha256,
            intent.locator.continuation_sha256, proof.claim.attempt_id)
        require(verify_restarted_publish(expected) is True and current() == proof
                and originals.read_intent(intent.locator) == intent,
                "foo_install_owner_started_unconfirmed")
        return Restored(selected, proof, expected.checkpoint_sha256)

    return rehydrate


def bind_active_publish_effect_fence(*, read_current, read_frozen_current):
    """Fail closed before activation when no enrolled freeze witness exists."""
    require(callable(read_current) and
            (read_frozen_current is None or callable(read_frozen_current)),
            "foo_install_owner_fence_binding")

    def verify(intent):
        require(type(intent) is Intent and read_frozen_current is not None,
                "foo_install_owner_active_claim_fence_unavailable")
        proof = read_current(intent.locator)
        require(type(proof) is NormalDeliveryContinuation and
                continuation_fingerprint(proof) == intent.locator.continuation_sha256 and
                proof.claim.attempt_id == dict(proof.stage_attempts).get("publish") and
                read_frozen_current(intent, proof) is True and read_current(intent.locator) == proof,
                "foo_install_owner_active_claim_not_fenced")
        return True

    return verify


def bind_enrolled_publish_installer(*, config, fence, installer_unit, native_unit,
                                    enrollment_sha256, originals, read_current, read_canonical,
                                    prepare, verify_protected_prepared, observe_active,
                                    release_transaction, read_release_original, authorize_rollback,
                                    rollback, clock, quiesce=False, bind_started_restore=None):
    """Bind the enrolled effect owner to the Native startup's two IPC routes.

    The selected owner supplies the existing release transaction and its
    independent original reader. No fallback to the stopped-service installer.
    """
    from .stokowski_foo_admission_publication_transport import bind_control_systemd_identity
    from .stokowski_foo_normal_install_handoff import (
        DeploymentOwnerIdentity, InstallerPorts, bind_foo_normal_install_handoff,
    )
    from .stokowski_foo_publish_fence import PublishFence
    from .stokowski_foo_restarted_publish_transport import bind_restarted_publish_client

    require(type(fence) is PublishFence and fence.installation_sha256 == config.installation_sha256
            and installer_unit != native_unit and type(originals) is ProtectedInstallOriginals
            and all(callable(x) for x in (read_current, read_canonical, prepare, verify_protected_prepared,
                observe_active, release_transaction, read_release_original, authorize_rollback, rollback, clock)),
            "foo_publish_installer_enrollment")
    from .stokowski_foo_activation_owner import FooActivationOwner
    installer = bind_control_systemd_identity(installer_unit)
    native = bind_control_systemd_identity(native_unit)

    def owner():
        process = installer()
        require(os.getresuid() == (0, 0, 0) and process.pid == os.getpid(), "foo_publish_installer_owner")
        return DeploymentOwnerIdentity(enrollment_sha256, process)

    client = dict(installation_sha256=config.installation_sha256, endpoint=config.native_workspace_endpoint,
                  installer_uid=0, observe_installer=installer, observe_native=native)
    require(type(quiesce) is bool, "foo_publish_quiesce_mode")
    if quiesce:
        from .stokowski_foo_quiesce_owner import Quiesce
        drain = bind_restarted_publish_client(**client, quiesce=True)
        transaction = release_transaction

        def release_transaction(intent):
            proof = read_current(intent.locator)
            require(fence.frozen(intent, proof)
                    and drain(Quiesce.from_intent(intent, proof)) is True
                    and read_current(intent.locator) == proof and fence.frozen(intent, proof),
                    "foo_publish_drain_unconfirmed")
            transaction(intent)

    activation = FooActivationOwner(originals=originals, native_unit=native_unit,
        observe_active=observe_active, release_transaction=release_transaction,
        read_release_original=read_release_original)
    restore = bind_restarted_publish_client(**client, restore=True)
    observe = bind_restarted_publish_client(**client)
    readers = dict(read_current=read_current, read_frozen_current=fence.frozen)
    rehydrate = bind_bounded_started_native_readback(originals=originals,
        verify_restarted_publish=lambda expected: restore(expected) is True and observe(expected) is True,
        **readers)
    if bind_started_restore is not None:
        require(quiesce and callable(bind_started_restore), "foo_publish_started_binding")
        bind_started_restore(rehydrate)
    ports = InstallerPorts(originals=originals, observe_owner=owner, read_canonical=read_canonical,
        read_current=read_current, prepare=prepare, verify_protected_prepared=verify_protected_prepared,
        observe_active=observe_active, activate=activation.activate, rehydrate=rehydrate,
        authorize_rollback=authorize_rollback, rollback=rollback,
        verify_effect_fence=bind_active_publish_effect_fence(**readers), clock=clock,
        observe_activation_original=activation.observe_activation_original, seal_publish=fence.seal)
    return bind_foo_normal_install_handoff(enrollment_sha256=enrollment_sha256, ports=ports)
