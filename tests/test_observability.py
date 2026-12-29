"""Offline tests for opt-in coordinator error reporting."""

from datetime import UTC, datetime
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, call, patch
from uuid import UUID

from uif import observability


KEY = "a" * 32
HOST = "o42.ingest.us.sentry.io"
PROJECT = "123"
DSN = f"https://{KEY}@{HOST}/{PROJECT}"
REVISION = "b" * 40
OPERATION = str(UUID(int=12))
EVENT_ID = UUID(int=16)
TIMESTAMP = datetime(2026, 12, 29, 1, 2, 3, tzinfo=UTC)
ERROR = {
    "action": "recheck_original",
    "stage": "merge",
    "outcome": "PublicationUncertain",
    "operation": OPERATION,
}
OTHER_ERROR = {**ERROR, "stage": "push"}


class ReportingTests(unittest.TestCase):
    def setUp(self):
        self.now = 100
        self.transport = Mock(return_value=(200, None, None))
        self.reporter = observability.Reporter(
            DSN,
            REVISION,
            transport=self.transport,
            clock=lambda: self.now,
        )
        self.worker = self.enterContext(patch.object(observability, "Thread"))

    def deliver(self):
        _, options = self.worker.call_args
        options["target"](*options["args"])

    def test_sends_one_https_envelope_with_only_allowlisted_fields(self):
        event = {
            **ERROR,
            "issue": "private issue",
            "title": "private title",
            "traceback": "private call stack",
            "error": "private exception",
            "url": "https://example.invalid/private",
            "credential": "private credential",
            "path": "/private/worktree",
        }
        self.reporter.transport = observability.submit
        with (
            patch.object(observability, "uuid4", return_value=EVENT_ID),
            patch.object(observability, "datetime") as clock,
            patch.object(observability.http.client, "HTTPSConnection") as connect,
        ):
            clock.now.return_value = TIMESTAMP
            connection = connect.return_value
            response = connection.getresponse.return_value.__enter__.return_value
            response.status = 200
            response.getheader.return_value = None

            self.reporter(event)
            self.deliver()

        connect.assert_called_once_with(HOST, timeout=3)
        connection.getresponse.assert_called_once_with()
        connection.close.assert_called_once_with()
        response.read.assert_not_called()
        response.getheader.assert_has_calls(
            [call("X-Sentry-Rate-Limits"), call("Retry-After")],
        )
        body = connection.request.call_args.args[2]
        connection.request.assert_called_once_with(
            "POST",
            f"/api/{PROJECT}/envelope/",
            body,
            {
                "Content-Type": "application/x-sentry-envelope",
                "X-Sentry-Auth": f"Sentry sentry_version=7, sentry_key={KEY}",
            },
        )
        header, item, payload = map(json.loads, body.splitlines())
        self.assertEqual(header, {"event_id": EVENT_ID.hex})
        self.assertEqual(item, {"type": "event"})
        self.assertEqual(
            payload,
            {
                "event_id": EVENT_ID.hex,
                "environment": "production",
                "fingerprint": ["uif", "merge", "publication_uncertain"],
                "level": "error",
                "message": "UIF merge publication_uncertain",
                "platform": "python",
                "release": REVISION,
                "tags": {
                    "component": "coordinator",
                    "correlation": "9eb35415426cc647",
                    "reason": "publication_uncertain",
                    "stage": "merge",
                },
                "timestamp": TIMESTAMP.isoformat(),
            },
        )
        self.assertNotIn(OPERATION.encode(), body)
        self.assertNotIn(KEY.encode(), body)

    def test_submit_passes_back_rate_limit_headers_without_following_redirect(self):
        with patch.object(observability.http.client, "HTTPSConnection") as connect:
            connection = connect.return_value
            response = connection.getresponse.return_value.__enter__.return_value
            response.status = 307
            response.getheader.side_effect = {
                "X-Sentry-Rate-Limits": "7500:error:organization:quota",
                "Retry-After": "5000",
                "Location": "https://example.invalid/private",
            }.get

            result = observability.submit((KEY, HOST, PROJECT), b"fixture")

        self.assertEqual(result, (307, "7500:error:organization:quota", "5000"))
        connect.assert_called_once()
        connection.request.assert_called_once()
        response.read.assert_not_called()
        connection.close.assert_called_once_with()

    def test_ignores_non_error_actions_unknown_fields_and_invalid_operation(self):
        for event in (
            {**ERROR, "action": "complete"},
            {**ERROR, "stage": "private stage"},
            {**ERROR, "outcome": "private reason"},
            {**ERROR, "operation": "private operation"},
            {},
        ):
            with self.subTest(event=event):
                self.reporter(event)
        self.worker.assert_not_called()
        self.transport.assert_not_called()

    def test_unavailable_transport_runs_in_daemon_and_never_retries_or_queues(self):
        self.transport.side_effect = TimeoutError("private failure")
        self.reporter(ERROR)
        self.worker.assert_called_once()
        self.assertIs(self.worker.call_args.kwargs["daemon"], True)
        self.worker.return_value.start.assert_called_once_with()
        self.transport.assert_not_called()

        # An event arriving while delivery is in flight is dropped, even past cooldown.
        self.now += 3600
        self.reporter(OTHER_ERROR)
        self.deliver()
        self.worker.assert_called_once()
        self.transport.assert_called_once()
        self.assertFalse(self.reporter.busy)

        self.now += 3600
        self.reporter(OTHER_ERROR)
        self.assertEqual(self.worker.call_count, 2)

    def test_deduplicates_stage_and_reason_for_a_day(self):
        self.reporter(ERROR)
        self.deliver()
        self.now += 3600
        self.reporter({**ERROR, "operation": None})
        self.worker.assert_called_once()

        self.reporter(OTHER_ERROR)
        self.assertEqual(self.worker.call_count, 2)
        self.deliver()
        self.now += 86400 - 3600
        self.reporter(ERROR)
        self.assertEqual(self.worker.call_count, 3)

    def test_http_rate_limits_and_quota_suppress_delivery(self):
        cases = (
            ((429, None, None), 3600),
            ((200, "4000.5:error:organization", None), 4001),
            ((429, "7200:error:organization:quota", "4000"), 7200),
            ((200, "7500:error:organization:quota,3900::organization", None), 7500),
            ((429, "unparseable", None), 86400),
        )
        for result, delay in cases:
            with self.subTest(result=result):
                self.now = 100
                self.worker.reset_mock()
                self.transport.return_value = result
                reporter = observability.Reporter(
                    DSN,
                    REVISION,
                    transport=self.transport,
                    clock=lambda: self.now,
                )
                reporter(ERROR)
                self.deliver()

                self.now += delay - 1
                reporter(OTHER_ERROR)
                self.worker.assert_called_once()
                self.now += 1
                reporter(OTHER_ERROR)
                self.assertEqual(self.worker.call_count, 2)


