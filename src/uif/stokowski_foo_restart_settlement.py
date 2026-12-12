"""Verify the reopened Publish on the owner loop before clearing a maintenance pause."""
import asyncio
from dataclasses import asdict, dataclass, replace
from functools import wraps
import logging
import os

from .handoff_store import digest, wire
from .stokowski_cloudflare.native_composition import (
    _handoff_directory, _publish_private_original, _retained_handoff_bytes,
    _rename_private_noreplace,
)

from .handoff_store import decode, require
from .stokowski_cloudflare.launcher import (
    OrdinaryAdmissionCandidate, _guard_native_resume, _native_retirement_admission,
)
from .stokowski_foo_publication_completion import validate_publication_completion
from .stokowski_foo_restarted_publish_owner import read_restarted_publish_settlement
from .stokowski_foo_restarted_publish_readback import ExpectedRestart, bind_restarted_publish_readback
from .stokowski_normal_delivery_native import current_verified_delivery


@dataclass(frozen=True)
class RestartSettlementAssessment:
    issue_id: str
    publish_attempt_id: str
    checkpoint_sha256: str
    disposition: str


def bind_restart_settlement_assessment(*, composition, native_uid, observe_native,
                                       fence, observe_completion):
    """Use enrolled evidence readers on the existing owner loop, without effects.

    This is a diagnostic port, not a resume message or an admission gate. A
    caller must not interpret either disposition as permission to unpause.
    """
    require(callable(observe_native) and callable(observe_completion),
            "foo_restart_settlement_binding")

    async def assess(expected):
        require(type(expected) is ExpectedRestart, "foo_restart_settlement_expected")
        owner, loop = composition.ordinary_native_broker()._owner("UIF")
        require(asyncio.get_running_loop() is loop and owner.project_name == "UIF"
                and owner.pool is not None, "foo_restart_settlement_owner")
        key = expected.issue_id
        attempt = owner.running.get(key)
        record = getattr(attempt, "settlement_record", None)

        def retained():
            require(composition.ordinary_native_broker()._owner("UIF") == (owner, loop)
                    and owner.running.get(key) is attempt and attempt is not None
                    and attempt.status == "settling" and attempt.state_name == "publish"
                    and attempt.settlement_record is record and type(record) is dict
                    and key in owner.claimed and key not in owner._pending_gates
                    and (owner._issue_current_state.get(key), owner._issue_state_runs.get(key))
                        == ("publish", expected.run)
                    and record.get("kind") == "worker" and record.get("event") == "complete"
                    and record.get("phase") == "transition" and not record.get("attempted")
                    and "native_terminal_original" not in record,
                    "foo_restart_settlement_original")

        def qualify():
            pair = current_verified_delivery(composition, key)
            require(pair is not None, "foo_restart_settlement_claim")
            proof, claim = pair
            require(fence.permits_restore(expected, proof), "foo_restart_settlement_seal")
            def settlement(_):
                return read_restarted_publish_settlement(
                    proof.workspace, proof.workspace_directory, native_uid)
            read = bind_restarted_publish_readback(observe_native=observe_native,
                read_settlement=settlement,
                read_current_delivery=lambda _: current_verified_delivery(composition, key),
                now=lambda: composition.remote.clock().timestamp())
            require(read(expected) == claim, "foo_restart_settlement_claim_changed")
            return replace(proof, claim=claim), decode(settlement(key), limit=65536)

        retained()
        proof, checkpoint = await asyncio.to_thread(qualify)
        retained()
        require(record == checkpoint, "foo_restart_settlement_checkpoint")
        hint = OrdinaryAdmissionCandidate("UIF", key, expected.scope_sha256)
        capture = await observe_completion(hint, proof)
        validate_publication_completion(capture, proof)
        retained()
        after, checkpoint = await asyncio.to_thread(qualify)
        retained()
        require(after == proof and record == checkpoint, "foo_restart_settlement_changed")
        # There is deliberately no pool.resume/unpause or settlement invocation.
        # A boolean paused flag and a Publish seal cannot distinguish user intent.
        disposition = ("paused-authority-unavailable" if owner.pool.is_paused("UIF")
                       else "normal-scheduler")
        return RestartSettlementAssessment(key, expected.publish_attempt_id,
                                           expected.checkpoint_sha256, disposition)

    return assess


