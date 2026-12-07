from copy import deepcopy
from unittest import TestCase

from tools.delivery.retained_foo_protection import ProtectedRetainedInputs


class RetainedApplicationReadinessTest(TestCase):
    def setUp(self):
        self.inputs = object.__new__(ProtectedRetainedInputs)
        self.retry = {"issue_identifier": "UIF-1", "issue_id": "one", "attempt": 5, "error": "paused",
                      "session_id": None, "state_name": None, "status": None}
        self.expected = {"retrying": [self.retry], "paused_projects": ["UIF"]}
        self.snapshot = {"pool": {"projects": [{"name": "UIF", "paused": True}], "global_running": 0},
                         "counts": {"queued": 0}, "queued": [], "running": [], "retrying": []}

    def test_http_can_be_ready_before_retry_holds(self):
        self.assertFalse(self.inputs._paused_state(self.snapshot, self.expected, allow_cold=True))
        ready = deepcopy(self.snapshot)
        ready["retrying"] = [self.retry]
        self.assertTrue(self.inputs._paused_state(ready, self.expected, allow_cold=True))

    def test_does_not_wait_away_live_activity_or_wrong_retained_row(self):
        busy = deepcopy(self.snapshot)
        busy["pool"]["global_running"] = 1
        with self.assertRaisesRegex(ValueError, "activity"):
            self.inputs._paused_state(busy, self.expected, allow_cold=True)
        wrong = deepcopy(self.snapshot)
        wrong["retrying"] = [self.retry | {"attempt": 6}]
        with self.assertRaisesRegex(ValueError, "readback differs"):
            self.inputs._paused_state(wrong, self.expected, allow_cold=True)
