import hashlib
import json
import sqlite3
import unittest
from contextlib import closing
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID

from uif.ops_history import History

NOW = datetime(2026, 12, 29, tzinfo=UTC)
GENERATION = str(UUID(int=7))
OPERATION = str(UUID(int=8))
RELEASE = "a" * 40
SECRET = "private source payload never projected"


def source(path, generation=GENERATION):
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript("""
            create table activation(generation text);
            create table events(seq integer primary key,at text,op text,data text);
        """)
        with conn:
            conn.execute("insert into activation values(?)", (generation,))


def event(
    seq,
    *,
    at=NOW,
    stage="build",
    outcome="WorkerError",
    operation=OPERATION,
    release=RELEASE,
):
    return (
        seq,
        at.isoformat(),
        operation,
        json.dumps(
            {
                "at": at.isoformat(),
                "stage": stage,
                "outcome": outcome,
                "attempt": 1,
                "source": {"commit": release, "other": SECRET},
                "action": "recheck_original",
                "token": SECRET,
                "operation": operation,
                "detail": SECRET,
                "issue": str(UUID(int=9)),
            }
        ),
    )


def append(path, *rows):
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executemany("insert into events values(?,?,?,?)", rows)


class HistoryTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.journal = self.root / "state.db"
        source(self.journal)
        self.history = History(self.root / "index", clock=lambda: NOW)

    def test_original_continuation_is_searchable_without_advancing_poll_evidence(self):
        append(
            self.journal,
            event(1, stage="continuation", outcome="success", operation=None),
            event(2, outcome="InferenceAccountingPending"),
            event(3, stage="new", outcome="DuplicateOutcome"),
        )
        self.assertEqual(self.history.sync(self.journal), "observed")
        summary = self.history.search(stage="continuation")
        self.assertEqual(summary["gaps"], [])
        self.assertEqual(self.history.search(stage="poll")["items"], [])
        (cycle,) = summary["items"]
        self.assertEqual((cycle["release"], cycle["operation"]), (RELEASE, None))
        events = self.history.search(operation=OPERATION)
        self.assertEqual({item["outcome"] for item in events["items"]},
                         {"DuplicateOutcome", "InferenceAccountingPending"})
        self.assertNotIn(SECRET, json.dumps([summary, events]))

    def test_exposes_lane_retirement_and_writer_change_without_private_details(self):
        append(self.journal,
               event(1, stage="configuration", outcome="linear_writer_handover", operation=None),
               event(2, stage="lane_retirement", outcome="retired"),
               event(3, stage="configuration", outcome="linear_writer_handover_inverse", operation=None))
        self.assertEqual(self.history.sync(self.journal), "observed")
        results = self.history.search(stage="lane_retirement", operation=OPERATION)
        (eviction,) = results["items"]
        self.assertEqual((eviction["outcome"], eviction["attempt"]), ("retired", 1))
        self.assertNotIn(SECRET, json.dumps(results))
        changes = self.history.search(stage="configuration")
        self.assertEqual({item["outcome"] for item in changes["items"]},
                         {"linear_writer_handover", "linear_writer_handover_inverse"})
        self.assertNotIn(SECRET, json.dumps(changes))

    def test_route_checks_and_configuration_keep_their_disposition_and_no_private_details(self):
        append(self.journal,
               event(1, stage="configuration", outcome="routes_added", operation=None),
               event(2, stage="configuration", outcome="routes_reversed", operation=None),
               event(3, stage="route_check", outcome="verified"),
               event(4, stage="route_check", outcome="RouteCheckFailed"))
        self.assertEqual(self.history.sync(self.journal), "observed")
        checks = self.history.search(stage="route_check", operation=OPERATION)
        self.assertEqual({(item["outcome"], item["level"]) for item in checks["items"]},
                         {("verified", "info"), ("RouteCheckFailed", "error")})
        changes = self.history.search(stage="configuration")
        self.assertEqual({item["outcome"] for item in changes["items"]},
                         {"routes_added", "routes_reversed"})
        self.assertEqual(self.history.summary()["gaps"], [])
        self.assertNotIn(SECRET, json.dumps([changes, checks]))

    def test_stopped_change_projects_its_own_release_without_moving_the_running_checkpoint(self):
        successor = "b" * 40
        append(self.journal, event(1, stage="startup", outcome="running", operation=None))

        def change(seq, action, commit):
            data = dict(stage="configuration", outcome=action,
                        release={"commit": commit, "other": SECRET})
            return seq, NOW.isoformat(), None, json.dumps(data)

        for seq, action in ((2, "routes_added"), (3, "routes_reversed")):
            row = change(seq, action, successor)
            append(self.journal, row)
            self.assertEqual(self.history.sync(self.journal), "observed")
            with closing(sqlite3.connect(self.history.db)) as db:
                self.assertEqual(
                    db.execute("select release,anchor,standby_anchor,epoch from source").fetchone(),
                    (RELEASE, History._anchor(change(seq, "unknown", successor)), None, 0),
                )
            (receipt,) = self.history.search(outcome=action)["items"]
            self.assertEqual((receipt["release"], receipt["level"]), (successor, "info"))
            self.assertNotIn(SECRET, json.dumps(receipt))
        append(self.journal, event(4), change(5, "routes_added", SECRET),
               event(6, stage="startup", outcome="running", operation=None, release=successor),
               event(7))
        self.history.sync(self.journal)
        self.assertEqual(self.history.summary()["gaps"], [])
        self.assertEqual([r["release"] for r in self.history.search(stage="build")["items"]],
                         [RELEASE, successor])
        self.assertIsNone(self.history.search(outcome="routes_added")["items"][-1]["release"])

    def test_live_page_search_gap_health_and_allowlist(self):
        append(
            self.journal,
            event(3, stage="startup", outcome="running", operation=None),
            event(4),
            event(5, outcome=SECRET),
            event(6, stage=SECRET),
            event(7),
        )
        hash_before = hashlib.sha256(self.journal.read_bytes()).hexdigest()
        self.assertEqual(self.history.sync(self.journal), "observed")
        self.assertEqual(
            hashlib.sha256(self.journal.read_bytes()).hexdigest(), hash_before
        )
        report = self.history.search(
            query="WorkerError build", level="error", operation=OPERATION
        )
        self.assertEqual([row["seq"] for row in report["items"]], [3, 6])
        self.assertEqual([row["release"] for row in report["items"]], [RELEASE, None])
        self.assertEqual(
            [gap["kind"] for gap in report["gaps"]],
            ["event_unavailable", "journal_missing"],
        )
        self.assertEqual(report["gaps"][1]["first"], 1)
        self.assertEqual(report["gaps"][1]["last"], 2)
        self.assertEqual(self.history.events(0)[0]["gap"]["kind"], "journal_missing")
        self.assertEqual(self.history.inspect("3")["outcome"], "WorkerError")
        self.assertEqual(len(self.history.inspect("WorkerError")["items"]), 2)
        self.assertEqual(self.history.summary()["incidents"][0]["total"], 2)
        self.assertEqual(
            self.history.search(query="unknown_error")["items"][0]["outcome"],
            "unknown_error",
        )
        self.assertEqual(self.history.search(query="private")["items"], [])
        blob = self.history.export()[0]
        self.assertNotIn(SECRET.encode(), blob)
        self.assertNotIn(b'"issue"', blob)
        self.assertNotIn(
            SECRET.encode(), (self.history.root / "history.db").read_bytes()
        )
        self.assertEqual(self.history.sync(self.journal), "observed")
        self.assertEqual(self.history.summary()["latest"], 6)
        self.assertEqual(self.history.sync(self.root / "missing.db"), "unavailable")
        self.assertEqual(self.history.summary()["state"], "unavailable")
        self.assertEqual(
            self.history.summary()["last_sync"], NOW.isoformat(timespec="microseconds")
        )
        self.assertFalse((self.root / "missing.db").exists())

    def test_release_is_unknown_after_missing_source_rows(self):
        append(
            self.journal,
            event(1, stage="startup"),
            event(3),
            event(4, stage="poll"),
            event(5),
        )
        self.history.sync(self.journal)
        self.assertEqual(
            [r["release"] for r in self.history.search(stage="build")["items"]],
            [None, RELEASE],
        )

    def test_compares_exact_active_release_observations(self):
        candidate = "b" * 40
        archived = "c" * 40
        append(
            self.journal,
            event(1, at=NOW - timedelta(days=100), stage="startup", release=archived),
            event(2, at=NOW - timedelta(days=2), stage="startup", outcome="running"),
            event(3, at=NOW - timedelta(days=1)),
            event(4, at=NOW - timedelta(days=1)),
            event(6),  # A missing source row removes attribution until the next poll.
            event(7, stage="poll", outcome="checking", release=candidate),
            event(8, outcome="stopped_reconcile_original"),
        )
        self.assertEqual(self.history.sync(self.journal), "observed")
        report = self.history.compare_releases(RELEASE, candidate)
        self.assertEqual(
            report["baseline"]["levels"], dict(debug=0, info=1, warning=0, error=2)
        )
        self.assertEqual(report["baseline"]["total"], 3)
        self.assertEqual(
            report["baseline"]["first_seen"],
            (NOW - timedelta(days=2)).isoformat(timespec="microseconds"),
        )
        self.assertEqual(
            report["baseline"]["last_seen"],
            (NOW - timedelta(days=1)).isoformat(timespec="microseconds"),
        )
        self.assertEqual(
            report["baseline"]["incidents"],
            [dict(level="error", stage="build", outcome="WorkerError", total=2)],
        )
        self.assertEqual(
            report["candidate"]["levels"], dict(debug=1, info=0, warning=1, error=0)
        )
        self.assertEqual(report["candidate"]["total"], 2)
        self.assertNotIn(SECRET, json.dumps(report))

        self.assertTrue(self.history.summary()["archives"])
        missing = self.history.compare_releases(archived, candidate)["baseline"]
        self.assertEqual(
            missing,
            dict(
                release=archived,
                first_seen=None,
                last_seen=None,
                total=None,
                levels=None,
                incidents=[],
            ),
        )
        for pair in (("a" * 39, candidate), (RELEASE, RELEASE), (None, candidate)):
            with self.subTest(pair=pair), self.assertRaises(ValueError):
                self.history.compare_releases(*pair)

    def test_bounded_pages_and_replacement_survive_restart(self):
        append(self.journal, *(event(seq) for seq in range(1, 503)))
        self.assertEqual(self.history.sync(self.journal), "catching_up")
        self.assertEqual(self.history.summary()["latest"], 500)
        reopened = History(self.history.root, clock=lambda: NOW)
        reopened.sync(self.journal)
        self.assertEqual(reopened.summary()["latest"], 502)
        self.assertEqual(len(reopened.events(200)), 100)
        self.journal.unlink()
        source(self.journal, str(UUID(int=10)))
        append(self.journal, event(1))
        reopened.sync(self.journal)
        self.assertEqual(reopened.events(502)[0]["gap"]["kind"], "journal_replaced")
        self.assertEqual(reopened.events(502)[1]["seq"], 504)
        self.assertEqual(reopened.events(600)[0]["gap"]["kind"], "refresh_required")

    def test_same_generation_rewind_persists_new_observation_epoch(self):
        append(self.journal, event(1), event(2, stage="merge"))
        self.history.sync(self.journal)
        original_inode = self.journal.stat().st_ino
        with closing(sqlite3.connect(self.journal)) as conn, conn:
            conn.execute("delete from events")
        append(self.journal, event(1, outcome="confirmed"))
        self.assertEqual(self.journal.stat().st_ino, original_inode)
        self.history.sync(self.journal)
        replay = self.history.events(2)
        self.assertEqual(replay[0]["gap"]["kind"], "journal_rewound")
        self.assertEqual(replay[1]["outcome"], "confirmed")
        reopened = History(self.history.root, clock=lambda: NOW)
        append(self.journal, event(2, stage="review"))
        reopened.sync(self.journal)
        self.assertEqual(reopened.events(replay[-1]["seq"])[0]["stage"], "review")
        latest = reopened.summary()["latest"]
        reopened.sync(self.journal)
        self.assertEqual(reopened.summary()["latest"], latest)
        self.assertEqual(len(reopened.summary()["gaps"]), 1)

    def test_standby_is_informational_only_at_startup_and_preserves_old_checkpoint(
        self,
    ):
        row = (
            1,
            NOW.isoformat(),
            None,
            json.dumps({"stage": "startup", "outcome": "standby"}),
        )
        append(self.journal, row)
        self.history.sync(self.journal)
        self.assertEqual(
            self.history.search(outcome="standby")["items"][0]["level"], "info"
        )
        previous = (*row[:3], json.dumps({"stage": "startup", "outcome": "unknown"}))
        legacy = History._anchor(previous)
        self.assertNotEqual(legacy, History._anchor(row))
        with closing(sqlite3.connect(self.history.db)) as conn, conn:
            conn.execute("update source set standby_anchor=NULL,anchor=?", (legacy,))
        self.history.sync(self.journal)
        self.assertFalse(self.history.summary()["gaps"])
        append(self.journal, event(2, stage="build", outcome="standby"))
        self.history.sync(self.journal)
        self.assertEqual(len(self.history.search(outcome="standby")["items"]), 1)
        self.assertFalse(self.history.summary()["gaps"])

    def test_standby_checkpoint_preserves_rollback_and_detects_rewrite(self):
        row = (1, NOW.isoformat(), None, json.dumps(dict(stage="startup", outcome="standby")))
        append(self.journal, row)
        self.history.sync(self.journal)
        old_row = (*row[:3], json.dumps(dict(stage="startup", outcome="unknown")))
        with closing(sqlite3.connect(self.history.db)) as db:
            self.assertEqual(
                db.execute("select anchor,standby_anchor from source").fetchone(),
                (History._anchor(old_row), History._anchor(row)),
            )
        # Changing standby to unknown leaves the old digest unchanged.
        with closing(sqlite3.connect(self.journal)) as db, db:
            db.execute("update events set data=? where seq=1", (old_row[3],))
        self.history.sync(self.journal)
        self.assertEqual(self.history.summary()["gaps"][0]["kind"], "journal_rewound")

    def test_changed_anchor_detects_rewind_that_already_reached_checkpoint(self):
        append(self.journal, event(1), event(2, stage="merge"))
        self.history.sync(self.journal)
        with closing(sqlite3.connect(self.journal)) as conn, conn:
            conn.execute("delete from events")
        append(
            self.journal,
            event(1, outcome="confirmed"),
            event(2, stage="review"),
            event(3),
        )
        self.history.sync(self.journal)
        replay = self.history.events(2)
        self.assertEqual(replay[0]["gap"]["kind"], "journal_rewound")
        self.assertEqual(
            [row["stage"] for row in replay[1:]], ["build", "review", "build"]
        )

    def test_previous_index_schema_keeps_cursor_during_upgrade(self):
        append(self.journal, event(1))
        self.history.sync(self.journal)
        with closing(sqlite3.connect(self.history.db)) as conn, conn:
            conn.execute("alter table source drop column epoch")
            conn.execute("alter table source drop column anchor")
        reopened = History(self.history.root, clock=lambda: NOW)
        reopened.sync(self.journal)
        self.assertEqual(reopened.summary()["latest"], 1)
        append(self.journal, event(2))
        reopened.sync(self.journal)
        self.assertEqual(reopened.summary()["latest"], 2)

    def test_configured_retention_and_disk_reserve_recovery(self):
        history = History(self.history.root, retention_days=1, clock=lambda: NOW)
        append(self.journal, event(1))
        history.sync(self.journal)
        append(self.journal, event(2, at=NOW - timedelta(days=2)))
        stats = SimpleNamespace(free=1024, total=2**30)
        with patch("uif.ops_history.shutil.disk_usage", return_value=stats):
            self.assertEqual(history.sync(self.journal), "disk_unavailable")
            self.assertEqual(history.summary()["disk"]["state"], "low")
            self.assertEqual(history.summary()["latest"], 1)
            self.assertEqual(history.search()["items"][0]["seq"], 1)
            with self.assertRaises(RuntimeError):
                history.archive_old()
            stream = BytesIO(b"held")
            with self.assertRaises(RuntimeError):
                history.import_journalctl(stream)
            self.assertEqual(stream.tell(), 0)
        self.assertEqual(history.sync(self.journal), "observed")
        summary = history.summary()
        self.assertEqual(summary["retention_days"], 1)
        self.assertEqual(summary["latest"], 2)
        self.assertEqual(summary["archive_stats"]["segments"], 1)
        self.assertEqual([row["seq"] for row in history.search()["items"]], [1])
        with self.assertRaises(ValueError):
            History(self.history.root, retention_days=0)

    def test_history_outlives_journal_pruning_and_replays_across_readers(self):
        append(self.journal, *(event(seq) for seq in range(1, 10001)))
        while self.history.sync(self.journal) == "catching_up":
            pass
        cursor = self.history.events(0)[-1]["seq"]
        append(self.journal, *(event(seq) for seq in range(10001, 10501)))
        with closing(sqlite3.connect(self.journal)) as writer, writer:
            writer.execute("delete from events where seq<=500")
        with closing(sqlite3.connect(self.history.db)) as reader:
            reader.execute("begin")
            self.assertEqual(
                reader.execute("select max(seq) from event").fetchone()[0], 10000
            )
            while self.history.sync(self.journal) == "catching_up":
                pass
            self.assertEqual(
                reader.execute("select max(seq) from event").fetchone()[0], 10000
            )
        self.assertEqual(self.history.summary()["latest"], 10500)
        self.assertEqual(self.history.summary()["gaps"], [])
        self.assertEqual(self.history.events(cursor)[0]["seq"], cursor + 1)
        self.assertEqual(self.history.search(limit=1)["items"][0]["seq"], 1)

    def test_locked_source_returns_unavailable_without_mutation(self):
        append(self.journal, event(1))
        with closing(sqlite3.connect(self.journal)) as writer:
            writer.execute("begin exclusive")
            self.assertEqual(self.history.sync(self.journal), "unavailable")
        self.assertEqual(self.history.sync(self.journal), "observed")
        self.assertEqual(self.history.summary()["latest"], 1)

    def test_filters_fts_cursor_and_export(self):
        append(
            self.journal,
            event(1, at=NOW - timedelta(days=1)),
            event(2, outcome="confirmed"),
            event(3, stage="pull secret"),
            event(4, outcome="WorkerError"),
            event(5, stage="merge"),
        )
        self.history.sync(self.journal)
        items = self.history.search(
            query="WorkerError", until=NOW.isoformat(), stage="build"
        )["items"]
        self.assertEqual([row["seq"] for row in items], [1])
        items = self.history.search(since=NOW.isoformat(), outcome="WorkerError")[
            "items"
        ]
        self.assertEqual([row["seq"] for row in items], [4, 5])
        data, cursor = self.history.export(query="WorkerError", limit=1)
        self.assertEqual(json.loads(data)["seq"], 1)
        data, cursor = self.history.export(query="WorkerError", after=cursor, limit=2)
        self.assertEqual([json.loads(row)["seq"] for row in data.splitlines()], [4, 5])
        self.assertIsNone(cursor)
        self.assertEqual(
            self.history.search(query='WorkerError OR "confirmed"')["items"], []
        )
        for kwargs in (
            {"limit": -1},
            {"operation": SECRET},
            {"since": "garbled"},
            {"after": True},
        ):
            with self.assertRaises(ValueError):
                self.history.search(**kwargs)

    def test_archive_integrity_retention_and_receipt(self):
        receipt_id = str(UUID(int=11))
        receipt = self.history.record_receipt(receipt_id, "restart_uif", "uncertain")
        self.assertEqual(
            receipt, self.history.record_receipt(receipt_id, "restart_uif", "uncertain")
        )
        with self.assertRaises(RuntimeError):
            self.history.record_receipt(receipt_id, "restart_uif", "completed")
        older = NOW - timedelta(days=91)
        append(self.journal, event(1, at=older), event(2), event(3, at=older))
        self.history.sync(self.journal)
        stats = self.history.summary()
        self.assertEqual(stats["retention_days"], 90)
        self.assertGreater(stats["disk"]["free"], 0)
        self.assertEqual(stats["archive_stats"]["segments"], 1)
        self.assertEqual(stats["archives"][0]["events"], 2)
        name = stats["archives"][0]["name"]
        content = self.history.segment(name)
        self.assertEqual(
            [json.loads(line)["seq"] for line in content.splitlines()], [1, 3]
        )
        self.assertNotIn(SECRET.encode(), content)
        self.assertEqual(
            [row["seq"] for row in self.history.search("WorkerError")["items"]], [2]
        )
        replay = self.history.events(0)
        self.assertEqual([row["seq"] for row in replay], [1, 2])
        self.assertEqual(replay[0]["gap"]["first"], 1)
        self.assertEqual(self.history.events(2)[0]["gap"]["last"], 3)
        path = self.history.archive / name
        path.write_bytes(path.read_bytes()[:-1])
        with self.assertRaises(ValueError):
            self.history.segment(name)
        reopened = History(self.history.root, clock=lambda: NOW)
        self.assertEqual(reopened.receipts(), [receipt])
        self.assertEqual(reopened.summary()["archive_state"], "integrity_error")
        with self.assertRaises(ValueError):
            reopened.segment("../history.db")

    def test_import_stays_bounded_and_idempotent_after_archiving(self):
        payload = event(8, at=NOW - timedelta(days=92))[-1]
        record = json.dumps({"MESSAGE": payload, "__CURSOR": SECRET}) + "\n"
        stream = BytesIO(record.encode() * 501)
        self.assertEqual(
            self.history.import_journalctl(stream),
            {"imported": 1, "ignored": 499, "more": True},
        )
        self.assertEqual(
            self.history.import_journalctl(stream),
            {"imported": 0, "ignored": 1, "more": False},
        )
        self.history.archive_old()
        self.assertEqual(
            self.history.import_journalctl(BytesIO(record.encode()))["imported"], 0
        )
        self.assertNotIn(SECRET.encode(), self.history.export()[0])
        with self.assertRaises(ValueError):
            self.history.import_journalctl(BytesIO(b"x" * 65537))


class GapPagingTests(unittest.TestCase):
    def test_all_pages_and_journal_identity(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.db"
            source(path)
            append(path, *(event(i, stage="probe") for i in range(1, 214)),
                   event(215, stage=SECRET))
            history = History(Path(tmp) / "index", clock=lambda: NOW)
            history.sync(path)
            pages = []
            cursor = None
            for _ in range(3):
                page = history.summary(before_gap=cursor, classify=True)
                self.assertEqual(page["gap_total"], 215)
                self.assertNotIn(SECRET, str(page))
                pages.extend(page["gaps"])
                cursor = page["next_before_gap"]
            self.assertIsNone(cursor)
            self.assertEqual([g["seq"] for g in pages], list(range(215, 0, -1)))
            self.assertEqual([g["classification"] for g in pages],
                             ["unknown", "missing"] + ["intentionally_excluded"] * 213)
            for invalid in (-1, True, 0, 2**63):
                with self.assertRaises(ValueError):
                    history.summary(before_gap=invalid)
            path.rename(path.with_suffix(".old"))
            source(path)
            append(path, event(213, stage="probe"))
            self.assertEqual(history.summary(classify=True)["gaps"][2]["classification"], "unknown")
