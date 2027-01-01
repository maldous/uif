import json
import sqlite3
import unittest
from contextlib import closing
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch
from uuid import uuid4

from test_ops_history import GENERATION, NOW, OPERATION, append, source
from test_ops_remote import CONFIG, HAS_REMOTE
from test_ops_retained_search import ISSUE, PROJECT, approved, event
from uif.ops_adapters import ReadGrants
from uif.ops_connector import backend
from uif.ops_core import Core
from uif.ops_history import History
from uif.ops_requests import canonical
from uif.ops_runtime import _remote


@unittest.skipUnless(HAS_REMOTE, "Optional Operations transports unavailable")
class RetainedGrantTests(unittest.TestCase):
    def write(self, name, value):
        path = self.root / name
        path.write_text(json.dumps(value))
        path.chmod(0o600)
        return path

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.stop = Event()
        self.now = datetime.now(UTC)
        self.revision = "a" * 40
        self.project = dict(id=PROJECT, enrolled=True, repository="maldous/uif")
        self.target = dict(repository="maldous/uif", branch="develop", revision=self.revision,
                           artifact="d" * 64, deployment="foo-" + "b" * 64)
        self.remote = CONFIG | dict(release=self.revision, port=3829)
        self.path = self.write("operations-remote.json", self.remote)
        self.pin = dict(api=1, revision="c"*40, sha256="d"*64, dependencies="e"*64)
        self.write("mcp-connector.json", self.pin)
        self.write("operations-destination.json", dict(target=self.target, observed_at=self.now.isoformat()))
        workspace = str(uuid4())
        self.sources = dict(release=self.revision, expires=(self.now + timedelta(hours=1)).isoformat(),
                            acceptance=dict(target=self.target),
                            linear=dict(workspace=workspace, grants={PROJECT: self.project}))
        self.write("sources.json", self.sources)
        self.journal = self.root / "state.db"
        source(self.journal)
        with closing(sqlite3.connect(self.journal)) as db, db:
            db.execute("create table operations(id text primary key, body text)")
            self.body = dict(id=ISSUE, op=OPERATION, owner=GENERATION, origin_project=PROJECT)
            db.execute("insert into operations values(?,?)", (ISSUE, json.dumps(self.body)))
        append(self.journal, event(1, stage="probe"), event(2, stage="probe", operation=str(uuid4())),
               event(3, stage="probe"), event(4))
        history = History(self.root / "history", clock=lambda: NOW)
        history.sync(self.journal)
        with closing(history._connect()) as db:
            identity, = db.execute("select identity from source").fetchone()
        self.core = Core(self.journal, self.revision, self.project, history, None,
                         ReadGrants(self.root, self.revision, self.project), None)
        self.grant = dict(purpose="retained-worker-stage", target=self.target, workspace=workspace,
                          principal=sha256(canonical(CONFIG).encode()).hexdigest(),
                          connector=sha256(canonical(self.pin).encode()).hexdigest(),
                          project=PROJECT, journal=identity, expires=(self.now + timedelta(minutes=1)).isoformat(),
                          items=[approved(seq, "probe") for seq in (1, 3)])
        self.host = self.port()

    def port(self, **kw):
        def create(core, options, directory, **kwargs):
            if "retained" in kwargs:
                authorize = kwargs.pop("retained")
                kwargs["retained"] = lambda: authorize(self.pin)
            return backend(core, options, **kwargs)
        with (patch("uif.ops_connector.create", side_effect=create),
              patch("uif.ops_http.serve") as serve, patch("uif.ops_runtime._failure") as failure):
            _remote(self.core, self.path, 3828, self.stop, **(dict(target=self.target) | kw))
        failure.assert_not_called()
        return serve.call_args.args[0]

    def deny(self, host=None, **args):
        with self.assertRaisesRegex(ValueError, "invalid history filter"):
            (host or self.host).read("search_logs", dict(stage="probe", **args))

    def test_owner_only_exact_stage_with_existing_wire_fields(self):
        self.deny()
        self.write("operations-retained.json", self.grant)
        self.deny(self.port(monitor_only=True))
        self.deny(self.port(target=None))
        self.deny(backend(self.core, CONFIG))
        self.assertEqual(self.host.read("search_logs", dict(stage="probe", limit=1)),
                         dict(items=[dict(seq=1, stage="probe")], next_after=1))
        self.assertEqual(self.host.read("search_logs", dict(stage="probe", after=1)),
                         dict(items=[dict(seq=3, stage="probe")], next_after=None))
        self.assertEqual(self.host.read("search_logs", dict(stage="correct")), dict(items=[], next_after=None))
        self.assertEqual(self.host.read("search_logs", dict(query="probe"))["items"], [])
        self.assertEqual(self.host.read("search_logs", dict(stage="build"))["items"][0]["seq"], 4)
        for bad in [dict(query="probe"), dict(operation=OPERATION), dict(authorized_scope={})]:
            with self.assertRaises(ValueError):
                self.host.read("search_logs", {"stage": "probe", **bad})
        (self.root / "operations-retained.json").unlink()
        self.deny(after=1)

    def test_current_permit_and_witness_required(self):
        for key, value in (("purpose", "other"), ("workspace", str(uuid4())), ("project", str(uuid4())),
                           ("principal", "f"*64), ("journal", "a"*64), ("extra", False),
                           ("expires", (self.now - timedelta(seconds=1)).isoformat()),
                           ("target", self.target | dict(deployment="foo-" + "c"*64)),
                           ("items", [[1, 1, OPERATION, str(uuid4()), "a"*64]])):
            with self.subTest(key=key):
                self.write("operations-retained.json", self.grant | {key: value})
                self.deny()
        path = self.write("operations-retained.json", self.grant)
        path.chmod(0o644)
        self.deny()
        path.chmod(0o600)
        path.write_text('{"purpose":"ambiguous",' + json.dumps(self.grant)[1:])
        self.deny()
        self.write("operations-retained.json", self.grant)
        self.write(self.path.name, self.remote | dict(email="other@example.invalid"))
        self.deny()
        self.write(self.path.name, self.remote)
        self.write("sources.json", self.sources | dict(linear={}))
        self.deny()
        self.write("sources.json", self.sources)
        self.write("operations-destination.json", dict(target=self.target,
                   observed_at=(self.now - timedelta(minutes=2)).isoformat()))
        self.deny()

    def test_mismatched_originals_and_missing_project_are_unavailable(self):
        self.write("operations-retained.json", self.grant)
        for key in ("origin_project", "op", "id", "owner"):
            for value in (None, str(uuid4())):
                with self.subTest(key=key, value=value):
                    with closing(sqlite3.connect(self.journal)) as db, db:
                        db.execute("update operations set body=?", (json.dumps(self.body | {key:value}),))
                    self.deny()

    def test_duplicate_binding_and_changed_owner_window(self):
        self.write("operations-retained.json", self.grant)
        with closing(sqlite3.connect(self.journal)) as db, db:
            ambiguous = json.dumps(self.body)[:-1] + ', "origin_project": null}'
            db.execute("update operations set body=?", (ambiguous,))
        self.deny()
        with closing(sqlite3.connect(self.journal)) as db, db:
            db.execute("update operations set body=?", (json.dumps(self.body),))
        self.write("operations-window.json", {})
        self.deny()
        (self.root / "operations-window.json").unlink()
        self.stop.set()
        self.deny()

    def test_original_row_and_loaded_connector_must_remain_bound(self):
        self.write("operations-retained.json", self.grant)
        for change in (dict(revision="f"*40), dict(api=True), dict(api=1.0)):
            self.write("mcp-connector.json", self.pin | change)
            self.deny()
        self.write("mcp-connector.json", self.pin)
        self.write(self.path.name, self.remote | dict(port=3829.0))
        self.deny()
        self.write(self.path.name, self.remote)
        for modified in (event(1, stage="implement"),
                         event(1, stage="probe", at=NOW - timedelta(seconds=1))):
            with closing(sqlite3.connect(self.journal)) as db, db:
                db.execute("update events set at=?, op=?, data=? where seq=1", modified[1:])
            self.deny()
            with self.assertRaisesRegex(ValueError, "invalid history filter"):
                self.host.read("search_logs", dict(stage="implement"))
