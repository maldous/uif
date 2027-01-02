"""Deterministic journal-only handover and inverse fixtures."""

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

from uif import writer_handover as writer
from uif.engine import Hold, Journal, digest


def uid(value):
    return str(UUID(int=value))


TIME = "2026-01-01T00:00:00+00:00"
RELEASE = {"commit": "a" * 40, "tree": "b" * 40, "uif.pyz": "c" * 64}
AUTH = {"stopped": True, "window_absent": True, "approval_sha256": "d" * 64}


class WriterHandoverTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        selectors = {"workspace_id": uid(1), "team_id": uid(2), "project_id": uid(3), "viewer_id": uid(4)}
        self.previous = {
            "selectors": selectors,
            "binding": {**selectors, "creator_ids": [uid(4)]},
            "publisher": {"repository": "example/project"},
            "exclusive_custody": True,
            "intake_enabled": True,
            "startup_fence": True,
            "service_release": False,
        }
        self.current = deepcopy(self.previous)
        self.current["selectors"]["viewer_id"] = self.current["binding"]["viewer_id"] = uid(5)
        self.journal = Journal(self.root, self.previous, bootstrap=True)
        self.addCleanup(lambda: self.journal.close())
        (self.root / "owner.lock").chmod(0o600)
        self.journal.activate({"server_time": TIME, "cursor": TIME, "existing_ids": [uid(7)]})
        self.held = {
            "id": uid(8),
            "op": uid(9),
            "created": TIME,
            "stage": "new",
            "attempt": 0,
            "effects": {},
            "error": "Hold",
            "retry_at": 100,
            "failures": 1,
        }
        self.done = {
            "id": uid(10),
            "op": uid(11),
            "created": TIME,
            "stage": "done",
            "attempt": 1,
            "owner": self.journal.generation,
            "effects": {
                "evidence": {"observed": TIME, "author": uid(4)},
                "done_write": {"observed": TIME, "actor": uid(4)},
            },
        }
        with self.journal.db as db:
            for op in (self.held, self.done):
                db.execute(
                    "insert into operations values(?,?,?)", (op["id"], op["stage"], json.dumps(op, indent=2))
                )
            db.execute("insert into builds values(?,?,?,?)", (self.done["op"], 1, "fixture", "{ }"))
            db.execute("create table portfolio_scan (singleton integer primary key, body text)")
            db.execute("insert into portfolio_scan values(1,'{ }')")
        with redirect_stdout(StringIO()):
            self.journal.event(self.done, stage="done", outcome="confirmed")
        self.db = self.journal.db
        self.plan = self.snapshot()

    def snapshot(self, previous=None, current=None):
        return writer.snapshot(
            self.db, previous or self.previous, current or self.current, handover_id=uid(6), release=RELEASE
        )

    def rows(self, table):
        return self.db.execute(f"select * from {table} order by rowid").fetchall()

    def transfer(self, **changes):
        return writer.transfer(self.journal, self.previous, self.current, plan=self.plan, **(AUTH | changes))

    def inverse(self, receipt, startup=None, **changes):
        return writer.inverse(
            self.journal,
            self.previous,
            self.current,
            plan=self.plan,
            transfer_receipt=receipt,
            startup=startup,
            **(AUTH | changes),
        )

    def readback(self, receipt, startup=None, **changes):
        return writer.inverse_readback(
            self.journal,
            self.previous,
            self.current,
            plan=self.plan,
            transfer_receipt=receipt,
            startup=startup,
            **(AUTH | changes),
        )

    def reopen(self, config):
        self.journal.close()
        self.journal = Journal(self.root, config)
        self.db = self.journal.db

    def startup(self, **changes):
        data = {
            "stage": "startup",
            "outcome": "running",
            "admission": "fenced",
            "source": RELEASE,
            "pid": 123,
            "invocation": "e" * 32,
        }
        with redirect_stdout(StringIO()):
            self.journal.event({}, **(data | changes))
        return writer.startup_witness(self.db, self.rows("events")[-1][0], "e" * 32)

    def test_forward_is_exact_and_idempotent_under_new_settings(self):
        tables = ("operations", "excluded", "builds", "portfolio_scan", "events")
        original = {table: self.rows(table) for table in tables}
        before = self.rows("activation")[0]
        self.assertEqual(self.plan, self.snapshot())
        with closing(sqlite3.connect(":memory:")) as copy:
            self.db.backup(copy)
            self.assertEqual(
                self.plan,
                writer.snapshot(copy, self.previous, self.current, handover_id=uid(6), release=RELEASE),
            )
        result = self.transfer()
        self.assertEqual(self.rows("activation"), [(digest(self.current), *before[1:])])
        for table in tables[:-1]:
            self.assertEqual(self.rows(table), original[table])
        self.assertEqual(self.rows("events")[:-1], original["events"])
        recorded = json.loads(self.rows("events")[-1][3])
        self.assertEqual((recorded["previous_writer"], recorded["current_writer"]), (uid(4), uid(5)))
        self.assertEqual(recorded["approval_sha256"], AUTH["approval_sha256"])
        self.reopen(self.current)
        self.assertEqual(self.transfer(), result)
        with self.assertRaises(Hold):
            self.transfer(approval_sha256="f" * 64)
        self.assertEqual(len(self.rows("events")), 2)
        with self.db:
            self.db.execute("update events set data=data||' ' where seq=?", (result["seq"],))
        with self.assertRaises(Hold):
            self.transfer()

    def fill_to(self, tip):
        with self.db:
            self.db.executemany(
                "insert into events(at,op,data) values(?,null,?)",
                [(TIME, json.dumps({"stage": "poll", "outcome": "success"}))] * (tip - 1),
            )

    def test_last_supported_tip_preserves_originals_through_inverse_and_closed_restart(self):
        self.fill_to(9996)
        originals = self.rows("events")
        self.plan = self.snapshot()
        self.assertEqual(self.plan["event_tip"], 9996)
        receipt = self.transfer()
        proof = self.startup()
        self.reopen(self.current)
        self.inverse(receipt, proof, approval_sha256="f" * 64)
        self.reopen(self.previous)
        with redirect_stdout(StringIO()):
            self.journal.event({}, stage="startup", outcome="running", admission="fenced",
                               source=RELEASE, pid=124, invocation="f" * 32)
        events = self.rows("events")
        self.assertEqual(events[:9996], originals)
        self.assertEqual([row[0] for row in events[9996:]], [9997, 9998, 9999, 10000])
        self.assertEqual(self.rows("activation")[0][0], digest(self.previous))

        # A full rolling window is no longer the original event prefix.
        with redirect_stdout(StringIO()):
            self.journal.event({}, stage="poll", outcome="success")
        retained = self.rows("events")
        self.assertEqual((retained[0][0], retained[-1][0], len(retained)), (2, 10001, 10000))
        with self.assertRaises(Hold):
            self.snapshot()
        self.assertEqual(self.rows("events"), retained)

    def test_unreserved_inverse_space_or_incomplete_prefix_blocks_handover_before_write(self):
        self.fill_to(9996)
        self.plan = self.snapshot()
        originals = self.rows("events")
        for missing in (None, 1, 4400):
            with self.subTest(missing=missing):
                with self.db:
                    if missing is None:
                        self.db.execute("insert into events(at,op,data) values(?,null,'{}')", (TIME,))
                    else:
                        self.db.execute("delete from events where seq=?", (missing,))
                before = self.rows("events")
                activation = self.rows("activation")
                with self.assertRaises(Hold):
                    self.snapshot()
                with self.assertRaises(Hold):
                    self.transfer()
                self.assertEqual(self.rows("events"), before)
                self.assertEqual(self.rows("activation"), activation)
                with self.db:
                    if missing is None:
                        self.db.execute("delete from events where seq=9997")
                    else:
                        self.db.execute("insert into events values(?,?,?,?)", originals[missing - 1])

    def test_scope_changes_and_creator_collision_hold(self):
        for path in (
            ("publisher", "repository"),
            ("binding", "workspace_id"),
            ("binding", "creator_ids"),
            ("selectors", "project_id"),
        ):
            current = deepcopy(self.current)
            current[path[0]][path[1]] = uid(90)
            with self.subTest(path=path), self.assertRaises(Hold):
                self.snapshot(current=current)
        for candidate in (uid(4), uid(12)):
            old, new = deepcopy(self.previous), deepcopy(self.current)
            old["binding"]["creator_ids"] = new["binding"]["creator_ids"] = [uid(4), uid(12)]
            new["selectors"]["viewer_id"] = new["binding"]["viewer_id"] = candidate
            with self.subTest(candidate=candidate), self.assertRaises(Hold):
                self.snapshot(old, new)

    def test_stopped_authority_and_stale_preimage_are_required(self):
        for args in ({"stopped": False}, {"window_absent": False}, {"approval_sha256": None}):
            before = self.db.total_changes
            with self.subTest(args=args), self.assertRaises(Hold):
                self.transfer(**args)
            self.assertEqual(self.db.total_changes, before)
        with self.db:
            self.db.execute(
                "update operations set body=? where id=?",
                (json.dumps(self.held | {"retry_at": 200}), self.held["id"]),
            )
        before = self.db.total_changes
        with self.assertRaises(Hold):
            self.transfer()
        self.assertEqual(self.db.total_changes, before)

    def test_split_configuration_fails_and_both_transaction_cut_points_restore_preimage(self):
        append = writer._append
        original = self.rows("activation"), self.rows("events"), self.rows("operations")
        for after_event in (False, True):

            def fail(db, at, event, *, after_event=after_event):
                if after_event:
                    append(db, at, event)
                raise sqlite3.OperationalError("fixture before commit")

            with self.subTest(after_event=after_event), patch.object(writer, "_append", fail):
                with self.assertRaises(sqlite3.OperationalError):
                    self.transfer()
                self.assertEqual(
                    (self.rows("activation"), self.rows("events"), self.rows("operations")), original
                )
                self.assertEqual(self.journal.key, digest(self.previous))
        # Enough storage for the committed handover does not authorize a
        # mismatched configuration on either side of the transition.
        self.journal.close()
        with self.assertRaises(Hold):
            Journal(self.root, self.current)
        self.journal = Journal(self.root, self.previous)
        self.db = self.journal.db
        self.transfer()
        self.journal.close()
        with self.assertRaises(Hold):
            Journal(self.root, self.previous)
        self.journal = Journal(self.root, self.current)
        self.db = self.journal.db

    def test_activity_or_ambiguous_originals_refuse_the_narrow_path(self):
        cases = [
            self.held | {"attempt": 1},
            self.held | {"admission": {}},
            self.held | {"inference_pending": {}},
            self.held | {"owner": self.journal.generation},
            self.held | {"stage": "build"},
            self.done | {"effects": self.done["effects"] | {"merge": {"prepared": True}}},
            self.done | {"effects": self.done["effects"] | {"merge": {"submission_boundary": TIME}}},
            self.done | {"rollout": {}},
        ]
        for op in cases:
            with self.subTest(op=op), self.db:
                old = self.held if op["id"] == self.held["id"] else self.done
                self.db.execute("savepoint activity")
                self.db.execute(
                    "update operations set state=?,body=? where id=?", (op["stage"], json.dumps(op), op["id"])
                )
                with self.assertRaises(Hold):
                    self.snapshot()
                self.db.execute("rollback to activity")
                self.db.execute("release activity")
                self.assertEqual(
                    self.db.execute("select state from operations where id=?", (old["id"],)).fetchone(),
                    (old["stage"],),
                )
        # Legacy intents must be checked even when the operation body has no
        # modern inference_pending field.
        event = {
            "stage": "implement",
            "outcome": "inference_intent",
            "generation": self.journal.generation,
            "issue": self.done["id"],
            "operation": self.done["op"],
            "attempt": 1,
            "model": "fixture/model:free",
            "endpoint": "fixture",
            "request_id": "1" * 32,
            "request_id_source": "local",
        }
        with self.db:
            self.db.execute(
                "insert into events(at,op,data) values(?,?,?)", (TIME, self.done["op"], json.dumps(event))
            )
        with self.assertRaises(Hold):
            self.snapshot()

        event["generation_digest"] = "b" * 64
        with self.db:
            claims = {"b" * 64: ["1" * 32, "a" * 64]}
            self.db.execute("update operations set body=json_set(body,'$.receipt_claims',json(?)) where id=?",
                            (json.dumps(claims), self.done["id"]))
        for outcome in (dict(outcome="inference_uncertain", lookup_digest="a" * 64),
                        dict(outcome="usage_verified", cost=0, receipt="a" * 64)):
            with self.db:
                self.db.execute("insert into events(at,op,data) values(?,?,?)",
                                (TIME, self.done["op"], json.dumps(event | outcome)))
        self.plan = self.snapshot()
        receipt = self.transfer()
        self.reopen(self.current)
        restored = self.inverse(receipt, None, approval_sha256="f" * 64)
        self.assertEqual(restored["configuration"], digest(self.previous))

    def test_inverse_before_any_startup_and_after_exact_closed_startup(self):
        for starts in (False, True):
            with self.subTest(starts=starts):
                if starts:
                    self.plan = self.snapshot()
                generation = self.journal.generation
                receipt = self.transfer()
                proof = self.startup() if starts else None
                self.reopen(self.current)
                restored = self.inverse(receipt, proof, approval_sha256="f" * 64)
                self.assertEqual(restored["configuration"], digest(self.previous))
                self.assertEqual(self.journal.generation, generation)
                self.assertEqual(json.loads(self.rows("events")[-1][3])["closed_startup"], proof)
                self.reopen(self.previous)

    def test_inverse_rejects_wrong_evidence_or_successor_drift_without_writes(self):
        receipt = self.transfer()
        startup = self.startup()
        for wrong_receipt, wrong_startup in (
            (receipt | {"sha256": "f" * 64}, startup),
            (receipt, startup | {"sha256": "f" * 64}),
            (receipt, startup | {"invocation": "f" * 32}),
            (receipt, None),
        ):
            before = self.db.total_changes
            with self.assertRaises(Hold):
                self.inverse(wrong_receipt, wrong_startup)
            self.assertEqual(self.db.total_changes, before)
        changes = [
            ("update activation set scans=scans+1", ()),
            ("update activation set cursor=?", ("2026-01-01T00:00:01+00:00",)),
            ("update operations set body=json_set(body,'$.retry_at',101) where id=?", (self.held["id"],)),
            ("update portfolio_scan set body='{}'", ()),
            ("update events set data=json_set(data,'$.outcome','changed') where seq=1", ()),
            (
                "update events set data=json_set(data,'$.source.commit',?) where seq=?",
                ("f" * 40, startup["seq"]),
            ),
            ("insert into events(at,op,data) values(?,null,'{}')", (TIME,)),
        ]
        with closing(sqlite3.connect(":memory:")) as saved:
            self.db.backup(saved)
            for statement, params in changes:
                with self.subTest(statement=statement):
                    with self.db:
                        self.db.execute(statement, params)
                    before = self.db.total_changes
                    with self.assertRaises(Hold):
                        self.inverse(receipt, startup)
                    self.assertEqual(self.db.total_changes, before)
                    self.assertEqual(self.rows("activation")[0][0], digest(self.current))
                    saved.backup(self.db)

    def test_inverse_requires_same_inode_and_rejects_a_running_unfenced_successor(self):
        receipt = self.transfer()
        startup = self.startup(admission="ordinary")
        with self.assertRaises(Hold):
            self.inverse(receipt, startup)
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = root / "state.db"
        path.touch(mode=0o600)
        with closing(sqlite3.connect(path)) as copied:
            self.db.backup(copied)
        second = Journal(root, self.current)
        self.addCleanup(second.close)
        with self.assertRaises(Hold):
            writer.inverse(
                second,
                self.previous,
                self.current,
                plan=self.plan,
                transfer_receipt=receipt,
                startup=startup,
                **AUTH,
            )

    def test_inverse_rejects_a_fenced_startup_from_a_different_artifact(self):
        receipt = self.transfer()
        startup = self.startup(source=RELEASE | {"uif.pyz": "f" * 64})
        before = self.db.total_changes
        with self.assertRaises(Hold):
            self.inverse(receipt, startup)
        self.assertEqual(self.db.total_changes, before)

    def test_inverse_readback_after_lost_result_is_read_only(self):
        for starts in (False, True):
            with self.subTest(starts=starts):
                self.plan = self.snapshot()
                forward = self.transfer()
                startup = self.startup() if starts else None
                approval = {"approval_sha256": "f" * 64}
                restored = self.inverse(forward, startup, **approval)
                self.reopen(self.previous)
                tables = ("activation", "operations", "builds", "excluded", "events", "portfolio_scan")
                before = [self.rows(table) for table in tables]
                changes = self.db.total_changes
                trace = []
                self.db.set_trace_callback(trace.append)
                try:
                    for _ in range(2):
                        self.assertEqual(self.readback(forward, startup, **approval), restored)
                finally:
                    self.db.set_trace_callback(None)
                self.assertTrue(trace)
                self.assertTrue(
                    all(sql.split()[0].lower() in {"begin", "select", "pragma", "commit"} for sql in trace),
                    trace,
                )
                self.assertEqual(self.db.total_changes, changes)
                self.assertEqual([self.rows(table) for table in tables], before)
                self.assertEqual(self.journal.generation, self.plan["generation"])
                self.assertEqual(self.journal.key, self.plan["previous"])

    def test_inverse_readback_holds_mismatched_inputs_and_drift(self):
        with self.assertRaises(Hold):
            self.readback({})
        forward = self.transfer()
        startup = self.startup()
        with self.assertRaises(Hold):
            self.readback(forward, startup)
        inverse = self.inverse(forward, startup)
        self.reopen(self.previous)
        for receipt, closed, args in (
            (forward | {"sha256": "f" * 64}, startup, {}),
            (forward, startup | {"invocation": "f" * 32}, {}),
            (forward, None, {}),
            (forward, startup, {"approval_sha256": "f" * 64}),
            (forward, startup, {"stopped": False}),
            (forward, startup, {"window_absent": False}),
        ):
            with self.subTest(receipt=receipt, closed=closed, args=args), self.assertRaises(Hold):
                self.readback(receipt, closed, **args)
        drifts = [
            ("update activation set key=?", (self.plan["current"],)),
            ("update activation set scans=scans+1", ()),
            ("update operations set body=body||' ' where id=?", (self.held["id"],)),
            ("update events set data=data||' ' where seq=?", (1,)),
            ("update events set data=data||' ' where seq=?", (forward["seq"],)),
            ("update events set data=data||' ' where seq=?", (startup["seq"],)),
            ("update events set data=data||' ' where seq=?", (inverse["seq"],)),
            ("insert into events(at,op,data) select at,op,data from events where seq=?", (inverse["seq"],)),
        ]
        with closing(sqlite3.connect(":memory:")) as saved:
            self.db.backup(saved)
            for statement, params in drifts:
                with self.subTest(statement=statement, params=params):
                    with self.db:
                        self.db.execute(statement, params)
                    before = self.db.total_changes
                    with self.assertRaises(Hold):
                        self.readback(forward, startup)
                    self.assertEqual(self.db.total_changes, before)
                    saved.backup(self.db)
        self.assertEqual(self.readback(forward, startup), inverse)
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = root / "state.db"
        path.touch(mode=0o600)
        with closing(sqlite3.connect(path)) as copied:
            self.db.backup(copied)
        second = Journal(root, self.previous)
        self.addCleanup(second.close)
        (root / "owner.lock").chmod(0o600)
        with self.assertRaises(Hold):
            writer.inverse_readback(
                second,
                self.previous,
                self.current,
                plan=self.plan,
                transfer_receipt=forward,
                startup=startup,
                **AUTH,
            )
