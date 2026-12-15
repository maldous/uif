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
_SCOPED_ROW_KEYS = _ROW_KEYS | frozenset(("scoped_author_original", "slot_held"))
_ORIGINAL_KEYS = frozenset(("issue_id", "attempt_id", "fence_sha256", "claim_sha256",
                            "journals_sha256", "replay_fence_sha256"))
_SCOPED_AUTHOR_ORIGINAL_KEYS = frozenset(("attempt_id", "scope_sha256", "workspace_sha256"))
_IDENTIFIER = re.compile(r"[A-Z][A-Z0-9]+-[1-9][0-9]*")
_OPAQUE_FIELDS = frozenset((
    "issue_id", "identifier", "state", "kind", "attempt", "run", "session_id",
    "phase", "original_status", "scoped_author_delivery", "scoped_author_original",
    "scope_sha256", "report_posted", "report", "result_text", "assessed_input",
    "publication_event", "event", "target", "metrics",
))


def _uuid(value, reason):
    try:
        require(type(value) is str and str(UUID(value)) == value, reason)
    except (ValueError, AttributeError):
        raise Hold(reason) from None


def _scoped_author_original(marker):
    require(type(marker) is dict and set(marker) == _SCOPED_AUTHOR_ORIGINAL_KEYS,
            "foo_held_settlements_scoped_original")
    for value in marker.values():
        pinned_sha(value)
    return dict(marker)


def scoped_settlement_original(record):
    """Return only the durable marker for an opaque, pre-session Author hold.

    This validates a retained Core record; it does not make a failed attempt a
    settlement, infer a provider outcome, or authorize a continuation.
    """
    require(type(record) is dict
            and record.get("kind") == "worker"
            and record.get("state") == "investigate"
            and record.get("phase") == "report-unknown"
            and record.get("original_status") == "failed"
            and "session_id" in record and record["session_id"] is None
            and record.get("scoped_author_delivery") is True
            and record.get("report_posted") is False
            and record.get("report") is None
            and record.get("result_text") in (None, "")
            and record.get("assessed_input") is None
            and record.get("publication_event") is None
            and record.get("event") is None
            and record.get("target") is None
            and set(record) <= _OPAQUE_FIELDS,
            "foo_held_settlements_scoped_record")
    metrics = record.get("metrics")
    require(metrics is None or (type(metrics) is dict and all(
                type(value) in (int, float) and value == 0 for value in metrics.values())),
            "foo_held_settlements_scoped_record")
    marker = _scoped_author_original(record.get("scoped_author_original"))
    require(record.get("scope_sha256") == marker["scope_sha256"],
            "foo_held_settlements_scoped_scope")
    return marker


def _row_identity(row):
    require(type(row) is dict and set(row) in (_ROW_KEYS, _SCOPED_ROW_KEYS)
            and type(row["project"]) is str
            and type(row["issue_identifier"]) is str
            and _IDENTIFIER.fullmatch(row["issue_identifier"])
            and (row["state_name"] is None or type(row["state_name"]) is str)
            and (row["attempt"] is None or type(row["attempt"]) is int and row["attempt"] > 0)
            and row["status"] == "settling",
            "foo_held_settlements_row")
    if row.get("session_id") is None:
        require(set(row) == _SCOPED_ROW_KEYS and row["state_name"] == "investigate"
                and row["slot_held"] is True,
                "foo_held_settlements_row")
        attempt_id = _scoped_author_original(row["scoped_author_original"])["attempt_id"]
    else:
        require(set(row) == _ROW_KEYS and type(row["session_id"]) is str and row["session_id"],
                "foo_held_settlements_row")
        attempt_id = row["session_id"]
    _uuid(row["issue_id"], "foo_held_settlements_row")
    pinned_sha(row["settlement_sha256"])
    pinned_sha(row["workspace_sha256"])
    token(row["project"])
    token(attempt_id)
    return row["project"], row["issue_id"], row["issue_identifier"], attempt_id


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
            and [row["attempt_id"] for row in protected] == [identity[3] for identity in identities],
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
