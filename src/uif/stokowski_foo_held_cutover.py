"""Claim-preserving cutover guard for an enrolled, coupled installer.

This guard does not pause lanes, move a reservation, copy journals, start
systemd, or authorize an installer. An installed owner must supply live
authenticated readbacks and its existing exclusion lock.
"""

from dataclasses import asdict, dataclass, replace
from time import time

from .effect_authority import pinned_sha
from .handoff_store import digest, require, wire
from .quota_handoff import token


@dataclass(frozen=True)
class HeldReservation:
    fence_sha256: str
    claim_sha256: str
    journals_sha256: str
    replay_fence_sha256: str

    def __post_init__(self):
        for pin in asdict(self).values():
            pinned_sha(pin)


@dataclass(frozen=True)
class HeldReadback:
    """Returned only by the enrolled read-only owner, never by a CLI input."""

    installation_sha256: str
    release_sha256: str
    invocation: str
    observed_at: int
    paused_projects: tuple[str, ...]
    active_workers: int
    active_writes: int
    reservations: tuple[HeldReservation, ...]
    accounting_epoch: str | None = None
    accounting_baseline: str | None = None
    epoch_model_calls: int | None = None
    epoch_live_effects: int | None = None
    retained_projection_sha256: str | None = None
    settlements_sha256: str | None = None

    def __post_init__(self):
        pinned_sha(self.installation_sha256)
        pinned_sha(self.release_sha256)
        if self.settlements_sha256 is not None:
            pinned_sha(self.settlements_sha256)
        if self.retained_projection_sha256 is not None:
            pinned_sha(self.retained_projection_sha256)
        totals = (self.epoch_model_calls, self.epoch_live_effects)
        if any(value is not None for value in (self.accounting_epoch, self.accounting_baseline, *totals)):
            require(all(type(v) is int and v >= 0 for v in totals), 'foo_held_cutover_totals')
            pinned_sha(self.accounting_epoch)
            pinned_sha(self.accounting_baseline)
        token(self.invocation)
        require(type(self.observed_at) is int and self.observed_at > 0
                and type(self.paused_projects) is tuple
                and all(token(project) for project in self.paused_projects)
                and self.paused_projects == tuple(sorted(set(self.paused_projects)))
                and all(type(v) is int and v >= 0 for v in (self.active_workers, self.active_writes))
                and type(self.reservations) is tuple
                and all(type(row) is HeldReservation for row in self.reservations)
                and tuple(row.fence_sha256 for row in self.reservations) ==
                    tuple(sorted({row.fence_sha256 for row in self.reservations})),
                'foo_held_cutover_readback')


@dataclass(frozen=True)
class HeldCutoverIntent:
    installation_sha256: str
    predecessor_release_sha256: str
    successor_release_sha256: str
    predecessor_invocation: str
    operation_sha256: str
    custody_sha256: str

    def __post_init__(self):
        for pin in (self.installation_sha256, self.predecessor_release_sha256,
                    self.successor_release_sha256, self.operation_sha256, self.custody_sha256):
            pinned_sha(pin)
        token(self.predecessor_invocation)
        require(self.predecessor_release_sha256 != self.successor_release_sha256,
                'foo_held_cutover_release')

    @property
    def inverse_release(self):
        return self.predecessor_release_sha256


@dataclass(frozen=True)
class HeldOverlayIntent(HeldCutoverIntent):
    """The reviewed inverse retains the predecessor plus held-startup support.

    Keep the original intent encoding unchanged for exact-byte reversals.
    The inverse is pinned before preflight and covered by both start receipts.
    """
    inverse_release_sha256: str

    def __post_init__(self):
        super().__post_init__()
        require(pinned_sha(self.inverse_release_sha256) not in (
            self.predecessor_release_sha256, self.successor_release_sha256),
            'foo_held_cutover_inverse')

    @property
    def inverse_release(self):
        return self.inverse_release_sha256


def custody_sha256(readback):
    require(type(readback) is HeldReadback, 'foo_held_cutover_readback')
    return digest({'projects': readback.paused_projects,
                   'reservations': [asdict(row) for row in readback.reservations]})


def _fresh_readback(read, *, clock, max_age, refusal):
    """Refresh a stale owner sample once without treating it as a new state.

    A caller may only replace stale evidence with a strictly newer sample whose
    immutable projection is identical.  This is an observation reconciliation,
    not a retry of an installer action; an unchanged stale cache remains an
    explicit unresolved hold.
    """
    require(callable(read) and callable(clock) and type(max_age) is int and max_age > 0
            and type(refusal) is str, 'foo_held_cutover_refresh')
    first = read()
    now = clock()
    require(type(first) is HeldReadback and type(now) in (int, float), refusal)
    if 0 <= now - first.observed_at <= max_age:
        return first
    refreshed = read()
    refreshed_now = clock()
    require(type(refreshed) is HeldReadback and type(refreshed_now) in (int, float)
            and refreshed.observed_at > first.observed_at
            and replace(refreshed, observed_at=first.observed_at) == first
            and 0 <= refreshed_now - refreshed.observed_at <= max_age,
            refusal)
    return refreshed


