"""Deterministic samples and retention for private Operations telemetry."""

import sqlite3
import unittest
from contextlib import closing, redirect_stdout
from datetime import UTC, datetime, timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from test_ops_remote import HAS_REMOTE

from uif.ops_core import Core, JournalBusy
from uif.ops_history import History
from uif.ops_metrics import MetricException, MetricsSample, MetricsSampler
from uif.ops_runtime import observe

NOW = datetime(2026, 12, 29, tzinfo=UTC)
GIB = 1024**3


def sample(at=NOW, *, cpu_pct=None, exceptions=MetricException.NONE):
    return MetricsSample(at, cpu_pct, None, None, None, 7, 1, exceptions)


class SamplerTests(unittest.TestCase):
    def setUp(self):
        self.core = Mock(journal=Path("/fixture/state.db"))
        self.core.status.return_value = {
            "scans": 7,
            "active": 1,
            "last_sync": NOW.isoformat(),
            "disk_free": 2 * GIB,
        }

    def test_standby_is_not_a_poll_failure(self):
        self.core.status.return_value.update(
            state="standby", last_sync=(NOW - timedelta(days=1)).isoformat()
        )
        result = MetricsSampler(clock=lambda: NOW).sample(self.core)
        self.assertIsNone(result.poll_age_s)
        self.assertFalse(result.exceptions & MetricException.STALE_POLL)
        self.assertEqual(result.scans, 7)

    def test_cpu_uses_elapsed_time_and_keeps_restarts_and_gaps_null(self):
        times = [0, 30, 60, 120, 150, 180, 210, 240]
        wall_times = [0, 30, 60, 120, 150, 140, 170, 200]
        sampler = MetricsSampler(
            clock=Mock(
                side_effect=[NOW + timedelta(seconds=value) for value in wall_times]
            )
        )
        with (
            patch("uif.ops_metrics.time.monotonic", side_effect=times),
            patch(
                "uif.ops_metrics.time.process_time",
                side_effect=[1, 46, 46, 48, 10, 15, 2, 5],
            ),
            patch("uif.ops_metrics.os.getpid", side_effect=[1, 1, 1, 1, 2, 2, 2, 2]),
            patch("uif.ops_metrics._proc", return_value=""),
        ):
            actual = [sampler.sample(self.core).cpu_pct for _ in times]
        self.assertEqual(actual, [None, 150, 0, None, None, None, None, 10])
        with patch("uif.ops_metrics._proc", return_value=""):
            restarted = MetricsSampler(clock=lambda: NOW).sample(self.core)
        self.assertIsNone(restarted.cpu_pct)

    def test_current_rss_and_exceptions_use_independent_observations(self):
        self.core.status.return_value["last_sync"] = (
            NOW - timedelta(seconds=61)
        ).isoformat()
        self.core.status.return_value["disk_free"] = GIB - 1
        proc = {
            "/proc/self/statm": "800 150 60 2 0 30 0\n",
            "/proc/pressure/memory": "some avg10=2.17 avg60=2.00 total=20\nfull avg10=0.17 avg60=0.00 total=2\n",
        }
        with (
            patch("uif.ops_metrics._proc", side_effect=proc.__getitem__),
            patch("uif.ops_metrics.os.sysconf", return_value=4096),
        ):
            reading = MetricsSampler(clock=lambda: NOW).sample(self.core)
        self.assertEqual(reading.rss_bytes, 150 * 4096)
        self.assertEqual(reading.poll_age_s, 61)
        self.assertEqual(reading.disk_free_bytes, GIB - 1)
        self.assertEqual((reading.scans, reading.active), (7, 1))
        self.assertEqual(
            reading.exceptions,
            MetricException.STALE_POLL
            | MetricException.DISK_LOW
            | MetricException.MEMORY_PRESSURE,
        )

    def test_busy_status_keeps_unknown_fields_separate_from_host_metrics(self):
        self.core.status.side_effect = JournalBusy("private diagnostic")
        with (
            patch("uif.ops_metrics._proc", return_value="malformed"),
            patch(
                "uif.ops_metrics.shutil.disk_usage",
                return_value=SimpleNamespace(free=2 * GIB),
            ),
        ):
            reading = MetricsSampler(clock=lambda: NOW).sample(self.core)
        self.assertEqual(reading.disk_free_bytes, 2 * GIB)
        self.assertEqual(
            (reading.poll_age_s, reading.scans, reading.active, reading.rss_bytes),
            (None, None, None, None),
        )
        self.assertEqual(reading.exceptions, 0)
        self.core._display_status.assert_not_called()

    def test_naive_journal_poll_time_does_not_drop_independent_host_metrics(self):
        core = Core(Path("/fixture/state.db"), "a" * 40, {}, None, None, None, None)
        naive = NOW.replace(tzinfo=None).isoformat()
        with (
            patch.object(core, "_read", return_value=[(7, naive, 0, 1)]),
            patch("uif.ops_metrics._rss_bytes", return_value=42),
            patch("uif.ops_metrics._memory_pressure", return_value=False),
            patch(
                "uif.ops_metrics.shutil.disk_usage",
                return_value=SimpleNamespace(free=2 * GIB),
            ),
        ):
            reading = MetricsSampler(clock=lambda: NOW).sample(core)
        self.assertEqual(
            (reading.poll_age_s, reading.scans, reading.active), (None, None, None)
        )
        self.assertEqual((reading.rss_bytes, reading.disk_free_bytes), (42, 2 * GIB))
        self.assertEqual(reading.exceptions, 0)

    def test_future_poll_and_unavailable_linux_reads_do_not_emit_alerts(self):
        self.core.status.return_value = {
            "scans": -1,
            "active": 0,
            "last_sync": (NOW + timedelta(seconds=1)).isoformat(),
            "disk_free": None,
        }
        with (
            patch("uif.ops_metrics.Path.open", side_effect=OSError),
            patch("uif.ops_metrics.shutil.disk_usage", side_effect=OSError),
        ):
            reading = MetricsSampler(clock=lambda: NOW).sample(self.core)
        self.assertEqual(
            (
                reading.poll_age_s,
                reading.scans,
                reading.rss_bytes,
                reading.disk_free_bytes,
            ),
            (None, None, None, None),
        )
        self.assertEqual(reading.active, 0)
        self.assertEqual(reading.exceptions, 0)


class HistoryMetricsTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory())) / "history"
        self.history = History(self.directory, clock=lambda: NOW)

    def test_scope_chronology_window_and_null_values(self):
        self.history.sample_metrics(sample(NOW + timedelta(seconds=1)))
        self.history.sample_metrics(sample(NOW - timedelta(hours=1, seconds=1)))
        for offset in range(122):
            self.history.sample_metrics(
                sample(
                    NOW - timedelta(seconds=offset * 2),
                    cpu_pct=0 if offset == 1 else None,
                    exceptions=MetricException.STALE_POLL
                    if offset == 0
                    else MetricException.NONE,
                )
            )
        reopened = History(self.directory, clock=lambda: NOW)
        core = Core(Path("/fixture"), "a" * 40, {}, reopened, None, None, None)
        actor = {
            "actor": "fixture",
            "human": False,
            "role": "operator",
            "scopes": ["get_history"],
        }
        response = core.call(actor, "get_history", {})
        readings = response["telemetry"]
        self.assertEqual(len(readings), 120)
        self.assertEqual([r["at"] for r in readings], sorted(r["at"] for r in readings))
        self.assertEqual(
            readings[0]["at"],
            (NOW - timedelta(seconds=238)).isoformat(timespec="microseconds"),
        )
        self.assertEqual(readings[-2]["cpu_pct"], 0)
        self.assertEqual(
            readings[-1],
            {
                "at": NOW.isoformat(timespec="microseconds"),
                "cpu_pct": None,
                "rss_bytes": None,
                "disk_free_bytes": None,
                "poll_age_s": None,
                "scans": 7,
                "active": 1,
                "exceptions": ["stale_poll"],
            },
        )
        self.assertEqual(response["telemetry_exceptions"], [readings[-1]])

    def test_exception_history_is_recent_first_bounded_and_survives_reopen(self):
        flag = MetricException.MEMORY_PRESSURE
        self.history.sample_metrics(sample(NOW))
        self.history.sample_metrics(sample(NOW + timedelta(seconds=1), exceptions=flag))
        for hour in range(61, 0, -1):
            self.history.sample_metrics(
                sample(NOW - timedelta(hours=hour, seconds=1), exceptions=flag)
            )
        reopened = History(self.directory, clock=lambda: NOW)
        result = reopened.summary()
        self.assertEqual([row["exceptions"] for row in result["telemetry"]], [[]])
        rows = result["telemetry_exceptions"]
        self.assertEqual(len(rows), 60)
        self.assertEqual(
            [row["at"] for row in rows],
            [
                (NOW - timedelta(hours=hour, seconds=1)).isoformat(
                    timespec="microseconds"
                )
                for hour in range(1, 61)
            ],
        )
        self.assertTrue(all(row["exceptions"] == ["memory_pressure"] for row in rows))
        self.assertTrue(all(row["cpu_pct"] is None for row in rows))

    def test_age_and_row_caps_keep_expired_records_out_of_storage(self):
        flag = MetricException.DISK_LOW
        self.history.sample_metrics(sample(NOW - timedelta(days=91), exceptions=flag))
        cutoff = NOW - timedelta(days=90)
        self.history.sample_metrics(sample(cutoff, exceptions=flag))
        with closing(sqlite3.connect(self.history.db)) as conn:
            self.assertEqual(
                conn.execute("select count(*) from telemetry").fetchone()[0], 1
            )
        initial = self.history.summary()
        self.assertEqual(initial["telemetry"], [])
        self.assertEqual(
            [row["at"] for row in initial["telemetry_exceptions"]],
            [cutoff.isoformat(timespec="microseconds")],
        )
        later = History(self.directory, clock=lambda: NOW + timedelta(microseconds=1))
        self.assertEqual(later.summary()["telemetry_exceptions"], [])
        with patch("uif.ops_history._MAX_METRIC_ROWS", 2):
            self.history.sample_metrics(sample(NOW - timedelta(seconds=30)))
            self.history.sample_metrics(sample())
        with closing(sqlite3.connect(self.history.db)) as conn:
            stored = conn.execute("select at from telemetry order by id").fetchall()
        self.assertEqual(len(stored), 2)
        self.assertEqual(len(self.history.summary()["telemetry"]), 2)

    def test_legacy_index_opens_and_missing_metric_table_does_not_block_reads(self):
        with closing(sqlite3.connect(self.history.db)) as conn, conn:
            conn.execute("drop table telemetry")
        self.assertEqual(self.history.summary()["telemetry"], [])
        self.assertEqual(self.history.summary()["telemetry_exceptions"], [])
        self.assertEqual(self.history.summary()["latest"], 0)
        reopened = History(self.directory, clock=lambda: NOW)
        reopened.sample_metrics(sample())
        self.assertEqual(len(reopened.summary()["telemetry"]), 1)

    @unittest.skipUnless(
        HAS_REMOTE, "Optional remote Operations dependencies unavailable"
    )
    def test_remote_history_projection_preserves_existing_reads_without_metrics(self):
        from uif.ops_remote import _PROJECTIONS, _project

        self.history.sample_metrics(sample(exceptions=MetricException.STALE_POLL))
        summary = self.history.summary()
        self.assertTrue(summary["telemetry"])
        self.assertTrue(summary["telemetry_exceptions"])
        projected = _project(summary, _PROJECTIONS["get_history"])
        self.assertEqual(projected["state"], summary["state"])
        self.assertNotIn("telemetry", projected)
        self.assertNotIn("telemetry_exceptions", projected)


