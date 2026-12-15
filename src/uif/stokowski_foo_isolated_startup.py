"""Cold, direction-pinned startup ports for independently reviewed isolation.

Only a replacement or reviewed inverse can answer this protocol. It cannot
capture a predecessor, authorize a stop, or mark an unknown outcome settled.
"""
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from collections.abc import Callable

from . import stokowski_foo_held_startup as startup
from .effect_authority import pinned_sha
from .handoff_store import digest, require, wire
from .stokowski_cloudflare.retained_retry_holds import _prepare_retries, _install_retries
from .stokowski_foo_held_checkpoint import _CUSTODY, _pins
from .stokowski_foo_held_cutover import HeldOverlayIntent, HeldReservation, custody_sha256
from .stokowski_foo_held_settlements import verify_settlements
from .stokowski_foo_held_transport import (
    HeldReadBinding, _capture, _failed_row, bind_installer_held_read,
)
from .stokowski_foo_isolated_hold import (
    InertUnavailableHold, _record, restore_inert_unavailable_hold,
)


def _rehydrate_settlements(owner, rows):
    """Restore exact settlement objects, but never create a continuation task."""
    from .stokowski_cloudflare.native_composition import _handoff_directory, _retained_handoff_bytes
    from stokowski.models import RunAttempt

    from .handoff_store import decode
    from .stokowski_foo_held_loop import _settlement_pins
    from .stokowski_foo_held_settlements import _row_identity, scoped_settlement_original

    require(type(rows) is list and not owner.running and not owner.claimed and not owner._tasks,
            'foo_isolated_startup_settlements_cold')
    restored = {}
    for row in rows:
        _row_identity(row)
        require(row['project'] == owner.project_name and row['issue_id'] not in restored,
                'foo_isolated_startup_settlement')
        workspace = owner.cfg.workspace.resolved_root() / row['issue_identifier']
        with _handoff_directory(workspace / '.stokowski') as directory:
            record = decode(_retained_handoff_bytes(directory, 'settlement.json', 512 * 1024),
                            limit=512 * 1024)
        if row['session_id'] is None:
            # Keep the exact null-session original as settling only.  Its
            # marker proves preserved custody, never a completed result or a
            # permission to resume before the separately admitted path.
            require(row.get('scoped_author_original') == scoped_settlement_original(record),
                    'foo_isolated_startup_settlement')
        attempt = RunAttempt(issue_id=row['issue_id'], issue_identifier=row['issue_identifier'],
            attempt=row['attempt'], state_name=row['state_name'], status='settling',
            session_id=row['session_id'], report=(None if row['session_id'] is None else record.get('report')),
            result_text=('' if row['session_id'] is None else record.get('result_text', '')),
            report_posted=(False if row['session_id'] is None else record.get('report_posted', False)),
            publication_event=(None if row['session_id'] is None else record.get('publication_event')))
        attempt.settlement_record = record
        require(_settlement_pins(owner, attempt) == {
                    'settlement_sha256': row['settlement_sha256'],
                    'workspace_sha256': row['workspace_sha256']},
                'foo_isolated_startup_settlement')
        restored[attempt.issue_id] = attempt
    owner.running.update(restored)
    owner.claimed.update(restored)
    return tuple(restored.values())


