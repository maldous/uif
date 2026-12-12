"""Native-side replay seam. Not selected without enrolled owner bindings."""
import asyncio
from uif.handoff_store import Hold
from uif.stokowski_foo_plan_ready_outbox import PlanReadyReplay

class EnrolledReplayBridge:
    """Bound to one trusted ReadOnly plan/release observer pair and outbox.

    Native owner resolution comes from ordinary_native_broker()._owner;
    do not pass a locator-controlled resolver, storage path or identity.
    The bridge is not installed when the protected owner binding is absent.
    """
    def __init__(self, composition, project: str, replay: PlanReadyReplay | None) -> None:
        self.composition=composition
        self.project=project
        self.replay=replay

    def _owner(self):
        try:
            owner, loop = self.composition.ordinary_native_broker()._owner(self.project)
            if (owner.project_name == self.project and asyncio.get_running_loop() is loop
                    and owner.pool is not None and not owner.pool.is_paused(self.project)
                    and callable(getattr(owner, "_uif_request_refill", None))):
                return owner
        except (Hold, KeyError, AttributeError, OSError, RuntimeError, ValueError):
            pass
        return None

    def can_wake(self) -> bool:
        return self._owner() is not None

    def request_wake(self, project: str) -> bool:
        owner=self._owner() if project==self.project else None
        if owner is None:
            return False
        # The existing scheduler closure knows about stopping_owners; it is
        # the only authority for whether a request actually queued/coalesced.
        try:
            return owner._uif_request_refill() is True
        except (Hold, OSError, RuntimeError, ValueError):
            return False

    async def reconcile(self, opaque_owner: object) -> int:
        # To be called as an optional sibling of release-event reconciliation.
        # Its failure can only defer a plan-ready notice. Neither the existing
        # release handler's return values nor claim finalization is touched.
        registered = self._owner()
        if registered is None or opaque_owner is not registered or self.replay is None:
            return 0
        try:
            return await self.replay.reconcile()
        except (Hold, OSError, RuntimeError, ValueError):
            return 0
