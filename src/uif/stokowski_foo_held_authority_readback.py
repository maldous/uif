"""Read the enrolled Authority's held-claim inventory without altering it."""

from contextlib import closing
from pathlib import Path
import sqlite3

from .effect_authority import pinned_sha
from .handoff_store import Hold, decode, digest, require, wire
from .quota_handoff import token
from .shared_issue_coordinator import _fence
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_admission_publication_transport import ControlProcessIdentity
from .stokowski_foo_retirement_stores import _files

_SCHEMA = 'uif.foo-held-authority-readback/1'
_MAX_ROWS = 256


def _canonical(value):
    require(type(value) is str, 'foo_held_authority_wire')
    raw = value.encode()
    row = decode(raw, limit=262144)
    require(wire(row) == raw, 'foo_held_authority_wire')
    return row


def _claim_pins(db, installation, epoch):
    require(db.execute('SELECT singleton,realm FROM installation').fetchall() ==
            [(1, installation)] and db.execute('SELECT singleton,epoch,stopped FROM control').fetchall()
            == [(1, epoch, 0)], 'foo_held_authority_realm')
    require(db.execute("SELECT 1 FROM effects WHERE state IS NULL OR state NOT IN ('verified','denied') LIMIT 1")
            .fetchone() is None, 'foo_held_authority_unresolved_effect')
    claims = db.execute("SELECT issue,attempt,lease,state FROM claims WHERE state!='released' "
                        "ORDER BY issue LIMIT ?", (_MAX_ROWS + 1,)).fetchall()
    require(len(claims) <= _MAX_ROWS, 'foo_held_authority_incomplete_inventory')
    pins = {}
    for issue, attempt, raw, state in claims:
        token(attempt)
        require(state in ('active', 'revoked', 'revoked-unstarted'), 'foo_held_authority_claim_state')
        lease = _canonical(raw)
        require(set(lease) == {'fence', 'expires_at'} and type(lease['fence']) is dict
                and type(lease['expires_at']) is int and lease['expires_at'] > 0,
                'foo_held_authority_lease')
        fence = _fence(lease['fence'])
        key = fence.scope.key
        require(issue == key.workspace_id + ':' + key.issue_id and fence.coordinator_epoch <= epoch,
                'foo_held_authority_claim_scope')
        stored = db.execute('SELECT record FROM claim_generations WHERE issue=? AND generation=?',
                            (issue, fence.generation)).fetchone()
        require(stored is not None, 'foo_held_authority_generation')
        original = _canonical(stored[0])
        require(type(original.get('lease')) is dict and type(original.get('grant')) is dict
                and wire(original['lease'].get('fence')) == wire(lease['fence'])
                and isinstance(original['grant'].get('attempt_ids'), list)
                and isinstance(original['grant'].get('sessions'), list)
                and attempt in original['grant']['attempt_ids']
                and fence.owner_session in original['grant']['sessions']
                and wire(original['grant'].get('scope')) == wire(lease['fence']['scope'])
                and wire(original['grant'].get('source')) == wire(lease['fence']['source']),
                'foo_held_authority_generation')
        pinned_sha(original.get('request_id'))
        key_pin = digest(lease['fence'])
        require(key_pin not in pins, 'foo_held_authority_duplicate_fence')
        pins[key_pin] = digest(dict(issue=issue, attempt=attempt, state=state,
                                    lease=lease, generation=original))
    return tuple(sorted(pins.items()))


def bind_foo_held_authority_readback(*, enrollment_path, enrollment_sha256,
                                     observe_authority, verify_installer_exclusion,
                                     installation_sha256=None):
    """Read the full active Authority inventory under installer exclusion.

    It accepts only a protected selection and repeated live owner identity.
    This component does not prove worker or filesystem quiescence; the
    accounting and journal owners must supply those independent readbacks.
    """
    require(isinstance(enrollment_path, Path) and enrollment_path.is_absolute()
            and callable(observe_authority) and callable(verify_installer_exclusion),
            'foo_held_authority_binding')
    pin = pinned_sha(enrollment_sha256)
    def enrollment():
        row = protected_record(enrollment_path)
        require(type(row) is dict and set(row) == {'schema', 'authority_unit', 'database',
                'installation_sha256', 'epoch'} and row['schema'] == _SCHEMA and digest(row) == pin
                and type(row['authority_unit']) is str and row['authority_unit'].endswith('.service')
                and type(row['epoch']) is int and row['epoch'] > 0,
                'foo_held_authority_enrollment')
        pinned_sha(row['installation_sha256'])
        return row
    expected = enrollment()
    if installation_sha256 is not None:
        require(expected['installation_sha256'] == pinned_sha(installation_sha256),
                'foo_held_authority_installation')
    path = Path(expected['database'])
    def observe():
        require(verify_installer_exclusion() is True and wire(enrollment()) == wire(expected),
                'foo_held_authority_exclusion')
        owner = observe_authority(expected['authority_unit'])
        require(type(owner) is ControlProcessIdentity, 'foo_held_authority_owner')
        try:
            before = _files(path)   # Validate the real DB and any existing WAL pair.
            with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=.25,
                                         isolation_level=None)) as db:
                db.enable_load_extension(False)
                db.execute('PRAGMA trusted_schema=OFF')
                db.execute('PRAGMA query_only=ON')
                remaining = 10000
                def operation_budget():
                    nonlocal remaining
                    remaining -= 1
                    return remaining <= 0
                db.set_progress_handler(operation_budget, 1000)
                db.execute('BEGIN')
                result = _claim_pins(db, expected['installation_sha256'], expected['epoch'])
                require(_files(path) == before and observe_authority(expected['authority_unit']) == owner
                        and verify_installer_exclusion() is True and wire(enrollment()) == wire(expected),
                        'foo_held_authority_changed')
            return result
        except Hold:
            raise
        except (OSError, sqlite3.Error, ValueError, TypeError, KeyError) as exc:
            raise Hold('foo_held_authority_readback_unavailable') from exc
    return observe