def _restore_scoped_settlement_slot(owner, rows, hold):
    """Restore already-proven scoped settlement slots without executing them."""
    from stokowski.pool import ConcurrencyPool

    scoped = tuple(row for row in rows if row['session_id'] is None)
    if not scoped:
        return ()
    require(all(row.get('slot_held') is True for row in scoped),
            'foo_isolated_startup_scoped_slot')
    pool = owner.pool
    failed = hold.reservation.issue_id
    scoped_ids = frozenset(row['issue_id'] for row in scoped)
    occupied = {failed, *scoped_ids}
    require(type(pool) is ConcurrencyPool and failed not in scoped_ids
            and len(scoped_ids) == len(scoped)
            and scoped_ids <= set(owner.running) and scoped_ids <= owner.claimed
            and all(owner.running[issue_id].status == 'settling'
                    and owner.running[issue_id].session_id is None
                    for issue_id in scoped_ids)
            and owner._slot_held == {failed} and not owner._tasks
            and not (scoped_ids & set(owner.retry_attempts)) and not owner._retry_timers
            and pool.is_paused(owner.project_name)
            and pool.project_running(owner.project_name) == pool.total_running() == 1,
            'foo_isolated_startup_scoped_slot')
    cap = pool.project_cap(owner.project_name)
    require(pool.global_cap >= len(occupied) and (cap is None or cap >= len(occupied)),
            'foo_isolated_startup_scoped_slot')
    # Project the already occupied capacity while paused.  Do not use Core's
    # claim/release APIs: this creates neither task, effect nor retry.
    pool.running_per_project[owner.project_name] = len(occupied)
    owner._slot_held.update(scoped_ids)
    require(owner._slot_held == occupied
            and pool.project_running(owner.project_name) == pool.total_running() == len(occupied)
            and not owner._tasks and not (scoped_ids & set(owner.retry_attempts))
            and not owner._retry_timers,
            'foo_isolated_startup_scoped_slot')
    return tuple(sorted(scoped_ids))


def _preserve_scoped_originals(owner, ids):
    """Keep Core's later reconciliation ticks away from preserved originals."""
    if not ids:
        return
    from time import monotonic
    from .stokowski_diagnostics import record_diagnostic
    from .stokowski_foo_isolated_hold import _install_inert_guards
    protected = frozenset(ids)
    names = frozenset(owner.running[key].issue_identifier for key in protected)
    resume = owner._resume_settlement
    pins = {key: owner.running[key].settlement_record['scoped_author_original']['attempt_id']
            for key in protected}

    async def resume_unheld(issue, attempt):
        if issue.id in protected or attempt.issue_id in protected:
            # Core can schedule this read again after an issue refresh. It
            # conveys no authorization to execute or settle the original.
            record_diagnostic('native', 'preservation', 'hold', 'scoped_slot_preserved',
                              monotonic(), operation=pins.get(issue.id) or pins.get(attempt.issue_id))
            return False
        return await resume(issue, attempt)

    _install_inert_guards(owner, protected, names)
    owner._resume_settlement = resume_unheld


def _gate_first_admitted_tick(owner):
    """Do not let Core poll until the enrolled successor is actually admitted."""
    tick = owner._tick
    admitted = False

    async def gated_tick():
        nonlocal admitted
        if not admitted:
            if owner.pool.is_paused(owner.project_name):
                return None
            from . import stokowski_foo_writer_barrier as barrier
            if barrier.successor_ready() is not True:
                return None
            admitted = True
        return await tick()

    owner._tick = gated_tick


