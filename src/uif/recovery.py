"""Ordered ordinary routes and separately enrolled recovery routes. No discovery or credentials."""

from datetime import UTC, datetime
import json
import re

from .engine import require, moment
from .worker import _unique, _approved_routes


def plan(read_current, identity, adapter, eligible):
    """An absent policy retains ordinary delivery. A present policy is restrictive."""
    try:
        original = read_current()
    except FileNotFoundError:
        return None
    policy = json.loads(original, object_pairs_hook=_unique)
    require(isinstance(policy, dict))
    recovery = policy.pop("recovery_only", {})
    require(
        set(policy)
        == {
            "identity",
            "account",
            "routes",
            "public_only",
            "defaults_verified",
            "owner_receipt",
            "review_receipt",
            "account_receipt",
            "valid_from",
            "expires",
        }
    )
    require(policy["identity"] == identity and policy["account"] == adapter.account)
    require(policy["public_only"] is True and policy["defaults_verified"] is True)
    for name in ("owner_receipt", "review_receipt", "account_receipt"):
        require(
            isinstance(policy[name], str) and re.fullmatch("[0-9a-f]{64}", policy[name])
        )
    start, end = moment(policy["valid_from"]), moment(policy["expires"])
    rows = policy["routes"]
    require(isinstance(rows, list) and 0 < len(rows) <= len(eligible))
    if recovery != {}:
        require(
            isinstance(recovery, dict)
            and set(recovery)
            == {
                "pairs",
                "enrollment_receipt",
                "disclosure_receipt",
                "zero_cost_receipt",
            }
        )
        for name in ("enrollment_receipt", "disclosure_receipt", "zero_cost_receipt"):
            require(
                isinstance(recovery[name], str)
                and re.fullmatch("[0-9a-f]{64}", recovery[name])
            )
        require(isinstance(recovery["pairs"], list) and recovery["pairs"])
    extra = recovery.get("pairs", [])
    ordered = []
    for index, row in enumerate(rows + extra):
        require(
            isinstance(row, list)
            and len(row) == 3
            and all(
                isinstance(item, str)
                and item.strip() == item
                and 0 < len(item) <= 100
                and item.isprintable()
                for item in row
            )
        )
        route = tuple(row[:2])
        require((route in eligible) == (index < len(rows)))
        require(route not in [pair for pair, _ in ordered])
        ordered.append((route, row[2]))

    def validate():
        require(start <= datetime.now(UTC) < end and read_current() == original)

    validate()
    if extra:
        _approved_routes([pair for pair, _ in ordered[len(rows) :]])
    return tuple(ordered[: len(rows)]), validate, tuple(ordered[len(rows) :])
