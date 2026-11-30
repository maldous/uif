from datetime import datetime, timezone
import unittest

from uif.stokowski_cloudflare.operating_status import (
    DistinctPickup, PendingOriginal, PollObservation, PollResult,
    ProjectObservation, ProjectState, summarize_projects,
)


NOW = datetime(2026, 11, 30, 8, tzinfo=timezone.utc)


class OperatingStatusTest(unittest.TestCase):
    def test_disabled_unobserved_empty_failing_and_held_are_distinct(self):
        observations = (
            ProjectObservation("future-project", False, PollObservation(NOW, PollResult.EMPTY)),
            ProjectObservation("unobserved", True),
            ProjectObservation("empty", True, PollObservation(NOW, PollResult.EMPTY), ()),
            ProjectObservation("failed", True, PollObservation(NOW, PollResult.FAILING, "timeout")),
            ProjectObservation("held", True, project_hold="explicit pause"),
            ProjectObservation("poll-held", True, PollObservation(NOW, PollResult.HELD, "route hold")),
        )
        disabled, unknown, empty, failed, held, poll_held = summarize_projects(observations)
        self.assertEqual(
            [x.state for x in (disabled, unknown, empty, failed, held, poll_held)],
            [ProjectState.DISABLED, ProjectState.UNOBSERVED, ProjectState.EMPTY,
             ProjectState.FAILING, ProjectState.HELD, ProjectState.HELD],
        )
        self.assertIsNone(unknown.last_poll)
        self.assertFalse(unknown.pending_observed)
        self.assertTrue(empty.pending_observed)
        self.assertIsNone(empty.oldest_pending_original)
        self.assertEqual(failed.last_poll.detail, "timeout")
        self.assertEqual(held.project_hold, "explicit pause")
        self.assertEqual(poll_held.last_poll.detail, "route hold")

    def test_oldest_held_original_does_not_override_distinct_pickup(self):
        first = PendingOriginal("original-a", NOW, "read original receipt", "reply uncertain")
        second = PendingOriginal("original-b", NOW, "read terminal receipt")
        later = PendingOriginal("original-later", NOW.replace(minute=5), "read settlement")
        pickup = DistinctPickup("issue-new", "original-new", NOW.replace(minute=6))
        (status,) = summarize_projects((ProjectObservation(
            "example", True, PollObservation(NOW.replace(minute=7), PollResult.WORK_SEEN),
            (later, second, first), pickup,
        ),))
        self.assertEqual(status.state, ProjectState.WORK_SEEN)
        self.assertIs(status.oldest_pending_original, first)
        self.assertEqual(status.oldest_pending_original.next_readback, "read original receipt")
        self.assertEqual(status.oldest_pending_original.hold_reason, "reply uncertain")
        self.assertIs(status.last_distinct_pickup, pickup)

    def test_duplicate_projects_and_naive_observation_fail_locally(self):
        project = ProjectObservation("example", True)
        with self.assertRaisesRegex(ValueError, "duplicate configured project"):
            summarize_projects((project, project))
        with self.assertRaisesRegex(ValueError, "timezone-aware"):
            PollObservation(NOW.replace(tzinfo=None), PollResult.EMPTY)

    def test_latest_failure_or_hold_retains_last_successful_poll(self):
        success = PollObservation(NOW, PollResult.EMPTY)
        failure = PollObservation(NOW.replace(minute=4), PollResult.FAILING, "timeout")
        hold = PollObservation(NOW.replace(minute=5), PollResult.HELD, "route hold")
        work = PollObservation(NOW.replace(minute=6), PollResult.WORK_SEEN)
        failed, held, working, unknown = summarize_projects((
            ProjectObservation("failing", True, failure, last_successful_poll=success),
            ProjectObservation("held", True, hold, last_successful_poll=success),
            ProjectObservation("working", True, work, last_successful_poll=success),
            ProjectObservation("unknown-success", True, failure),
        ))
        self.assertIs(failed.last_poll, failure)
        self.assertIs(failed.last_successful_poll, success)
        self.assertIs(held.last_successful_poll, success)
        self.assertIs(working.last_successful_poll, work)
        self.assertIsNone(unknown.last_successful_poll)

    def test_invalid_success_evidence_cannot_replace_latest_poll(self):
        latest = PollObservation(NOW, PollResult.FAILING)
        with self.assertRaisesRegex(ValueError, "must be a successful observation"):
            ProjectObservation("bad-result", True, latest, last_successful_poll=latest)
        for at in (NOW, NOW.replace(minute=1)):
            with self.subTest(at=at):
                with self.assertRaisesRegex(ValueError, "contradicts latest"):
                    ProjectObservation(
                        "bad-time", True, latest,
                        last_successful_poll=PollObservation(at, PollResult.EMPTY),
                    )
