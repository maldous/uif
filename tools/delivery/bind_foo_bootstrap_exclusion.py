"""Separate retirement and ordinary-install lock owner and read-only installer bridge."""
from contextlib import ExitStack, contextmanager
import fcntl
from hashlib import sha256
import os
from pathlib import Path
from dataclasses import asdict
import stat

from uif.handoff_store import Hold, require, digest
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


def _ordinary_lock(profile_path, profile_pin, installation, installer_unit):
    """Resolve the protected predecessor site even after the service has stopped."""
    site = protected_record(profile_path)
    require(digest(site) == pinned_sha(profile_pin)
            and site['schema'] == 'uif.foo-install-site/1'
            and site['installation_sha256'] == pinned_sha(installation)
            and site['installer_unit'] == installer_unit,
            'foo_bootstrap_ordinary_site')
    root = Path(site['install_root'])
    require(root.is_absolute() and root != Path('/') and '..' not in root.parts
            and str(root) == site['install_root'], 'foo_bootstrap_ordinary_path')
    for folder in (root, *root.parents):
        info = folder.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022,
                'foo_bootstrap_ordinary_parent')
    path = root / 'installer.lock'
    item = path.lstat()
    require(stat.S_ISREG(item.st_mode) and item.st_uid == 0 and item.st_nlink == 1
            and stat.S_IMODE(item.st_mode) == 0o600, 'foo_bootstrap_ordinary_lock')
    return path, (item.st_dev, item.st_ino)


def _pair(*, retirement_path, retirement_sha256, installation_sha256, installer_profile,
          installer_profile_sha256, installer_unit):
    retirement, inode = _file(retirement_path, retirement_sha256)
    require(retirement['installation_sha256'] == installation_sha256,
            'foo_bootstrap_exclusion_installation')
    ordinary = _ordinary_lock(installer_profile, installer_profile_sha256,
                              installation_sha256, installer_unit)
    require(inode[:2] != ordinary[1], 'foo_bootstrap_exclusion_alias')
    return ((Path(retirement_path), inode[:2]), ordinary)


def _owns_pair(pid, pair):
    return all(_write_flock(pid, inode) and _holder_fd(pid, inode) for _,inode in pair)


@contextmanager
def _acquire_pair(pair):
    with ExitStack() as stack:
        for path, inode in pair:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
            stack.callback(os.close, fd)
            item = os.fstat(fd)
            require(stat.S_ISREG(item.st_mode) and (item.st_dev, item.st_ino) == inode
                    and os.path.samestat(item, path.lstat()), 'foo_bootstrap_lock_changed')
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise Hold('foo_bootstrap_lock_busy') from exc
        yield


def _selected_installer(unit, profile, pin):
    """Only acquire the lock selected by the live predecessor MainPID."""
    identity = bind_control_systemd_identity(unit)
    before = identity()
    raw = (Path('/proc') / str(before.pid) / 'cmdline').read_bytes()
    argv = raw.rstrip(b'\0').split(b'\0')
    # Require the exact option tail so abbreviations or duplicate flags cannot
    # make the effective parser choose a different site.
    require(argv[-4:] == [b'--profile', os.fsencode(profile), b'--profile-sha256', pin.encode('ascii')]
            and not any(arg.startswith(b'--pro') for arg in argv[:-4])
            and before == identity(), 'foo_bootstrap_ordinary_selection')
    return before


def serve_bootstrap_locks(*, holder_unit, installation_sha256, retirement_path,
                          retirement_sha256, installer_profile, installer_profile_sha256,
                          installer_unit):
    """Run as a dedicated systemd MainPID, independent of the release client.

    No client connection, timeout, or signal from the installer ends custody.
    The service manager owns teardown. The verifier never restarts this process.
    """
    import signal
    require(os.getresuid() == (0,0,0) and holder_unit != installer_unit,
            'foo_bootstrap_lock_principal')
    identity = bind_control_systemd_identity(holder_unit)
    owner = identity()
    require(owner.pid == os.getpid(), 'foo_bootstrap_lock_principal')
    def enrolled():
        return _pair(installation_sha256=installation_sha256, retirement_path=retirement_path,
                     retirement_sha256=retirement_sha256, installer_profile=installer_profile,
                     installer_profile_sha256=installer_profile_sha256, installer_unit=installer_unit)
    selected = _selected_installer(installer_unit, installer_profile, installer_profile_sha256)
    pair = enrolled()
    with _acquire_pair(pair):
        require(selected == _selected_installer(installer_unit, installer_profile, installer_profile_sha256),
                'foo_bootstrap_ordinary_selection')
        require(enrolled() == pair and identity() == owner and _owns_pair(owner.pid,pair),
                'foo_bootstrap_lock_changed')
        while True:
            signal.pause()


def bind_foo_bootstrap_exclusion(*, intent, manifest_sha256, original_sha256,
                                 operation_directory, retirement_path, retirement_sha256,
                                 installer_profile, installer_profile_sha256, installer_unit,
                                 holder_unit, holder_identity, barrier, participant_coverage):
    """Observe independent retirement custody before the seal and after stop.

    The holder must already own both exclusive locks. No acquire, renew, unlock,
    or process control takes place here. The enrolled coverage reader must
    separately verify all actual send paths, including nonparticipants.
    """
    require(type(intent) is HeldOverlayIntent and isinstance(operation_directory, Path)
            and operation_directory.is_absolute() and '..' not in operation_directory.parts
            and sha256(operation_directory.name.encode()).hexdigest() == intent.operation_sha256
            and type(holder_identity) is ControlProcessIdentity and holder_identity.pid != os.getpid()
            and holder_unit != installer_unit
            and type(barrier) is WriterBarrier and callable(participant_coverage)
            and barrier.installation_sha256 == intent.installation_sha256
            and barrier.operation_sha256 == intent.operation_sha256, 'foo_bootstrap_exclusion_binding')
    manifest = pinned_sha(manifest_sha256)
    pin = pinned_sha(original_sha256)
    unit = bind_control_systemd_identity(holder_unit)
    def enrolled():
        return _pair(installation_sha256=intent.installation_sha256, retirement_path=retirement_path,
                     retirement_sha256=retirement_sha256, installer_profile=installer_profile,
                     installer_profile_sha256=installer_profile_sha256, installer_unit=installer_unit)
    pair = enrolled()

    def original():
        row = protected_record(operation_directory/'intent.json')
        require(type(row) is dict and digest(row) == pin
                and row.get('operation') == operation_directory.name and row.get('manifest') == manifest
                and row.get('held_intent_sha256') == digest(asdict(intent))
                and row.get('writer_barrier_sha256') == barrier.pin, 'foo_bootstrap_exclusion_original')
        return row

    def holder():
        require(unit() == holder_identity and enrolled() == pair
                and _owns_pair(holder_identity.pid,pair) and unit() == holder_identity,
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
            # activate_successor already owns the exclusive writer lock. Read
            # the exact immutable seal without recursively taking a shared lock.
            seal = barrier.read_immutable_seal_evidence(intent,manifest)
            require(seal.barrier_sha256 == barrier.pin and seal.operation_sha256 == intent.operation_sha256
                    and seal.manifest_sha256 == manifest and original() == prior and protected_record(path) == entry,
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
