"""Run on the predecessor's owner loop on an authenticated installer request.

Core retains the execution slot while Publish is settling. Only the exact
finished, sealed worker can return its slot here. The issue remains claimed,
the settlement stays registered, and intake stays paused across the handoff.
Only the installer survives a successful restart.
"""
from dataclasses import asdict, dataclass

from .effect_authority import pinned_sha
from .handoff_store import digest, require
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity
from .stokowski_normal_terminal_completion import continuation_fingerprint


@dataclass(frozen=True)
class Quiesce:
    issue_id: str
    scope_sha256: str
    run: int
    selected: ControlProcessIdentity
    checkpoint_sha256: str
    continuation_sha256: str
    publish_attempt_id: str
    intent_sha256: str

    def __post_init__(self):
        require(type(self.issue_id) is str and 0 < len(self.issue_id) <= 128
                and type(self.run) is int and self.run > 0
                and type(self.selected) is ControlProcessIdentity
                and type(self.publish_attempt_id) is str and 0 < len(self.publish_attempt_id) <= 128,
                "foo_quiesce_expected")
        for value in (self.scope_sha256, self.checkpoint_sha256, self.continuation_sha256,
                      self.intent_sha256):
            pinned_sha(value)

    @property
    def previous(self):
        return self.selected

    @classmethod
    def from_intent(cls, intent, proof):
        binding = proof.candidate.binding
        require(continuation_fingerprint(proof) == intent.locator.continuation_sha256,
                "foo_quiesce_proof")
        return cls(binding.issue_id, binding.scope_sha256, binding.run,
                   intent.prepared.prior.process, intent.prepared.checkpoint_sha256,
                   intent.locator.continuation_sha256, proof.claim.attempt_id, digest(asdict(intent)))


def quiesce_verified_worker(owner, attempt, expected, proof, fence):
    """After bracketing the live lease and checkpoint, with no intervening await."""
    key = expected.issue_id
    pool = owner.pool
    task = owner._tasks.get(key)
    record = attempt.settlement_record
    require(owner.project_name == "UIF" and pool is not None
            and owner.running.get(key) is attempt and attempt.status == "settling"
            and key in owner.claimed and key not in owner._pending_gates
            and task is not None and task.done() and not task.cancelled() and task.exception() is None
            and all(t.done() for t in owner._tasks.values())
            and record.get("kind") == "worker" and record.get("event") == "complete"
            and record.get("phase") == "transition" and not record.get("attempted")
            and "native_terminal_original" not in record
            and (owner._issue_current_state.get(key), owner._issue_state_runs.get(key))
                == ("publish", expected.run)
            and fence.permits_restore(expected, proof), "foo_quiesce_custody")
    snapshot = pool.snapshot()
    projects = snapshot["projects"]
    held = key in owner._slot_held
    require(len(projects) == len({p["name"] for p in projects}) == 6
            and any(p["name"] == "UIF" for p in projects)
            and all(pool.is_paused(p["name"]) is True for p in projects if p["name"] != "UIF")
            and snapshot["global_running"] == int(held)
            and all(p["running"] == int(held and p["name"] == "UIF") for p in projects)
            and owner._slot_held <= {key}
            and (held or pool.is_paused("UIF") is True), "foo_quiesce_other_work")
    if held:
        pool.pause("UIF")
        require(pool.is_paused("UIF") is True, "foo_quiesce_pause")
        owner._release_slot(key)
    require(pool.is_paused("UIF") is True and pool.snapshot()["global_running"] == 0
            and not owner._slot_held and key in owner.claimed and owner.running[key] is attempt
            and fence.permits_restore(expected, proof), "foo_quiesce_drain")