def bind_foo_held_state_readback(*, read_activity, read_authority, read_journal_inventory,
                                  verify_installer_exclusion):
    """Join exact enrolled live observations; no dashboard-only fallback.

    Activity returns the selected release and owner invocation, paused lanes
    and authenticated worker/write counts. The journal observer supplies
    sorted (fence, journals, replay fence) rows for every Authority hold.
    Neither reader may declare a missing reservation an empty inventory.
    """
    ports = (read_activity, read_authority, read_journal_inventory, verify_installer_exclusion)
    require(all(callable(port) for port in ports) and len({id(port) for port in ports}) == len(ports),
            'foo_held_cutover_readers')

    def observe():
        require(verify_installer_exclusion() is True, 'foo_held_cutover_exclusion')
        first = read_activity()
        require(type(first) is HeldReadback and first.reservations == (), 'foo_held_cutover_activity')
        claims = read_authority()
        journals = read_journal_inventory()
        require(type(claims) is tuple and bool(claims) and type(journals) is tuple
                and all(type(row) is tuple and len(row) == 2 for row in claims)
                and all(type(row) is tuple and len(row) == 3 for row in journals)
                and tuple(row[0] for row in claims) == tuple(row[0] for row in journals),
                'foo_held_cutover_inventory_join')
        reservations = tuple(HeldReservation(fence, claim, journal, replay)
            for (fence, claim), (_, journal, replay) in zip(claims, journals, strict=True))
        require(read_authority() == claims and read_journal_inventory() == journals,
                'foo_held_cutover_inventory_changed')
        end = read_activity()
        require(type(end) is HeldReadback and replace(end, observed_at=first.observed_at) == first
                and verify_installer_exclusion() is True, 'foo_held_cutover_activity_changed')
        return replace(first, reservations=reservations)

    return observe


def bind_foo_held_cutover(*, expected_projects, read_enrolled_state, observe_installer_original,
                           verify_installer_exclusion, clock=time):
    """Return pre/post checks for one durable original and both release directions.

    The fixed installer invokes the checks while it owns the existing global
    exclusion, and keeps all lanes paused until verified postconditions. It
    persists the preimage pin in its original before stopping the predecessor.
    The independently enrolled reader must join the manager invocation,
    effect accounting, Authority rows, retained journals and replay fence.
    """
    require(type(expected_projects) is tuple and expected_projects
            and all(token(project) for project in expected_projects)
            and expected_projects == tuple(sorted(set(expected_projects)))
            and all(callable(port) for port in (read_enrolled_state, observe_installer_original,
                                               verify_installer_exclusion, clock)),
            'foo_held_cutover_binding')

    def checked(intent, *, release, invocation, max_age=30):
        require(type(intent) in (HeldCutoverIntent, HeldOverlayIntent) and verify_installer_exclusion() is True,
                'foo_held_cutover_exclusion')
        row = _fresh_readback(read_enrolled_state, clock=clock, max_age=max_age,
                              refusal='foo_held_cutover_stale')
        now = clock()
        require(type(row) is HeldReadback and row.installation_sha256 == intent.installation_sha256
                and row.release_sha256 == release and row.invocation == invocation
                and 0 <= now - row.observed_at <= max_age
                and row.paused_projects == expected_projects
                and row.active_workers == row.active_writes == 0
                and row.accounting_epoch is not None and row.accounting_baseline is not None
                and row.epoch_model_calls is not None and row.epoch_live_effects is not None
                and bool(row.reservations) and custody_sha256(row) == intent.custody_sha256,
                'foo_held_cutover_custody')
        require(verify_installer_exclusion() is True, 'foo_held_cutover_exclusion')
        return row

    def before_switch(intent):
        require(type(intent) in (HeldCutoverIntent, HeldOverlayIntent), 'foo_held_cutover_intent')
        return checked(intent, release=intent.predecessor_release_sha256,
                       invocation=intent.predecessor_invocation)

    def phase(intent, name):
        require(type(intent) in (HeldCutoverIntent, HeldOverlayIntent) and verify_installer_exclusion() is True,
                'foo_held_cutover_exclusion')
        original = observe_installer_original(intent.operation_sha256, name)
        require(type(original) is dict and set(original) == {'operation_sha256', 'phase', 'invocation',
                'intent_sha256'} and wire(original) == wire({'operation_sha256': intent.operation_sha256,
                    'phase': name, 'invocation': token(original['invocation']),
                    'intent_sha256': digest(asdict(intent))}), 'foo_held_cutover_original')
        require(original['invocation'] != intent.predecessor_invocation, 'foo_held_cutover_invocation')
        return original['invocation']

    def after_restart(intent):
        return checked(intent, release=intent.successor_release_sha256,
                       invocation=phase(intent, 'successor-started'))

    def before_rollback(intent):
        return after_restart(intent)

    def after_rollback(intent):
        invocation = phase(intent, 'rollback-started')
        require(invocation != phase(intent, 'successor-started'), 'foo_held_cutover_invocation')
        return checked(intent, release=intent.inverse_release, invocation=invocation)

    return before_switch, after_restart, before_rollback, after_rollback
