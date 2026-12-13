import unittest
import json
from dataclasses import replace
from uuid import UUID

from tools.delivery.foo_isolation_inventory import (
    FailedHold, HistoricalEvidence, Inventory, PausedRetry, Reservation,
    SettlementLink, UNAVAILABLE, inventory_bytes, validate_inventory,
)


def make_inventory():
    def pin(number):
        return f"{number:064x}"
    def issue(number):
        return str(UUID(int=number))
    groups = (["settling"] * 7 + ["author-admission"] * 2 + ["ordinary-start"] * 5
              + ["receiving", "canceled-missing-workspace", "opaque"])
    roles = ("authority", "native", "control", "workspace", "provider", "review")
    reservations = tuple(Reservation(number, issue(number) if number < 17 else UNAVAILABLE,
        pin(number), pin(number + 20), pin(number + 40), pin(number + 60), pin(number + 80),
        pin(number + 100), pin(number + 120), pin(number + 140),
        roles if number < 17 else ("authority",), "UIF" if number < 17 else "opaque",
        groups[number - 1], pin(number + 300)) for number in range(1, 18))
    settlements = tuple(SettlementLink(row.issue_id, row.fence_sha256, row.claim_sha256,
        row.journal_sha256, row.replay_sha256, pin(row.ordinal + 160), pin(row.ordinal + 180),
        pin(row.ordinal + 200), row.authority_attempt_sha256)
        for row in reservations[:7])
    retries = (PausedRetry(issue(201), "CASE-201", 1, "paused", None, None, None, False),
               PausedRetry(issue(202), "CASE-202", 2, "paused", None, None, None, False))
    return Inventory(reservations, settlements, retries,
        FailedHold(reservations[7].issue_id, reservations[7].claim_sha256, pin(220), pin(221),
                   UNAVAILABLE, UNAVAILABLE, None, "failed", True, UNAVAILABLE, "investigate", False, False),
        HistoricalEvidence("offline-history/reference", pin(240)))


class IsolationInventoryTests(unittest.TestCase):
    def test_complete_synthetic_inventory_is_accepted(self):
        self.assertIsNone(validate_inventory(make_inventory()))

    def test_tagged_unknown_round_trip_keeps_observed_null_distinct(self):
        raw = inventory_bytes(make_inventory())
        decoded = json.loads(raw)
        failed = decoded["failed_hold"]
        for key in ("attempt", "error", "unresolved_outcome"):
            self.assertEqual(failed[key], {"evidence": "unavailable"})
        self.assertIsNone(failed["session_id"])
        self.assertEqual(raw, json.dumps(decoded, sort_keys=True, separators=(",", ":")).encode())

    def test_hidden_fields_cannot_be_guessed_or_mapped_to_null(self):
        inventory = make_inventory()
        for change in (dict(attempt=None), dict(attempt=1), dict(error=None),
                       dict(error="historical failure"), dict(occupied=False),
                       dict(unresolved_outcome="no-start"), dict(active_task=True),
                       dict(timer_present=True), dict(state_name="review"), dict(status="settling")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_inventory(replace(inventory, failed_hold=replace(inventory.failed_hold, **change)))

    def test_failed_slot_cannot_take_a_settling_original(self):
        inventory = make_inventory()
        first = inventory.reservations[0]
        bad = replace(inventory.failed_hold, issue_id=first.issue_id, claim_sha256=first.claim_sha256)
        with self.assertRaises(ValueError):
            validate_inventory(replace(inventory, failed_hold=bad))

    def test_class_scope_and_authority_coverage_are_mandatory(self):
        inventory = make_inventory()
        first, *others = inventory.reservations
        for change in (dict(kind="ordinary-start"), dict(project="unrelated"),
                       dict(boundaries=("destination",)), dict(scope_sha256=None),
                       dict(boundaries=first.boundaries[1:])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_inventory(replace(inventory, reservations=(replace(first, **change), *others)))

    def test_opaque_claim_kept_and_retries_disjoint(self):
        inventory = make_inventory()
        first, *others = inventory.reservations
        with self.assertRaises(ValueError):
            validate_inventory(replace(inventory, reservations=(replace(first, issue_id=UNAVAILABLE), *others)))
        a, b = inventory.paused_retries
        with self.assertRaises(ValueError):
            validate_inventory(replace(inventory, paused_retries=(replace(a, issue_id=first.issue_id), b)))

    def test_missing_changed_or_inferred_custody_is_refused(self):
        inventory = make_inventory()
        with self.assertRaises(ValueError):
            validate_inventory(Inventory(inventory.reservations[:-1], inventory.settlements,
                inventory.paused_retries, inventory.failed_hold, inventory.historical_evidence))
        changed = list(inventory.settlements)
        changed[0] = SettlementLink(**{**changed[0].__dict__, "claim_sha256": "f" * 64})
        with self.assertRaises(ValueError):
            validate_inventory(Inventory(inventory.reservations, tuple(changed), inventory.paused_retries,
                inventory.failed_hold, inventory.historical_evidence))
        retry = PausedRetry(str(UUID(int=201)), "CASE-201", 1, "paused", None, None, None, True)
        with self.assertRaises(ValueError):
            validate_inventory(Inventory(inventory.reservations, inventory.settlements,
                (retry, inventory.paused_retries[1]), inventory.failed_hold, inventory.historical_evidence))
