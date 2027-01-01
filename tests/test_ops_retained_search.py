import json
import sqlite3
from hashlib import sha256
import unittest
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from test_ops_history import GENERATION, NOW, OPERATION, SECRET, append, event as original, source
from uif.ops_history import History
from uif.ops_requests import canonical


PROJECT = str(UUID(int=13))
ISSUE = str(UUID(int=9))


def event(*args, **kwargs):
    seq, at, op, raw = original(*args, **kwargs)
    return seq, at, op, json.dumps(dict(json.loads(raw), generation=GENERATION))


def approved(seq, stage):
    return (seq, seq, OPERATION, ISSUE, sha256(canonical(event(seq, stage=stage)).encode()).hexdigest())


class RetainedSearchTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.journal = Path(temp.name) / "state.db"
        self.history = History(Path(temp.name) / "index", clock=lambda: NOW)
        source(self.journal)
        with closing(sqlite3.connect(self.journal)) as db, db:
            db.execute("create table operations(id text primary key, body text)")
            body = dict(id=ISSUE, op=OPERATION, owner=GENERATION, origin_project=PROJECT)
            db.execute("insert into operations values(?,?)", (ISSUE, json.dumps(body)))
        append(self.journal, event(1, stage="probe"), event(2, stage="probe", operation=str(UUID(int=10))),
               event(3, stage="implement"), event(4, stage="probe"), event(5))
        self.history.sync(self.journal)
        with closing(self.history._connect()) as db:
            self.identity, = db.execute("select identity from source").fetchone()
        self.scope = self.identity, PROJECT, (approved(1, "probe"), approved(3, "implement"), approved(4, "probe"))

    def lookup(self, stage="probe", **params):
        params.setdefault("authorized_scope", lambda: self.scope)
        return self.history.search_retained_stage(stage, **params)

    def test_scoped_metadata_before_matching_and_paging(self):
        before = self.history.summary(classify=True)
        first = self.lookup(limit=1)
        self.assertEqual(first, {"items": [{"marker": 1, "stage": "probe"}],
                                 "state": "observed", "next_after": 1})
        second = self.lookup(after=1, limit=1)
        self.assertEqual(second["items"], [{"marker": 4, "stage": "probe"}])
        self.assertIsNone(second["next_after"])
        self.assertEqual(self.lookup("implement")["items"], [{"marker": 3, "stage": "implement"}])
        self.assertEqual(self.lookup("checkout")["items"], [])
        # Host free space can change independently of this private index.
        after = self.history.summary(classify=True)
        for key in ("gaps", "gap_total", "latest", "incidents", "trends", "archive_stats"):
            self.assertEqual(after[key], before[key])
        self.assertEqual(self.history.search(query="probe")["items"], [])
        for value in (SECRET, OPERATION, "release", "probe OR implement"):
            with self.assertRaises(ValueError):
                self.lookup(value)

    def test_grant_revocation_and_scope_mismatch_fail_closed(self):
        denied = {"state": "unavailable", "items": [], "next_after": None}
        grants = iter([self.scope, None])
        self.assertEqual(self.lookup(authorized_scope=lambda: next(grants)), denied)
        for scope in (None, (self.identity, PROJECT, ()), ("other", PROJECT, self.scope[2]),
                      (self.identity, PROJECT, ((1, 2, OPERATION, ISSUE, "b"*64),)),
                      (self.identity, PROJECT, ((2, 2, OPERATION, ISSUE, "b"*64),)),
                      (self.identity, PROJECT, self.scope[2] * 2)):
            self.assertEqual(self.lookup(authorized_scope=lambda: scope, after=1), denied)

    def test_no_unverified_or_expired_data(self):
        self.history._clock = lambda: NOW + timedelta(days=91)
        self.assertEqual(self.lookup()["state"], "unavailable")
        self.history._clock = lambda: NOW
        with closing(sqlite3.connect(self.journal)) as db, db:
            db.execute("delete from events where seq=5")
        self.assertEqual(self.lookup()["state"], "unavailable")
        self.history.sync(self.journal)
        self.assertEqual(self.lookup()["state"], "unavailable")

    def test_legacy_epoch_and_replaced_source(self):
        with self.history._write() as db:
            db.execute("update source set epoch=1")
        self.assertEqual(self.lookup()["state"], "unavailable")
        with self.history._write() as db:
            db.execute("update source set epoch=0")
        self.journal.rename(self.journal.with_suffix(".old"))
        source(self.journal)
        with closing(sqlite3.connect(self.journal)) as db, db:
            db.execute("create table operations(id text primary key, body text)")
            body = dict(id=ISSUE, op=OPERATION, owner=GENERATION, origin_project=PROJECT)
            db.execute("insert into operations values(?,?)", (ISSUE, json.dumps(body)))
        self.assertEqual(self.lookup()["state"], "unavailable")

    def test_null_projection_anchor_denied(self):
        append(self.journal, event(6, stage="probe"))
        self.history.sync(self.journal)
        self.assertEqual(self.lookup()["state"], "unavailable")

    def test_all_retained_markers_once_and_no_out_of_scope_page(self):
        stages = ["probe", "implement", "review_checkpoint", "checkout", "qualification", "correct"]
        append(self.journal, *(event(i + 6, stage=stages[i % 6]) for i in range(352)), event(358))
        self.history.sync(self.journal)
        self.scope = self.identity, PROJECT, tuple(approved(seq, stages[(seq-6) % 6]) for seq in range(6, 358))
        found = []
        for stage in stages:
            cursor = 0
            while cursor is not None:
                page = self.lookup(stage, after=cursor, limit=7)
                self.assertEqual(page["state"], "observed")
                found.extend(row["marker"] for row in page["items"])
                cursor = page["next_after"]
        self.assertEqual(sorted(found), list(range(6, 358)))

    def test_payload_and_journal_must_identify_same_event(self):
        for key, value in (("at", (NOW - timedelta(seconds=1)).isoformat()),
                           ("operation", str(UUID(int=10))), ("at", None), ("operation", None)):
            with self.subTest(key=key, value=value):
                data = json.loads(event(1, stage="probe")[3])
                if value is None:
                    del data[key]
                else:
                    data[key] = value
                with closing(sqlite3.connect(self.journal)) as db, db:
                    db.execute("update events set data=? where seq=1", (json.dumps(data),))
                self.assertEqual(self.lookup(), {"state": "unavailable", "items": [], "next_after": None})
                markers = self.history.summary(classify=True)["gaps"]
                self.assertEqual(markers[-1]["classification"], "intentionally_excluded")