def bind_verified_isolated_startup(path, expected_sha256, *, checkpoint_path,
                                   checkpoint_sha256, direction):
    """The reviewed launcher supplies the direction. No ordinary profile fallback."""
    record, identities = startup._binding(checkpoint_path, checkpoint_sha256)
    profile = startup.protected_record(path)
    require(direction in ('forward', 'rollback') and Path(path) != Path(checkpoint_path)
            and type(profile) is dict and digest(profile) == pinned_sha(expected_sha256)
            and set(profile) == {'schema', 'project', 'checkpoint_sha256', 'paused_projects',
                                 'retrying', 'failed', 'direction'}
            and profile['schema'] == 'uif.native-isolated-startup/1'
            and profile['direction'] == direction and profile['project'] == record['project']
            and profile['checkpoint_sha256'] == checkpoint_sha256
            and type(profile['failed']) is list and len(profile['failed']) == 1
            and digest(profile['failed']) == record['failed_sha256']
            and digest(profile['retrying']) == record['retrying_sha256'],
            'foo_isolated_startup_profile')
    projects = profile['paused_projects']
    require(type(projects) is list and 'UIF' in projects
            and all(type(item) is str and item for item in projects)
            and projects == sorted(set(projects)), 'foo_isolated_startup_roster')
    hold, retries = _capture(dict(failed=profile['failed'][0], retrying=profile['retrying']), direction)
    scoped_slot_ids = frozenset(item['issue_id'] for item in record['settlements']
                                 if item['session_id'] is None)
    require(all(item.get('slot_held') is True for item in record['settlements']
                if item['session_id'] is None), 'foo_isolated_startup_scoped_slot')
    for item in record['settlements']:
        require(all(item[k] != row[k] for k in ('issue_id', 'issue_identifier')
                    for row in [*retries, *profile['failed']]), 'foo_isolated_startup_overlap')

    def verify(row):
        require(startup.os.getuid() == startup.os.geteuid() == record['native_uid']
                and row == _record(hold) and digest(profile) == expected_sha256
                and wire(startup.protected_record(path)) == wire(profile), 'foo_isolated_startup_native')
        startup._confirm_startup(record, identities, checkpoint_sha256, path, profile)
        return True

    seen = set()
    pool = None

    def before_register(owner):
        from stokowski.models import RetryEntry
        from stokowski.pool import ConcurrencyPool

        nonlocal pool
        name = owner.project_name
        require(name in projects and name not in seen and type(owner.pool) is ConcurrencyPool
                and (pool is None or owner.pool is pool)
                and set(owner.pool.per_project_caps) <= set(projects)
                and not owner._running and not owner._tasks and not owner._slot_held
                and not owner.running and not owner.claimed and not owner._retry_timers
                and not owner.retry_attempts and callable(owner._startup_cleanup)
                and (name != "UIF" or callable(getattr(owner, "_tick", None)))
                and not getattr(owner, '_uif_isolated_unavailable_holds', None),
                'foo_isolated_startup_cold')
        count = len({hold.reservation.issue_id, *scoped_slot_ids}) if 'UIF' in seen else 0
        require(owner.pool.total_running() == owner.pool.project_running('UIF') == count,
                'foo_isolated_startup_active')
        if pool is None:
            pool = owner.pool
            for project in projects:
                pool.pause(project)
        require(all(pool.is_paused(project) for project in projects),
                'foo_isolated_startup_pauses')
        seen.add(name)
        if name != 'UIF':
            return None
        holds, entries = _prepare_retries(owner, list(retries), name, RetryEntry)
        settlements = _rehydrate_settlements(owner, record['settlements'])
        restored = restore_inert_unavailable_hold(owner, hold, project=name, verify=verify)
        occupied = _restore_scoped_settlement_slot(owner, record['settlements'], restored)
        _preserve_scoped_originals(owner, occupied)
        retained = _install_retries(owner, holds, entries)
        cleanup = owner._startup_cleanup

        async def preserve_checkpoint_on_start():
            owner._startup_cleanup = cleanup

        owner._startup_cleanup = preserve_checkpoint_on_start
        _gate_first_admitted_tick(owner)
        return settlements + retained + (restored,)

    return before_register


