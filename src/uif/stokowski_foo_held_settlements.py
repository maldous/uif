"""Cross-check durable settlement originals against a Native held inventory.

The enrolled owners authenticate the links. This comparison joins each
measured Core row to its protected link and the current reservation.
"""

import re
from uuid import UUID

from .effect_authority import pinned_sha
from .handoff_store import Hold, require
from .quota_handoff import token
from .stokowski_foo_held_cutover import HeldReservation


_ROW_KEYS = frozenset(("project", "issue_id", "issue_identifier", "state_name",
                       "attempt", "session_id", "status", "settlement_sha256", "workspace_sha256"))
_ORIGINAL_KEYS = frozenset(("issue_id", "attempt_id", "fence_sha256", "claim_sha256",
                            "journals_sha256", "replay_fence_sha256"))
_IDENTIFIER = re.compile(r"[A-Z][A-Z0-9]+-[1-9][0-9]*")


def _uuid(value, reason):
    try:
        require(type(value) is str and str(UUID(value)) == value, reason)
    except (ValueError, AttributeError):
        raise Hold(reason) from None


def _row_identity(row):
    require(type(row) is dict and set(row) == _ROW_KEYS
            and type(row["project"]) is str
            and type(row["issue_identifier"]) is str
            and _IDENTIFIER.fullmatch(row["issue_identifier"])
            and (row["state_name"] is None or type(row["state_name"]) is str)
            and (row["attempt"] is None or type(row["attempt"]) is int and row["attempt"] > 0)
            and type(row["session_id"]) is str and row["session_id"]
            and row["status"] == "settling",
            "foo_held_settlements_row")
    _uuid(row["issue_id"], "foo_held_settlements_row")
    pinned_sha(row["settlement_sha256"])
    pinned_sha(row["workspace_sha256"])
    token(row["project"])
    token(row["session_id"])
    return row["project"], row["issue_id"], row["issue_identifier"], row["session_id"]


def _original(row):
    require(type(row) is dict and set(row) == _ORIGINAL_KEYS
            and type(row["attempt_id"]) is str and row["attempt_id"],
            "foo_held_settlements_original")
    _uuid(row["issue_id"], "foo_held_settlements_original")
    token(row["attempt_id"])
    for key in _ORIGINAL_KEYS - {"issue_id", "attempt_id"}:
        pinned_sha(row[key])
    return row


def verify_settlements(rows, originals, reservations):
    """Require a unique durable original for every Core settlement."""
    require(type(rows) in (list, tuple) and type(originals) is list
            and type(reservations) in (list, tuple)
            and all(type(row) is HeldReservation for row in reservations),
            "foo_held_settlements_inventory")
    identities = [_row_identity(row) for row in rows]
    require(identities == sorted(identities)
            and len({identity[1] for identity in identities}) == len(identities)
            and len({identity[3] for identity in identities}) == len(identities)
            and len({identity[2] for identity in identities}) == len(identities),
            "foo_held_settlements_rows")
    protected = [_original(row) for row in originals]
    require(len(protected) == len(rows)
            and len({row["issue_id"] for row in protected}) == len(protected)
            and len({row["attempt_id"] for row in protected}) == len(protected)
            and len({row["fence_sha256"] for row in protected}) == len(protected)
            and [row["issue_id"] for row in protected] == [row["issue_id"] for row in rows]
            and [row["attempt_id"] for row in protected] == [row["session_id"] for row in rows],
            "foo_held_settlements_originals")
    by_fence = {reservation.fence_sha256: reservation for reservation in reservations}
    require(len(by_fence) == len(reservations), "foo_held_settlements_reservations")
    for original in protected:
        reservation = by_fence.get(original["fence_sha256"])
        require(reservation is not None
                and reservation.claim_sha256 == original["claim_sha256"]
                and reservation.journals_sha256 == original["journals_sha256"]
                and reservation.replay_fence_sha256 == original["replay_fence_sha256"],
                "foo_held_settlements_reservation")
