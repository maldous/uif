import json
import sqlite3
import unittest

from uif.delivery_metrics import summary


class MetricsTests(unittest.TestCase):
    def test_aggregate_original_recovery_and_build_counts_without_payload(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("create table operations(state,body)")
        db.execute("create table events(seq integer primary key,at,op,data)")
        db.execute("insert into operations values('done',?)", (json.dumps({"attempt": 3}),))
        for second, event in enumerate([dict(action="recheck_original"), dict(outcome="inference_uncertain"),
                                        dict(outcome="usage_verified"), dict(outcome="confirmed")]):
            db.execute("insert into events(at,op,data) values(?,?,?)",
                       (f"2027-01-02T00:00:0{second}+00:00", "hidden",
                        json.dumps(dict(event, request_id="hidden", stage="build"))))
        result = summary(db)
        self.assertEqual(result["delivered"], 1)
        self.assertEqual(result["additional_builds"], 2)
        self.assertEqual(result["retried_operations"], 1)
        self.assertEqual(result["retained_events"]["longest_recovery_seconds"], 3)
        self.assertEqual(result["retained_events"]["uncertain_requests"], 1)
        self.assertEqual(result["retained_events"]["reconciled_requests"], 1)
        self.assertNotIn("hidden", str(result))

    def test_uncertain_requests_deduplicate_and_track_latest_marker(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("create table operations(state,body)")
        db.execute("create table events(seq integer primary key,at,op,data)")
        events = [
            ("alpha", {"outcome": "inference_uncertain", "request_id": "repeated"}),
            ("alpha", {"outcome": "inference_uncertain", "request_id": "repeated"}),
            ("alpha", {"outcome": "usage_verified", "request_id": "repeated"}),
            ("beta", {"outcome": "inference_uncertain", "request_id": "renewed"}),
            ("beta", {"outcome": "inference_denied", "request_id": "renewed"}),
            ("beta", {"outcome": "inference_uncertain", "request_id": "renewed"}),
            ("alpha", {"outcome": "inference_uncertain", "request_id": "shared"}),
            ("beta", {"outcome": "inference_uncertain", "request_id": "shared"}),
            ("beta", {"outcome": "tool_response", "request_id": "shared"}),
        ]
        for second, (op, event) in enumerate(events):
            db.execute("insert into events(at,op,data) values(?,?,?)",
                       (f"2027-01-02T00:00:0{second}+00:00", op, json.dumps(event)))
        result = summary(db)
        self.assertEqual(result["retained_events"]["uncertain_requests"], 4)
        self.assertEqual(result["retained_events"]["reconciled_requests"], 2)
