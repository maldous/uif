"""Status may retry a busy journal. The load fixture must preserve reader faults."""

import sqlite3
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from tools.operations import continuity
from uif.ops_core import Core, JournalBusy


def database_error(code):
    error = sqlite3.OperationalError("private fixture detail")
    error.sqlite_errorcode = code
    return error


class ReadOnlyBusyTests(TestCase):
    def setUp(self):
        self.core = Core(Path("/fixture"), "a" * 40, {}, None, None, None, None)

    def test_only_status_reopens_read_only_after_busy(self):
        first, last = Mock(), Mock()
        first.execute.return_value.fetchall.side_effect = database_error(
            sqlite3.SQLITE_BUSY
        )
        last.execute.return_value.fetchall.return_value = [(9, None, 1, 0)]
        with patch("uif.ops_core.sqlite3.connect", side_effect=[first, last]) as opened:
            self.assertEqual(self.core.status()["scans"], 9)
        self.assertEqual(opened.call_count, 2)
        for call, db in zip(opened.call_args_list, [first, last]):
            self.assertEqual(call.args, ("file:///fixture?mode=ro",))
            self.assertTrue(call.kwargs["uri"])
            self.assertLessEqual(call.kwargs["timeout"], 0.25)
            self.assertEqual(
                db.execute.call_args_list[0].args, ("pragma query_only=on",)
            )
            db.close.assert_called_once_with()

    def test_no_general_retry_or_error_disclosure(self):
        cases = [
            (self.core.operations, sqlite3.SQLITE_BUSY, 1),
            (self.core.status, sqlite3.SQLITE_BUSY, 2),
            (self.core.status, sqlite3.SQLITE_LOCKED, 1),
            (self.core.status, sqlite3.SQLITE_INTERRUPT, 1),
            (self.core.status, sqlite3.SQLITE_IOERR, 1),
        ]
        for read, code, expected in cases:
            with (
                self.subTest(read=read.__name__, code=code),
                patch(
                    "uif.ops_core.sqlite3.connect", side_effect=database_error(code)
                ) as connect,
            ):
                with self.assertRaisesRegex(
                    RuntimeError, "^Journal observation unavailable$"
                ):
                    read()
                self.assertEqual(connect.call_count, expected)

    def test_second_connection_only_uses_remaining_budget(self):
        with (
            patch("uif.ops_core.time.monotonic", side_effect=[10, 10, 10.28]),
            patch(
                "uif.ops_core.sqlite3.connect",
                side_effect=database_error(sqlite3.SQLITE_BUSY),
            ) as opened,
            self.assertRaises(RuntimeError),
        ):
            self.core.status()
        self.assertEqual(opened.call_count, 2)
        self.assertAlmostEqual(opened.call_args.kwargs["timeout"], 0.07)

    def test_only_busy_display_may_use_recent_unmodified_observation(self):
        actor = {"actor": "fixture", "role": "operator", "human": True}

        def read():
            return self.core.call(actor, "get_system_status", {})

        sample = {"scans": 3, "observed_at": "original", "state": "current"}
        busy = JournalBusy("busy")
        with (
            patch.object(
                self.core,
                "status",
                side_effect=[busy, sample, busy, busy, busy, busy, OSError("other")],
            ),
            patch(
                "uif.ops_core.time.monotonic",
                side_effect=[8, 10, 10.2, 10.4, 11.3, 12, 12.1, 12.2, 13],
            ),
        ):
            with self.assertRaises(JournalBusy):
                read()
            first = read()
            first["scans"] = 7
            stale = read()
            self.assertEqual(
                stale,
                {
                    "scans": 3,
                    "observed_at": "original",
                    "state": "stale",
                    "observation": "journal_busy",
                },
            )
            stale["scans"] = 8
            self.assertEqual(read()["scans"], 3)
            with self.assertRaises(JournalBusy):
                read()
            with self.assertRaises(JournalBusy):
                self.core.status()
            with self.assertRaises(OSError):
                read()

    def test_delayed_result_cannot_overwrite_later_observation(self):
        def earlier():
            with patch.object(self.core, "status", return_value={"scans": 9}):
                self.core._display_status()
            return {"scans": 8}

        with (
            patch.object(self.core, "status", side_effect=earlier),
            patch("uif.ops_core.time.monotonic", side_effect=[1, 1.1]),
        ):
            self.assertEqual(self.core._display_status()["scans"], 8)
        with (
            patch.object(self.core, "status", side_effect=JournalBusy()),
            patch("uif.ops_core.time.monotonic", return_value=2),
        ):
            self.assertEqual(self.core._display_status()["scans"], 9)

    def test_scheduler_delay_is_not_sqlite_contention(self):
        with (
            patch.object(self.core, "status", return_value={"scans": 8}),
            patch("uif.ops_core.time.monotonic", return_value=1),
        ):
            self.core._display_status()
        with (
            patch("uif.ops_core.sqlite3.connect") as connect,
            patch("uif.ops_core.time.monotonic", side_effect=[1.1, 1.1, 1.6, 1.6]),
            self.assertRaises(RuntimeError) as error,
        ):
            self.core._display_status()
        connect.assert_not_called()
        self.assertNotIsInstance(error.exception, JournalBusy)

    def test_conflicting_concurrent_scan_order_requires_fresh_read(self):
        def earlier():
            with patch.object(self.core, "status", return_value={"scans": 8}):
                self.core._display_status()
            return {"scans": 9}

        with (
            patch.object(self.core, "status", side_effect=earlier),
            patch("uif.ops_core.time.monotonic", side_effect=[1, 1.1]),
        ):
            self.assertEqual(self.core._display_status()["scans"], 9)
        with (
            patch.object(self.core, "status", side_effect=JournalBusy()),
            patch("uif.ops_core.time.monotonic", return_value=2),
            self.assertRaises(JournalBusy),
        ):
            self.core._display_status()

    def test_inflight_third_reader_cannot_repopulate_invalidated_snapshot(self):
        def first():
            with patch.object(self.core, "status", side_effect=second):
                self.assertEqual(self.core._display_status()["scans"], 9)
            return {"scans": 7}

        def second():
            with patch.object(self.core, "status", return_value={"scans": 8}):
                self.core._display_status()
            return {"scans": 9}

        with (
            patch.object(self.core, "status", side_effect=first),
            patch("uif.ops_core.time.monotonic", side_effect=[1, 1.1, 1.2]),
        ):
            self.assertEqual(self.core._display_status()["scans"], 7)
        with (
            patch.object(self.core, "status", side_effect=JournalBusy()),
            patch("uif.ops_core.time.monotonic", return_value=2),
            self.assertRaises(JournalBusy),
        ):
            self.core._display_status()
        with patch.object(
            self.core, "status", side_effect=[{"scans": 10}, JournalBusy()]
        ):
            self.core._display_status()
            self.assertEqual(self.core._display_status()["scans"], 10)


