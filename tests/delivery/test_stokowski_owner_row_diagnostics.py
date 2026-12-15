"""Bounded per-row diagnostics for ordinary admission batches."""

import unittest
from unittest.mock import patch

from uif.handoff_store import Hold
from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from uif import stokowski_foo_normal_owner_package as package


class _Selection:
    def __init__(self, ready):
        self.ready = tuple(ready)


class OwnerRowDiagnosticsTests(unittest.TestCase):
    def hint(self, suffix):
        return OrdinaryAdmissionCandidate(
            "UIF", f"00000000-0000-4000-8000-00000000000{suffix}", suffix * 64)

    def test_hold_codes_are_redacted_and_correlated_per_row(self):
        invalid, absent, unknown = self.hint("1"), self.hint("2"), self.hint("3")
        events = []

        def action(hint):
            if hint is invalid:
                raise Hold("invalid_json")
            if hint is absent:
                return None
            raise Hold("private_callback_code")

        with patch.object(package, "record_diagnostic", side_effect=lambda *args, **kwargs: events.append((args, kwargs))):
            self.assertEqual(package._batch(lambda _hints: _Selection((invalid, absent, unknown)), action,
                                            (invalid, absent, unknown), role="control", stage="intake"),
                             (None, None, None))
        self.assertEqual([(args[:4], kwargs) for args, kwargs in events], [
            (("control", "intake", "hold", "invalid_json"), {"operation": invalid.scope_sha256}),
            (("control", "intake", "hold", "batch_action_held"), {"operation": unknown.scope_sha256}),
        ])
        self.assertNotIn("private_callback_code", repr(events))

    def test_none_result_stays_silent_and_unavailable_row_keeps_existing_reason(self):
        absent, unavailable = self.hint("4"), self.hint("5")
        events = []

        def action(hint):
            if hint is absent:
                return None
            raise OSError("private workspace error")

        with patch.object(package, "record_diagnostic", side_effect=lambda *args, **kwargs: events.append((args, kwargs))):
            self.assertEqual(package._batch(lambda _hints: _Selection((absent, unavailable)), action,
                                            (absent, unavailable), role="publisher", stage="admission"),
                             (None, None))
        self.assertEqual([(args[:4], kwargs) for args, kwargs in events], [
            (("publisher", "admission", "unavailable", "batch_action_unavailable"),
             {"operation": unavailable.scope_sha256}),
        ])
        self.assertNotIn("private workspace error", repr(events))


if __name__ == "__main__":
    unittest.main()
