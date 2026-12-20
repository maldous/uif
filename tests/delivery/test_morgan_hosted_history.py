from dataclasses import replace
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from uif.effect_authority import Operation, TerminalEffect

from uif.handoff_store import Hold
from uif.morgan_hosted_history import (
    control_hosted_start_ports, hosted_start_input, observe_hosted_start,
)
from uif.morgan_owner_start import (MorganStartOriginal, MorganWorkResult,
                                   observe_hosted_work_result, reconcile_hosted_start)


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

    def test_control_journal_observes_completion_after_lost_submit_response(self):
        submissions = []
        pages = {None: self.page()}

        def submit(target, prompt):
            submissions.append((target, prompt))
            raise TimeoutError()

        ports = control_hosted_start_ports(source_thread_id=self.source, submit_delegation=submit,
                                          read_thread=lambda target, cursor: pages[cursor])
        with TemporaryDirectory() as directory:
            options = dict(original_directory=Path(directory), admitted_original=self.original,
                           submit_original=ports.submit, observe_original=ports.observe)
            with self.assertRaisesRegex(Hold, 'morgan_hosted_start_unknown'):
                reconcile_hosted_start(self.original.dispatch_id, **options)
            for status, observed in [('queued', 'queued'), ('completed', 'completed')]:
                pages[None] = self.page(self.turn(status=status))
                receipt = reconcile_hosted_start(self.original.dispatch_id, **options)
                self.assertEqual((receipt.platform_run_id, receipt.state), ('fixture-platform-turn', observed))
        self.assertEqual(submissions, [(self.original.target_task_id, self.expected)])

    def test_work_result_requires_same_live_claim_original_and_hosted_turn(self):
        from test_native_remote_authority import RECORD
        fence = RECORD.lease.fence
        operation = Operation(fence, 'fixture-original', 'd' * 64)
        terminal = TerminalEffect(operation, 'verified', 'e' * 64)
        observe = lambda original: self.observe({None: self.page(self.turn())})
        submit = Mock(side_effect=observe)
        current = Mock(return_value=RECORD)
        read = Mock()
        with TemporaryDirectory() as directory:
            journal = Path(directory)
            ack = reconcile_hosted_start(self.original.dispatch_id, original_directory=journal,
                admitted_original=self.original, submit_original=submit, observe_original=observe)
            options = dict(original_directory=journal, operation=operation, attempt_id=RECORD.attempt_id,
                           observe_original=observe, read_current_claim=current, read_verified_result=read,
                           clock=lambda: RECORD.lease.expires_at - 1)
            result = MorganWorkResult(ack.start_id, ack.platform_run_id, RECORD.attempt_id, terminal, 'report')
            for invalid in (None, ack, replace(result, terminal=replace(terminal, status='denied')),
                            replace(result, terminal=replace(terminal, operation=replace(operation, payload_sha256='f'*64))),
                            replace(result, attempt_id='other'), replace(result, start_id='a'*64),
                            replace(result, platform_run_id='other'), replace(result, terminal=replace(
                                terminal, operation=replace(operation, original_id='other')))):
                read.return_value = invalid
                with self.assertRaisesRegex(Hold, 'result_unverified'):
                    observe_hosted_work_result(self.original, **options)
            read.side_effect = TimeoutError()
            with self.assertRaises(TimeoutError):
                observe_hosted_work_result(self.original, **options)
            read.side_effect = None
            read.return_value = result
            for other in (None, replace(RECORD, attempt_id='other'), replace(RECORD, lease=replace(
                    RECORD.lease, fence=replace(fence, generation=fence.generation + 1))),
                    replace(RECORD, lease=replace(RECORD.lease, fence=replace(fence, scope=replace(
                        fence.scope, key=replace(fence.scope.key, issue_id='00000000-0000-4000-8000-000000000099')))))):
                current.side_effect = [RECORD, other]
                with self.assertRaisesRegex(Hold, 'claim_changed'):
                    observe_hosted_work_result(self.original, **options)
            current.side_effect = None
            expires = RECORD.lease.expires_at
            with self.assertRaisesRegex(Hold, 'claim_changed'):
                observe_hosted_work_result(self.original, **{**options, 'clock': Mock(side_effect=[expires-1, expires])})
            self.assertFalse((journal / (self.original.dispatch_id + '.morgan-work-result')).exists())
            for _ in range(2):
                self.assertEqual(observe_hosted_work_result(self.original, **options), result)
            read.return_value = replace(result, text='different')
            with self.assertRaisesRegex(Hold, 'bytes_changed'):
                observe_hosted_work_result(self.original, **options)
            submit.assert_called_once_with(self.original)
            current.assert_called_with(fence.scope.key.issue_id)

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