@dataclass(frozen=True)
class IsolatedStartupOwners:
    """Installer-local protected ports. Never accept recovery data over the socket."""
    checkpoint_path: Path
    checkpoint_sha256: str
    binding: HeldReadBinding
    read_surviving_original: Callable
    read_custody: Callable
    read_reservations: Callable
    verify_reviewed_start: Callable

    def _check(self, intent, manifest, projects, direction, pair):
        record, identities = startup._binding(self.checkpoint_path, self.checkpoint_sha256)
        b = self.binding
        require(type(intent) is HeldOverlayIntent and type(b) is HeldReadBinding
                and direction in ('forward', 'rollback') and b.row.get('isolated_direction') == direction
                and b.row['operation_sha256'] == record['operation_sha256'] == intent.operation_sha256
                and b.row['installation_sha256'] == intent.installation_sha256
                and b.row['release_sha256'] == (intent.successor_release_sha256 if direction == 'forward'
                                                else intent.inverse_release)
                and record['predecessor_invocation'] == intent.predecessor_invocation
                and (record['native_unit'], record['native_uid'], record['installer_unit'])
                == (b.units[0], b.uids[0], b.units[2])
                and type(projects) is tuple and 'UIF' in projects and tuple(sorted(set(projects))) == projects
                and self.read_surviving_original is not self.read_custody,
                'foo_isolated_startup_binding')

        def selected():
            require(b.verify() is True and identities() == pair
                    and digest(b.row) == b.pin == digest(startup.protected_record(b.path))
                    and digest(startup.protected_record(b.destination.selection_path)) == b.row['selection_sha256']
                    and b.barrier.sealed(intent, pinned_sha(manifest))
                    and not b.barrier.successor_entered()
                    and self.verify_reviewed_start(intent, manifest, direction, b.pin,
                                                   self.checkpoint_sha256, pair, projects) is True,
                    'foo_isolated_startup_selection')

        selected()
        hold = self.read_surviving_original(intent.operation_sha256, intent.predecessor_invocation, direction)
        require(type(hold) is InertUnavailableHold and hold.direction == direction
                and hold.reservation.issue_identifier.startswith('UIF-')
                and digest([_failed_row(hold)]) == record['failed_sha256'], 'foo_isolated_startup_original')
        row = hold.reservation
        pins = {key: getattr(row, key) for key in _CUSTODY}
        reservations = self.read_reservations()
        require(type(reservations) is tuple and all(type(item) is HeldReservation for item in reservations)
                and tuple(item.fence_sha256 for item in reservations)
                == tuple(sorted({item.fence_sha256 for item in reservations}))
                and digest(dict(projects=projects, reservations=[asdict(r) for r in reservations]))
                == intent.custody_sha256
                and HeldReservation(row.fence_sha256, row.claim_sha256, row.journal_sha256,
                                    row.replay_fence_sha256) in reservations
                and _pins(self.read_custody(row.issue_id)) == pins,
                'foo_isolated_startup_custody')
        verify_settlements(record['settlements'], record['settlement_originals'], reservations)
        require(all(item['issue_id'] != row.issue_id and item['fence_sha256'] != row.fence_sha256
                    for item in record['settlement_originals'])
                and self.read_surviving_original(intent.operation_sha256, intent.predecessor_invocation,
                                                 direction) == hold
                and self.read_reservations() == reservations and _pins(self.read_custody(row.issue_id)) == pins,
                'foo_isolated_startup_changed')
        selected()
        return record, hold, reservations

    def _bind(self, intent, manifest, projects, direction, verify_exclusion):
        record, identities = startup._binding(self.checkpoint_path, self.checkpoint_sha256)
        return startup._startup_server(record, identities, self.checkpoint_sha256, verify_exclusion,
            lambda pair: self._check(intent, manifest, projects, direction, pair))

    def _observe(self, intent, manifest, projects, direction, read_entries):
        """Rejoin a fresh paused Probe bracket to the exact surviving originals."""
        _, identities = startup._binding(self.checkpoint_path, self.checkpoint_sha256)
        pair = identities()
        entries = read_entries()
        prior_epochs = tuple(item['accounting_epoch'] for item in entries
                             if item['accounting_epoch'] is not None)
        before = self._check(intent, manifest, projects, direction, pair)
        observed = bind_installer_held_read(self.binding)()
        record, hold, reservations = self._check(intent, manifest, projects, direction, pair)
        activity = replace(observed.activity, reservations=reservations)
        projection = digest(dict(operation_sha256=intent.operation_sha256, invocation=pair[1].invocation,
                                 project='UIF', failed_sha256=record['failed_sha256'],
                                 retrying_sha256=record['retrying_sha256']))
        require(before == (record, hold, reservations) and observed.failed == hold
                and digest(observed.retrying) == record['retrying_sha256']
                and activity.invocation == pair[1].invocation and activity.paused_projects == projects
                and activity.retained_projection_sha256 == projection
                and activity.settlements_sha256 == record['settlements_sha256']
                and entries == read_entries()
                and len(entries) == (1 if direction == 'forward' else 2)
                and len(set(prior_epochs)) == len(prior_epochs)
                and all(pinned_sha(epoch) for epoch in prior_epochs)
                and activity.accounting_epoch not in prior_epochs
                and activity.epoch_model_calls == activity.epoch_live_effects == 0
                and custody_sha256(activity) == intent.custody_sha256,
                'foo_isolated_startup_readback')
        return activity
