"""Enrolled adapter for the fixed protected dynamic-release helper.

Enrollment supplies reviewed input pins and independent current-claim/fence
readers. No enrollment, seal, claim, rollback or service action is issued here
apart from the helper's single apply. Use under the installer originals lock.
"""
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import os
import stat
from pathlib import Path
import subprocess
from types import ModuleType

from .handoff_store import require, wire
from .stokowski_foo_install_owner_ports import ProtectedInstallOriginals
from .stokowski_foo_normal_install_handoff import Active, Intent, OutcomeUnknown
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity


def _pin(raw):
    return sha256(raw).hexdigest()


@dataclass(frozen=True)
class ReleaseInputs:
    helper: Path
    helper_sha256: str
    bundle: Path
    manifest_sha256: str
    baseline: Path
    baseline_sha256: str


class FooReleaseOwner:
    """Supply release_transaction/read_release_original to FooActivationOwner.

    inputs is resolved by protected enrollment, never from an IPC request.
    verify_prepared authenticates independent selector/rollback review and exact
    input-to-Prepared binding. verify_sealed_claim checks the same current Publish
    claim and durable seal without acquiring, renewing or changing either.
    Missing original phases are uncertain, never permission to replay apply.
    """

    def __init__(self, *, originals, inputs, verify_prepared,
                 verify_sealed_claim, observe_active):
        require(type(originals) is ProtectedInstallOriginals
                and type(inputs) is ReleaseInputs
                and all(callable(v) for v in
                        (verify_prepared, verify_sealed_claim, observe_active)),
                'foo_release_enrollment')
        for path in (inputs.helper, inputs.bundle, inputs.baseline):
            require(isinstance(path, Path) and path.is_absolute()
                    and '..' not in path.parts, 'foo_release_path')
        for pin in (inputs.helper_sha256, inputs.manifest_sha256, inputs.baseline_sha256):
            require(type(pin) is str and len(pin) == 64
                    and all(c in '0123456789abcdef' for c in pin), 'foo_release_pin')
        require(inputs.helper.name in ('apply_foo_dynamic_release.py',
                    f'apply_foo_dynamic_release.{inputs.helper_sha256[:12]}.py'), 'foo_release_helper')
        self.originals, self.inputs = originals, inputs
        self.verify_prepared = verify_prepared
        self.verify_sealed_claim = verify_sealed_claim
        self.observe_active = observe_active
        self._restore_started = None

    def _helper(self):
        # Bootstrap custody checks use the existing protected reader, then execute
        # precisely the pinned helper bytes (not a second installer implementation).
        from .stokowski_cloudflare.ordinary_provisioning import _protected_directory
        i = self.inputs
        with _protected_directory(i.helper.parent, 0) as fd:
            handle = os.open(i.helper.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                             dir_fd=fd)
            with os.fdopen(handle, 'rb') as stream:
                before = os.fstat(stream.fileno())
                require(stat.S_ISREG(before.st_mode) and before.st_uid == 0
                        and not before.st_mode & 0o022 and before.st_nlink == 1
                        and 0 < before.st_size <= 1024 * 1024, 'foo_release_helper_custody')
                raw = stream.read(1024 * 1024 + 1)
                identity = lambda info: (info.st_dev, info.st_ino, info.st_size,
                                         info.st_mtime_ns, info.st_ctime_ns, info.st_mode, info.st_uid)
                require(len(raw) == before.st_size
                        and identity(before) == identity(os.fstat(stream.fileno()))
                        == identity(os.stat(i.helper.name, dir_fd=fd, follow_symlinks=False)),
                        'foo_release_helper_changed')
        require(_pin(raw) == i.helper_sha256, 'foo_release_helper_pin')
        helper = ModuleType('enrolled_foo_dynamic_release')
        helper.__file__ = str(i.helper)
        exec(compile(raw, str(i.helper), 'exec'), helper.__dict__)
        helper.protected_parents(i.helper)
        require(helper.read(i.helper, root=True) == raw, 'foo_release_helper_changed')
        return helper

    def _binding(self, intent):
        require(type(intent) is Intent and
                self.originals.read_intent(intent.locator) == intent, 'foo_release_intent')
        i = self.inputs
        binding = {'schema': 'uif.foo-dynamic-release-binding/1',
                   'intent': asdict(intent), 'inputs': {
                       k: str(v) if isinstance(v, Path) else v
                       for k, v in asdict(i).items()}}
        # Includes checkpoint, predecessor, continuation and all prepared pins.
        return binding, _pin(wire(binding))

    def _inputs(self, intent, helper):
        i = self.inputs
        require(self.verify_prepared(intent, i) is True, 'foo_release_review_binding')
        helper.protected_parents(i.baseline)
        raw = helper.read(i.baseline, root=True, maximum=65536)
        require(_pin(raw) == i.baseline_sha256, 'foo_release_baseline_pin')
        baseline = json.loads(raw)
        require(baseline['schema'] == 'uif.foo-dynamic-baseline/1', 'foo_release_baseline')
        helper.protected_parents(i.bundle / 'manifest.json')
        rows = helper.bundle(i.bundle, i.manifest_sha256)
        selection = [forward for effect, path, forward, rollback in rows
                     if path == helper.SELECTION]
        require(len(selection) == 1 and _pin(selection[0]) == intent.prepared.selection_sha256,
                'foo_release_selection_pin')
        return baseline, rows

    def _phases(self, helper, operation):
        result = {}
        for phase in ('intent', 'stopped', 'files', 'started', 'terminal'):
            path = helper.JOURNAL / (operation + '.apply.' + phase + '.json')
            helper.protected_parents(path)
            raw = helper.read(path, root=True, absent=True, maximum=65536)
            result[phase] = None if raw is None else json.loads(raw)
        return result

    def read_release_original(self, intent):
        binding, operation = self._binding(intent)
        saved = self.originals._read(intent.locator, 'release-' + intent.locator.operation + '.json')
        helper = self._helper()
        phases = self._phases(helper, operation)
        if all(v is None for v in phases.values()):
            return None
        require(saved == binding, 'foo_release_original_binding')
        if any(v is None for v in phases.values()):
            raise OutcomeUnknown('release phases incomplete; reconcile original without replay')
        baseline, rows = self._inputs(intent, helper)
        i = self.inputs
        start, terminal, original = phases['started'], phases['terminal'], phases['intent']
        process = start['process']
        require(original == {'manifest_sha256': i.manifest_sha256,
                    'baseline_sha256': i.baseline_sha256, 'action': 'apply',
                    'predecessor': {'MainPID': str(intent.prepared.prior.process.pid),
                                    'InvocationID': intent.prepared.prior.process.invocation},
                    'holds': baseline['holds']}
                and phases['stopped']['process']['MainPID'] == '0'
                and phases['files'] == {'manifest_sha256': i.manifest_sha256}
                and terminal['status'] == 'installed-paused'
                and terminal['operation_id'] == operation
                and terminal['manifest_sha256'] == i.manifest_sha256
                and terminal['baseline_sha256'] == i.baseline_sha256
                and terminal['holds'] == baseline['holds']
                and terminal['process'] == process, 'foo_release_phase_binding')
        helper.selected_postimages(rows, 'apply')
        helper.protected_sources(rows, 'apply')
        helper.live(baseline, helper.expected_roster_sources(rows, 'apply', baseline))
        selected = self.observe_active()
        p = intent.prepared
        require(type(selected) is Active and selected == Active(
                    ControlProcessIdentity(int(process['MainPID']), process['InvocationID']),
                    p.source_commit, p.release_sha256, p.selection_sha256, p.argv_sha256, p.entry_sha256)
                and selected.process.invocation != p.prior.process.invocation
                and helper.process() == process
                and self.verify_sealed_claim(intent) is True
                and self._phases(helper, operation) == phases, 'foo_release_selected')
        self._binding(intent)
        return {'schema': 'uif.foo-release-activation-original/1', 'intent': asdict(intent),
                'selection_original_sha256': p.selection_sha256, 'selected': asdict(selected)}

    def bind_started_restore(self, restore):
        require(self._restore_started is None and callable(restore), 'foo_release_started_binding')
        self._restore_started = restore

    def _restore_during_start(self, intent, helper, operation, baseline, rows, child):
        # The helper requires the *same* settling roster before writing terminal.
        # Keep the originals lock on this thread. Only the single helper command
        # runs in the worker. Never treat started as a successful installation.
        while not wait([child], timeout=0.25).done:
            try:
                phases = self._phases(helper, operation)
            except json.JSONDecodeError:
                continue  # The helper may still be writing the phase file.
            if phases['terminal'] is not None:
                return
            if phases['started'] is None:
                continue
            i, p = self.inputs, intent.prepared
            process = phases['started']['process']
            require(phases['intent'] == {'manifest_sha256': i.manifest_sha256,
                    'baseline_sha256': i.baseline_sha256, 'action': 'apply',
                    'predecessor': {'MainPID': str(p.prior.process.pid),
                                    'InvocationID': p.prior.process.invocation},
                    'holds': baseline['holds']}
                    and phases['stopped']['process']['MainPID'] == '0'
                    and phases['files'] == {'manifest_sha256': i.manifest_sha256}
                    and helper.process() == process
                    and process['InvocationID'] != p.prior.process.invocation
                    and self._binding(intent)[1] == operation, 'foo_release_started_binding')
            helper.selected_postimages(rows, 'apply')
            helper.protected_sources(rows, 'apply')
            selected = Active(ControlProcessIdentity(int(process['MainPID']), process['InvocationID']),
                p.source_commit, p.release_sha256, p.selection_sha256, p.argv_sha256, p.entry_sha256)
            require(self.observe_active() == selected and self.verify_sealed_claim(intent) is True
                    and helper.process() == process, 'foo_release_started_process')
            self._restore_started(intent, selected)
            return

    def release_transaction(self, intent):
        binding, operation = self._binding(intent)
        name = 'release-' + intent.locator.operation + '.json'
        helper = self._helper()
        if self.originals._read(intent.locator, name) is not None or any(
                v is not None for v in self._phases(helper, operation).values()):
            if self.read_release_original(intent) is None:
                raise OutcomeUnknown('release reserved; no replay')
            return
        baseline, rows = self._inputs(intent, helper)
        require(self.verify_sealed_claim(intent) is True
                and self.observe_active() == intent.prepared.prior, 'foo_release_claim_or_prior')
        helper.live(baseline)  # Includes held(); never stop active work.
        helper.preimages(rows, 'apply')
        helper.protected_sources(rows, 'apply')
        require(helper.process() == {'MainPID': str(intent.prepared.prior.process.pid),
                    'InvocationID': intent.prepared.prior.process.invocation}
                and self.verify_sealed_claim(intent) is True, 'foo_release_predecessor')
        self.originals._write(intent.locator, name, binding)
        i = self.inputs
        try:
            command = ['/usr/bin/python3', '-I', str(i.helper), '--bundle', str(i.bundle),
                '--manifest-sha256', i.manifest_sha256, '--baseline', str(i.baseline),
                '--baseline-sha256', i.baseline_sha256, '--operation-id', operation,
                '--action', 'apply']
            with ThreadPoolExecutor(max_workers=1) as pool:
                child = pool.submit(subprocess.run, command, check=True, capture_output=True, timeout=360)
                if self._restore_started is not None:
                    self._restore_during_start(intent, helper, operation, baseline, rows, child)
                child.result()
        except Exception as exc:
            raise OutcomeUnknown('release reply uncertain; reconcile original without replay') from exc
        if self.read_release_original(intent) is None:
            raise OutcomeUnknown('release original missing; no replay')


def bind_dynamic_publish_installer(*, inputs, verify_release_inputs, originals, fence,
                                   read_current, observe_active, **installer):
    """Use the same protected originals, active observer and seal for both owners."""
    from .stokowski_foo_install_owner_ports import (
        bind_active_publish_effect_fence, bind_enrolled_publish_installer,
    )
    release = FooReleaseOwner(originals=originals, inputs=inputs,
        verify_prepared=verify_release_inputs, observe_active=observe_active,
        verify_sealed_claim=bind_active_publish_effect_fence(
            read_current=read_current, read_frozen_current=fence.frozen))
    return bind_enrolled_publish_installer(originals=originals, fence=fence, quiesce=True,
        read_current=read_current, observe_active=observe_active,
        bind_started_restore=release.bind_started_restore,
        release_transaction=release.release_transaction,
        read_release_original=release.read_release_original, **installer)