class ConfigurationTests(unittest.TestCase):
    def test_reads_only_the_sentry_credential_when_enabled(self):
        directory = Path("/test-only/credentials")
        read = Mock(return_value=DSN)
        reporter = observability.configured(read, directory, REVISION)
        read.assert_called_once_with(directory / "sentry.dsn")
        self.assertIsInstance(reporter, observability.Reporter)
        self.assertEqual(reporter.endpoint, (KEY, HOST, PROJECT))

    def test_missing_inaccessible_or_invalid_credential_disables_reporting(self):
        directory = Path("/test-only/credentials")
        with patch.object(observability.http.client, "HTTPSConnection") as connect:
            for failure in (FileNotFoundError, PermissionError):
                read = Mock(side_effect=failure)
                with self.subTest(failure=failure):
                    self.assertIsNone(
                        observability.configured(read, directory, REVISION)
                    )
                    read.assert_called_once_with(directory / "sentry.dsn")

            for dsn in (
                "disabled",
                "",
                DSN.replace("https://", "http://"),
                DSN.replace(f"{KEY}@", f"{KEY}:secret@"),
                DSN.replace(HOST, f"{HOST}.example.invalid"),
                DSN.replace(HOST, f"{HOST}:443"),
                DSN + "?private=secret",
            ):
                with self.subTest(dsn=dsn):
                    self.assertIsNone(
                        observability.configured(
                            Mock(return_value=dsn), directory, REVISION
                        ),
                    )
            self.assertIsNone(
                observability.configured(Mock(return_value=DSN), directory, "main"),
            )
        connect.assert_not_called()


class JournalTests(unittest.TestCase):
    def test_failed_hook_does_not_change_journal_or_interrupt_delivery(self):
        from contextlib import closing, redirect_stdout
        from io import StringIO
        from tempfile import TemporaryDirectory
        from uif.engine import Journal

        with (
            TemporaryDirectory() as root,
            closing(Journal(root, {}, bootstrap=True)) as journal,
        ):
            journal.generation = str(UUID(int=17))
            journal.reporter = Mock(
                side_effect=RuntimeError("private transport diagnostic")
            )
            with redirect_stdout(StringIO()) as stream:
                journal.event(
                    {"op": OPERATION},
                    stage="poll",
                    outcome="TimeoutError",
                    action="bounded_backoff",
                )
            saved = journal.db.execute("select data from events").fetchone()[0]
            self.assertEqual(json.loads(saved), json.loads(stream.getvalue()))
            journal.reporter.assert_called_once_with(json.loads(saved))
            self.assertNotIn("private transport diagnostic", saved)


if __name__ == "__main__":
    unittest.main()