class ReaderFailureTests(TestCase):
    def test_original_failure_reaches_caller_at_each_phase(self):
        for failure_at in (1, 2, 14, 15):

            class Reader:
                count = 0

                def request(self, path, body, error_at=failure_at):
                    self.count += 1
                    if self.count == error_at:
                        raise HTTPError(path, 409, "Observation unavailable", {}, None)
                    return {"scans": 107 if self.count < 14 else 157}

            with (
                self.subTest(failure_at=failure_at),
                patch.object(continuity, "Client", side_effect=lambda *_: Reader()),
                patch.object(
                    continuity,
                    "timed_writes",
                    side_effect=lambda _, midpoint: midpoint(),
                ),
            ):
                with self.assertRaises(HTTPError) as failure:
                    continuity.concurrent_observations(None, "loopback", "fixture")
                self.assertEqual(failure.exception.code, 409)

    def test_writer_error_releases_waiting_readers(self):
        with (
            patch.object(continuity, "Client") as client,
            patch.object(
                continuity,
                "timed_writes",
                side_effect=OSError("synthetic write failure"),
            ),
        ):
            client.return_value.request.return_value = {"scans": 107}
            with self.assertRaisesRegex(OSError, "synthetic write failure"):
                continuity.concurrent_observations(None, "loopback", "fixture")
