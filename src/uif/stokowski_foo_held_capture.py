"""Retain the authenticated predecessor sample in its existing installer operation.

This adapter is installer-local. No CLI, supplied row, log import, control
transition or release is available here. Losing a reply permits reading the
original only. The installer must still run its complete live preflight.
"""
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
import os
from pathlib import Path

from .effect_authority import pinned_sha
from .handoff_store import decode, digest, require, wire
from .stokowski_cloudflare.native_composition import (
    _handoff_directory, _publish_private_original, _retained_handoff_bytes,
)
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_held_checkpoint import bind_foo_held_failed_verifier
from .stokowski_foo_held_cutover import HeldOverlayIntent
from .stokowski_foo_held_startup import HeldStartupOwners, _binding
from .stokowski_foo_held_transport import (
    HeldObservation, HeldReadBinding, HeldReadback, _activity, _capture, bind_installer_held_read,
)

_NAME = 'held-capture.json'
_LIMIT = 65536


@dataclass(frozen=True)
class HeldCapture:
    capture: Callable[[], None]
    owners: HeldStartupOwners
    reconcile: Callable[[], HeldObservation]
    operation_directory: Path


def bind_foo_held_capture(*, predecessor, intent, operation_directory, manifest_sha256,
                          checkpoint_path, checkpoint_sha256, expected_projects, read_custody):
    """Bind capture and readback for one independently pinned operation."""
    require(type(predecessor) is HeldReadBinding and 'isolated_direction' not in predecessor.row
            and type(intent) is HeldOverlayIntent
            and isinstance(operation_directory, Path) and operation_directory.is_absolute()
            and sha256(operation_directory.name.encode()).hexdigest() == intent.operation_sha256
            and type(expected_projects) is tuple and 'UIF' in expected_projects
            and expected_projects == tuple(sorted(set(expected_projects)))
            and callable(read_custody), 'foo_held_capture_binding')
    check = predecessor.verify
    checkpoint, _ = _binding(checkpoint_path, checkpoint_sha256)
    require(checkpoint['operation_sha256'] == intent.operation_sha256 == predecessor.row['operation_sha256']
            and intent.installation_sha256 == predecessor.row['installation_sha256']
            and intent.predecessor_release_sha256 == predecessor.row['release_sha256']
            and checkpoint['predecessor_invocation'] == intent.predecessor_invocation
            and checkpoint['native_unit'] == predecessor.units[0]
            and checkpoint['native_uid'] == predecessor.uids[0]
            and checkpoint['installer_unit'] == predecessor.units[2],
            'foo_held_capture_operation')
    path = operation_directory / 'intent.json'
    original = protected_record(path)
    require(original.get('manifest') == pinned_sha(manifest_sha256)
            and original.get('operation') == operation_directory.name
            and original.get('held_intent_sha256') == digest(asdict(intent)),
            'foo_held_capture_intent')
    directory = operation_directory.lstat()
    header = dict(schema='uif.foo-held-capture/1', original_sha256=digest(original),
                  checkpoint_sha256=checkpoint_sha256, binding_sha256=predecessor.pin,
                  predecessor_invocation=intent.predecessor_invocation)
    observe = bind_installer_held_read(predecessor)

    def excluded(fd):
        info = os.fstat(fd)
        require(check() is True and (info.st_dev, info.st_ino) == (directory.st_dev, directory.st_ino)
                and digest(protected_record(predecessor.path)) == header['binding_sha256']
                and digest(protected_record(path)) == header['original_sha256']
                and digest(_binding(checkpoint_path, checkpoint_sha256)[0]) == checkpoint_sha256
                and check() is True, 'foo_held_capture_exclusion')

    def validate(raw):
        doc = decode(raw, limit=_LIMIT)
        require(set(doc) == set(header) | {'failed', 'retrying', 'activity'} and wire(doc) == raw
                and all(doc[k] == v for k, v in header.items()), 'foo_held_capture_original')
        failed, retries = _capture(doc)
        require(digest([failed.row]) == checkpoint['failed_sha256']
                and digest(retries) == checkpoint['retrying_sha256'], 'foo_held_capture_changed')
        row = _activity(doc['activity'], HeldReadback)
        require(row.invocation == intent.predecessor_invocation
                and row.release_sha256 == intent.predecessor_release_sha256
                and row.installation_sha256 == intent.installation_sha256
                and row.paused_projects == expected_projects and row.active_workers == row.active_writes == 0
                and row.accounting_epoch is not None
                and row.settlements_sha256 == checkpoint['settlements_sha256'],
                'foo_held_capture_activity')
        return HeldObservation(row, failed, retries)

    def reconcile():
        with _handoff_directory(operation_directory) as fd:
            excluded(fd)
            receipt = validate(_retained_handoff_bytes(fd, _NAME, _LIMIT))
            excluded(fd)
            return receipt

    def read_captures(invocation):
        require(invocation == intent.predecessor_invocation, 'foo_held_capture_invocation')
        return (reconcile().failed,)

    def capture():
        with _handoff_directory(operation_directory) as fd:
            def ready():
                excluded(fd)
                require({_NAME, 'held-apply.json', 'held-rollback.json'}.isdisjoint(os.listdir(fd)),
                        'foo_held_capture_replay')
                cohort = predecessor.current(2)
                require(cohort[0].invocation == intent.predecessor_invocation
                        and digest(protected_record(predecessor.destination.selection_path))
                        == predecessor.row['selection_sha256'], 'foo_held_capture_selection')
                return cohort

            peers = ready()

            def sample():
                measured = observe()
                row = measured.activity
                raw = wire(dict(header, failed=measured.failed.row, retrying=measured.retrying,
                                activity=asdict(row)))
                failed = validate(raw).failed
                verify = bind_foo_held_failed_verifier(failed, verify_exclusion=check,
                    read_custody=lambda: read_custody(failed.row['issue_id']))
                verify(failed.row)
                require(ready() == peers, 'foo_held_capture_changed')
                return raw, row, measured

            data, first, prior = sample()

            def final_check():
                _, last, current = sample()
                # Both samples are authenticated while the same installer
                # exclusion, binding, intent and selected cohort remain in
                # force.  ``observed_at`` is diagnostic metadata, not an
                # authority or freshness lease: elapsed wall time cannot turn
                # otherwise identical event-driven evidence into a verdict.
                require(last.observed_at >= first.observed_at
                        and replace(last, observed_at=first.observed_at) == first
                        and replace(current, activity=first) == prior,
                        'foo_held_capture_changed')

            _publish_private_original(fd, _NAME, data, prefix='.held-capture-', before_publish=final_check)
            require(_retained_handoff_bytes(fd, _NAME, _LIMIT) == data, 'foo_held_capture_changed')
            excluded(fd)

    owners = HeldStartupOwners(checkpoint_path, checkpoint_sha256, read_captures, read_custody)
    return HeldCapture(capture, owners, reconcile, operation_directory)