class RestartPause:
    """One enabled-to-paused transition, owned by Native, for the exact sealed run.

    Public control commands supersede this transition, even an idempotent
    pause during restart. Startup parks all projects through the pool directly.
    The control methods and conditional clearance run on the same owner loop.
    """
    _leaf = 'publish-maintenance-pause.json'

    def __init__(self, root, assess, evidence_root):
        self.root = root
        self.assess = assess
        self.evidence_root = evidence_root
        self.pending = {}
        self.controls = None

    def install(self, manager):
        require(self.controls is None and not hasattr(manager, '_uif_pause_guard'),
                'restart_pause_already_bound')
        def wrap(method):
            @wraps(method)
            def control(instance, project_name, *args, **kwargs):
                if project_name == 'UIF':
                    self.invalidate()
                return method(instance, project_name, *args, **kwargs)
            return control
        self.controls = {name: wrap(getattr(manager, name)) for name in ('pause', 'resume', 'toggle')}
        for name in ('resume', 'toggle'):
            self.controls[name] = _guard_native_resume(self.controls[name], toggle=name == 'toggle')
        for name, method in self.controls.items():
            setattr(manager, name, method)
        manager._uif_pause_guard = self
        self.manager = manager

    def _check(self):
        require(self.controls is not None and self.manager._uif_pause_guard is self
                and all(getattr(self.manager, key) is method for key, method in self.controls.items()),
                'restart_pause_controls')

    def _raw(self, expected):
        return wire(dict(schema='uif.foo-publish-maintenance-pause/1',
            project='UIF', previously_enabled=True, previous=asdict(expected.previous),
            issue_id=expected.issue_id, run=expected.run, scope_sha256=expected.scope_sha256,
            attempt=expected.publish_attempt_id, checkpoint=expected.checkpoint_sha256,
            continuation=expected.continuation_sha256))

    def _read(self, fd):
        try:
            return _retained_handoff_bytes(fd, self._leaf, 4096)
        except FileNotFoundError:
            return None

    def _close(self, fd, raw, disposition):
        name = 'publish-' + disposition + '-' + digest(decode(raw, limit=4096)) + '.json'
        _rename_private_noreplace(fd, self._leaf, name, error='restart_pause_retire')
        os.fsync(fd)
        require(_retained_handoff_bytes(fd, name, 4096) == raw, 'restart_pause_changed')

    def invalidate(self):
        with _handoff_directory(self.root) as fd:
            raw = self._read(fd)
            if raw is not None:
                self._close(fd, raw, 'superseded')

    def remember(self, expected):
        # Called synchronously only after quiescing a previously enabled slot.
        self._check()
        with _handoff_directory(self.root) as fd:
            _publish_private_original(fd, self._leaf, self._raw(expected), prefix='.quiesce-')

    def restored(self, expected, owner, proof):
        self._check()
        with _handoff_directory(self.root) as fd:
            if self._read(fd) != self._raw(expected) or expected in self.pending:
                return
        b = proof.candidate.binding
        formation = dict(issue_id=b.issue_id, scope_sha256=b.scope_sha256,
                         repository=b.repo, run=b.run, candidate=b.candidate)
        path = self.evidence_root / ('deployment-' + digest(formation) + '.json')
        task = asyncio.create_task(self._watch(expected, owner, path))
        self.pending[expected] = task
        task.add_done_callback(lambda _: self.pending.pop(expected, None))

    async def _watch(self, expected, owner, path):
        try:
            # A file is only a wake-up hint. Avoid tracker reads during the
            # probe window. The assessment verifies the protected evidence.
            while owner.pool.is_paused('UIF'):
                with _handoff_directory(self.root) as fd:
                    if self._read(fd) != self._raw(expected):
                        return
                if path.is_file():
                    result = await self.assess(expected)
                    if result.disposition != 'paused-authority-unavailable':
                        return
                    with _native_retirement_admission() as admitted:
                        if admitted:
                            self._check()
                            with _handoff_directory(self.root) as fd:
                                raw = self._read(fd)
                                if raw != self._raw(expected) or not owner.pool.is_paused('UIF'):
                                    return
                                self._close(fd, raw, 'consumed')
                            owner.pool.resume('UIF')
                            return
                await asyncio.sleep(1)
        except (OSError, RuntimeError, ValueError):
            logging.getLogger(__name__).warning('UIF restart settlement held for original readback')
