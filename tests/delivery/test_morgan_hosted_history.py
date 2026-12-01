from dataclasses import replace
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from uif.handoff_store import Hold
from uif.morgan_hosted_history import (
    control_hosted_start_ports, hosted_start_input, observe_hosted_start,
)
from uif.morgan_owner_start import MorganStartOriginal, reconcile_hosted_start


class MorganHostedHistoryTests(unittest.TestCase):
    def setUp(self):
        self.original = MorganStartOriginal("a" * 64, "b" * 64, "fixture-grant",
                                            "c" * 64, "fixture-morgan", "fixture-target")
        self.source = "fixture-control-thread"
        self.expected = hosted_start_input(self.original)

    def page(self, *turns, cursor=None):
        return {
            "schemaVersion": 1,
            "thread": {"kind": "codex", "id": self.original.target_task_id},
            "page": {"order": "newest_first", "hasMore": cursor is not None, "nextCursor": cursor},
            "turns": list(turns),
        }

    def turn(self, *, turn_id="fixture-platform-turn", status="completed", source=None, prompt=None):
        return {
            "id": turn_id, "status": status, "items": [{
                "type": "userMessage", "id": "fixture-platform-message",
                "content": [{
                    "type": "text", "text": "platform presentation text",
                    "codexDelegation": {"sourceThreadId": source or self.source,
                                        "input": prompt or self.expected},
                }],
            }],
        }

    def observe(self, pages):
        def read(target, cursor):
            self.assertEqual(target, self.original.target_task_id)
            return pages[cursor]

        return observe_hosted_start(self.original, source_thread_id=self.source, read_thread=read)

    def test_exact_positive_receipt_can_be_on_older_page(self):
        self.assertIn(self.original.start_id, self.expected)
        self.assertIn(self.original.dispatch_id, self.expected)
        pages = {
            None: self.page(self.turn(source="unrelated-thread"), cursor="opaque-next"),
            "opaque-next": self.page(self.turn()),
        }
        observed = self.observe(pages)
        self.assertEqual(observed.original, self.original)
        self.assertEqual(observed.start_id, self.original.start_id)
        self.assertEqual(observed.platform_run_id, "fixture-platform-turn")
        self.assertEqual(observed.state, "completed")

    def test_hosted_state_is_preserved_and_inconclusive_states_stay_unknown(self):
        for status, expected in (("queued", "queued"), ("inProgress", "accepted"),
                                 ("completed", "completed"), ("failed", None)):
            with self.subTest(status=status):
                result = self.observe({None: self.page(self.turn(status=status))})
                self.assertEqual(result.state if result else None, expected)

    def test_echo_wrong_sender_wrong_target_and_wrong_original_do_not_match(self):
        echo = {"id": "fixture-echo", "status": "completed",
                "items": [{"type": "agentMessage", "text": self.expected}]}
        plain = self.turn()
        plain["items"][0]["content"] = [{"type": "text", "text": self.expected}]
        wrong_target = self.page(self.turn())
        wrong_target["thread"]["id"] = "other-task"
        other_original = replace(self.original, grant_request_id="another-grant")
        for result in (self.page(echo, plain), self.page(self.turn(source="another-owner")),
                       wrong_target, self.page(self.turn(prompt=hosted_start_input(other_original)))):
            self.assertIsNone(self.observe({None: result}))

    def test_duplicate_conflicting_truncated_or_incomplete_history_is_unknown(self):
        first = self.page(self.turn(), cursor="next")
        clipped = self.turn(turn_id="other-run")
        clipped["items"][0]["content"][0]["codexDelegation"]["truncated"] = True
        for later in (
            self.page(self.turn(turn_id="duplicate-run")),
            self.page(self.turn(prompt=self.expected + " changed")),
            self.page(clipped),
            self.page(cursor="next"),
            None,
        ):
            self.assertIsNone(self.observe({None: first, "next": later}))
        self.assertIsNone(self.observe({None: self.page(self.turn(turn_id=""))}))

    def test_owner_recovery_pins_turn_and_never_reopens_original_submit(self):
        with TemporaryDirectory() as directory:
            journal = Path(directory)
            starts = []
            pages = {None: self.page()}

            def submit(original):
                starts.append(original.start_id)
                raise TimeoutError()

            def read(target, cursor):
                return pages[cursor]

            observe = partial(observe_hosted_start, source_thread_id=self.source, read_thread=read)
            with self.assertRaisesRegex(Hold, "morgan_hosted_start_unknown"):
                reconcile_hosted_start(self.original.dispatch_id, original_directory=journal,
                                       admitted_original=self.original, submit_original=submit,
                                       observe_original=observe)
            pages[None] = self.page(self.turn())
            receipt = reconcile_hosted_start(self.original.dispatch_id, original_directory=journal,
                                              observe_original=observe)
            self.assertEqual(receipt.platform_run_id, "fixture-platform-turn")
            pages[None] = self.page(self.turn(turn_id="other-completed-turn"))
            with self.assertRaisesRegex(Hold, "morgan_hosted_receipt_unverified"):
                reconcile_hosted_start(self.original.dispatch_id, original_directory=journal,
                                       admitted_original=self.original, submit_original=submit,
                                       observe_original=observe)
            self.assertEqual(starts, [self.original.start_id])

    def test_control_port_submits_exact_delegation_then_reads_platform_run(self):
        pages = {None: self.page()}
        submissions = []

        def submit(target, prompt):
            submissions.append((target, prompt))
            # This is deliberately not a receipt.  The independently supplied
            # history reader remains the only source of a platform run ID.
            pages[None] = self.page(self.turn(turn_id="issued-platform-turn", status="queued"))
            return {"accepted": True, "turn_id": "untrusted-submit-reply"}

        def read(target, cursor):
            self.assertIsNone(cursor)
            self.assertEqual(target, self.original.target_task_id)
            return pages[cursor]

        ports = control_hosted_start_ports(source_thread_id=self.source,
                                           submit_delegation=submit, read_thread=read)
        receipt = ports.submit(self.original)
        self.assertEqual(submissions, [(self.original.target_task_id, self.expected)])
        self.assertEqual(receipt.platform_run_id, "issued-platform-turn")
        self.assertEqual(receipt.state, "queued")

    def test_control_port_never_converts_submit_reply_into_receipt(self):
        calls = []

        def submit(target, prompt):
            calls.append((target, prompt))
            return {"accepted": True, "turn_id": "untrusted-submit-reply"}

        ports = control_hosted_start_ports(
            source_thread_id=self.source, submit_delegation=submit,
            read_thread=lambda target, cursor: self.page())
        self.assertIsNone(ports.submit(self.original))
        self.assertEqual(calls, [(self.original.target_task_id, self.expected)])
