"""Read-only bridge to an independently surviving Foo retirement lock holder."""
from contextlib import contextmanager
from hashlib import sha256
import os
from pathlib import Path
from dataclasses import asdict
import stat

from uif.handoff_store import require, digest
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_foo_admission_publication_transport import bind_control_systemd_identity, ControlProcessIdentity
from uif.stokowski_foo_isolation_issuer import validate_isolation_entry, IsolationStopEvidence
from uif.effect_authority import pinned_sha
from uif.stokowski_foo_held_cutover import HeldOverlayIntent
from uif.stokowski_foo_writer_barrier import WriterBarrier
from uif.stokowski_foo_retirement_fence import _read as read_retirement


def _file(path, pin):
    path = Path(path)
    require(path.is_absolute() and path != Path('/') and '..' not in path.parts,
            'foo_bootstrap_exclusion_path')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        row = read_retirement(path, fd, pin)
        info = os.fstat(fd)
        return row, (info.st_dev, info.st_ino, info.st_uid, info.st_mode, info.st_size)
    finally:
        os.close(fd)


def _write_flock(pid, identity):
    target = '%02x:%02x:%d' % (os.major(identity[0]), os.minor(identity[0]), identity[1])
    found = False
    for line in Path('/proc/locks').read_text().splitlines():
        # Typical: 9: FLOCK ADVISORY WRITE 123 08:01:12345 0 EOF
        fields = line.split()
        if (len(fields) == 8 and fields[6:] == ["0","EOF"] and fields[1:4] == ['FLOCK','ADVISORY','WRITE']
                and fields[4] == str(pid) and fields[5] == target):
            found = True
    return found


def _holder_fd(pid, identity):
    try:
        for fd in (Path('/proc')/str(pid)/'fd').iterdir():
            try:
                item = fd.stat()
            except FileNotFoundError:
                continue
            if (item.st_dev, item.st_ino) == identity[:2] and stat.S_ISREG(item.st_mode):
                return True
    except (FileNotFoundError, PermissionError):
        return False
    return False


def bind_foo_bootstrap_exclusion(*, intent, manifest_sha256, original_sha256,
                                 operation_directory, retirement_path, retirement_sha256,
                                 holder_unit, holder_identity, barrier, participant_coverage):
    """Observe independent retirement custody before the seal and after stop.

    The holder must already own the exclusive lock. No acquire, renew, unlock,
    or process control takes place here. The enrolled coverage reader must
    separately verify all actual send paths, including nonparticipants.
    """
    require(type(intent) is HeldOverlayIntent and isinstance(operation_directory, Path)
            and operation_directory.is_absolute() and '..' not in operation_directory.parts
            and sha256(operation_directory.name.encode()).hexdigest() == intent.operation_sha256
            and type(holder_identity) is ControlProcessIdentity and holder_identity.pid != os.getpid()
            and type(barrier) is WriterBarrier and callable(participant_coverage)
            and barrier.installation_sha256 == intent.installation_sha256
            and barrier.operation_sha256 == intent.operation_sha256, 'foo_bootstrap_exclusion_binding')
    manifest = pinned_sha(manifest_sha256)
    pin = pinned_sha(original_sha256)
    unit = bind_control_systemd_identity(holder_unit)
    retirement, inode = _file(retirement_path, retirement_sha256)
    require(retirement['installation_sha256'] == intent.installation_sha256,
            'foo_bootstrap_exclusion_installation')

    def original():
        row = protected_record(operation_directory/'intent.json')
        require(type(row) is dict and digest(row) == pin
                and row.get('operation') == operation_directory.name and row.get('manifest') == manifest
                and row.get('held_intent_sha256') == digest(asdict(intent))
                and row.get('writer_barrier_sha256') == barrier.pin, 'foo_bootstrap_exclusion_original')
        return row

    def holder():
        require(unit() == holder_identity and _file(retirement_path, retirement_sha256) == (retirement,inode)
                and _write_flock(holder_identity.pid,inode) and _holder_fd(holder_identity.pid,inode),
                'foo_bootstrap_exclusion_holder')

    def covered(entry):
        holder()
        before = digest(entry)
        require(participant_coverage(intent,manifest,entry) is True and digest(entry) == before,
                'foo_bootstrap_exclusion_coverage')
        holder()

    def verify_persistent_exclusion(actual_intent, actual_manifest, entry_pin):
        require(actual_intent == intent and actual_manifest == manifest, 'foo_bootstrap_exclusion_scope')
        prior = original()
        found = []
        for phase in ('apply','rollback'):
            path = operation_directory/('held-'+phase+'.json')
            try:
                entry = protected_record(path)
            except FileNotFoundError:
                continue
            if digest(entry) == pinned_sha(entry_pin):
                found.append((phase,path,entry))
        require(len(found) == 1, 'foo_bootstrap_exclusion_entry')
        phase,path,entry = found[0]
        validate_isolation_entry(entry,intent=intent,manifest=manifest,original=prior,barrier=barrier,phase=phase)
        for _ in range(2):
            covered(entry)
            require(barrier.sealed(intent,manifest) and original() == prior and protected_record(path) == entry,
                    'foo_bootstrap_exclusion_changed')
        holder()
        return True

    @contextmanager
    def quiesce_effects(actual_intent, direction, value):
        # The issuer enters before either the seal or the held entry exists.
        # Never require the later stop receipt to authorize the stop itself.
        require(actual_intent == intent and direction in ('forward','rollback')
                and type(value) is IsolationStopEvidence and value.custody_sha256 == intent.custody_sha256,
                'foo_bootstrap_exclusion_scope')
        phase = 'apply' if direction == 'forward' else 'rollback'
        entry = dict(schema='uif.foo-isolation-intent/1',direction=phase,manifest_sha256=manifest,
            intent=asdict(intent),original_sha256=pin,writer_barrier_sha256=barrier.pin,
            **{key:getattr(value,key) for key in ('capture_sha256','accounting_epoch','accounting_baseline',
                'accounting_gap_sha256','direct_evidence_sha256','predecessor_invocation','release_sha256')})
        validate_isolation_entry(entry,intent=intent,manifest=manifest,original=original(),barrier=barrier,phase=phase)
        path = operation_directory/('held-'+phase+'.json')
        require(not os.path.lexists(path), 'foo_bootstrap_exclusion_replay')

        def excluded():
            original()
            covered(entry)
            if os.path.lexists(path):
                require(protected_record(path) == entry, 'foo_bootstrap_exclusion_changed')
            holder()
            return True

        excluded()
        yield excluded
        verify_persistent_exclusion(intent,manifest,digest(entry))

    return quiesce_effects,verify_persistent_exclusion