class ObserverIsolationTests(unittest.TestCase):
    def test_failures_leave_other_sampling_and_observer_state_independent(self):
        stop = Mock()
        core = Mock()
        core.history.sync.return_value = "observed"
        core.health.side_effect = [OSError("private health detail"), {}, {}]
        core.history.sample_metrics.side_effect = [
            None,
            OSError("private metric detail"),
            None,
        ]
        tick = 0

        def wait(seconds):
            nonlocal tick
            self.assertEqual(seconds, 0.5)
            tick += 1

        stop.is_set.side_effect = lambda: tick >= 3
        stop.wait.side_effect = wait
        with (
            patch("uif.ops_runtime.time", SimpleNamespace(monotonic=lambda: tick * 30)),
            patch("uif.ops_metrics.MetricsSampler") as sampler,
            redirect_stdout(StringIO()) as output,
        ):
            sampler.return_value.sample.return_value = sample()
            observe(core, stop)
        self.assertEqual(core.history.sync.call_count, 3)
        self.assertEqual(core.history.sample_health.call_count, 2)
        self.assertEqual(core.history.sample_metrics.call_count, 3)
        self.assertIsNone(core.history_error)
        sampler.return_value.reset.assert_called_once()
        self.assertIn("telemetry_observation", output.getvalue())
        self.assertIn("health_observation", output.getvalue())
        self.assertNotIn("private", output.getvalue())
