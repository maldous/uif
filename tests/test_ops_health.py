from datetime import UTC, datetime, timedelta
import json
import unittest
from uif.ops_health import report


class DoctorTests(unittest.TestCase):
    def test_health_is_evidence_bound_and_sanitized(self):
        now = datetime.now(UTC)
        state = dict(
            release="a" * 40,
            disk_free=2**31,
            last_sync=now.isoformat(),
            observed_at=now.isoformat(),
        )
        state["history"] = "observing"
        history = dict(state="observed", gaps=[], last_sync=now.isoformat())
        operations = dict(items=[])
        before = report(state, history, operations, now=now)
        after = report(state, history, operations, now=now + timedelta(seconds=5))
        self.assertEqual(before["state"], "unknown")
        self.assertEqual(
            [r["id"] for r in before["items"]], [r["id"] for r in after["items"]]
        )
        for health, stamp in (
            ("stalled", now.isoformat()),
            ("unavailable", now.isoformat()),
            ("observing", "bad"),
            ("observing", (now - timedelta(seconds=11)).isoformat()),
        ):
            problem = report(
                dict(state, history=health),
                dict(history, last_sync=stamp),
                operations,
                now=now,
            )
            self.assertEqual(problem["items"][2]["state"], "attention")
        late = report(state, history, operations, now=now + timedelta(seconds=61))
        self.assertNotEqual(late["items"][0]["id"], before["items"][0]["id"])
        self.assertEqual(late["state"], "attention")
        expired = dict(
            kind="provider",
            state="exhausted",
            observed_at=now.isoformat(),
            valid_until=now.isoformat(),
        )
        self.assertEqual(
            report(state, history, operations, signals=[expired], now=now)["state"],
            "unknown",
        )
        signal = dict(
            expired,
            valid_until=(now + timedelta(minutes=1)).isoformat(),
            token="PRIVATE",
        )
        result = report(state, history, operations, signals=[signal], now=now)
        self.assertEqual(result["state"], "attention")
        self.assertNotIn("PRIVATE", json.dumps(result))
        self.assertTrue(any(r["reason"] == "Exhausted" for r in result["items"]))
