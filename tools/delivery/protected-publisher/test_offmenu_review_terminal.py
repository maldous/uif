"""Disposable SQLite/WAL typed terminal observation tests (no effects)."""
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest

from offmenu_review_terminal import REFUSAL, canonical, fingerprint, project_terminal_snapshot

SESSION = "ses_fixture1"
IDENTIFIER = "UIF-99999"
SOURCE = "tests/web/fixture.test.mjs"
REVIEW = f"/work/.itervox/review/{IDENTIFIER}/offmenu-reviewer"
ERROR = {"type": "provider.rate-limit", "status": 429, "message": "synthetic bounded refusal"}


def tools(name, status, path):
    value = {"name": name, "type": "tool", "executed": False, "state": {"status": status, "input": {"path": path}}}
    if name == "read":
        value["state"].update(content=[], metadata={})
    else:
        value["state"]["input"]["content"] = "synthetic attempted verdict (not accepted)"
        value["state"]["error"] = dict(REFUSAL)
    return {"finish": "tool-calls", "content": [value]}


def messages():
    return [{"files": [], "text": "synthetic review only", "time": {}},
            tools("read", "completed", "/work/" + SOURCE),
            tools("write", "error", REVIEW + "/verdict.json"),
            tools("read", "completed", REVIEW),
            {"finish": "error", "error": dict(ERROR), "content": []},
            {"outcome": "failed", "error": dict(ERROR), "time": {}}]


class TerminalSnapshot(unittest.TestCase):
    def snapshot(self, mutate=lambda c: None, edit=lambda rows: None):
        parent = tempfile.TemporaryDirectory(); self.addCleanup(parent.cleanup)
        p = Path(parent.name); raw = p / "provider.db"
        c = sqlite3.connect(raw); self.addCleanup(c.close)
        c.execute("PRAGMA journal_mode=WAL"); c.execute("PRAGMA wal_autocheckpoint=0")
        c.executescript("""
        CREATE TABLE session_v2(id TEXT,directory TEXT,parent_id TEXT,fork_session_id TEXT,fork_boundary TEXT,workspace_id TEXT,time_created INTEGER,time_updated INTEGER,time_busy INTEGER,time_idle INTEGER,idle_outcome TEXT,time_suspended INTEGER,time_compacting INTEGER,time_archived INTEGER,resume_attempts INTEGER,revert TEXT,share_url TEXT);
        CREATE TABLE session_message(id TEXT,session_id TEXT,type TEXT,seq INTEGER,time_created INTEGER,time_updated INTEGER,data TEXT);
        CREATE TABLE session_part(id TEXT); CREATE TABLE event(id TEXT);
        """)
        c.execute("INSERT INTO session_v2 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (SESSION,"/work",None,None,None,None,1050,1600,1100,1650,"failed",None,None,None,0,None,None))
        rows = messages(); edit(rows)
        for i, (row, kind) in enumerate(zip(rows, ("user", "assistant", "assistant", "assistant", "assistant", "idle"))):
            start=1101+i*105 if i<5 else 1650
            c.execute("INSERT INTO session_message VALUES (?,?,?,?,?,?,?)",
                      ("part-"+str(i), SESSION, kind, [4,5,13,27,35,57][i], start, start+1, canonical(row).decode()))
        mutate(c); c.commit()
        # One stable copied pair while writer is deliberately frozen; no live
        # provider state, no shared external session or SQLite replay.
        snap=p/"snapshot";snap.mkdir(mode=0o700)
        db=snap/"opencode.db"; wal=snap/"opencode.db-wal"
        for src,dst in ((raw,db),(Path(str(raw)+"-wal"),wal)):
            fd=os.open(dst,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,"wb") as f:f.write(src.read_bytes())
        return db,wal

    def project(self, dbwal, **changes):
        kw=dict(session_id=SESSION,session_locator_sha256="a"*64,identifier=IDENTIFIER,
                source_paths=[SOURCE],started_ms=1000,finished_ms=1700)
        kw.update(changes)
        return project_terminal_snapshot(*dbwal,**kw)

    def test_exact_terminal_three_actions(self):
        proof=self.project(self.snapshot())
        self.assertEqual(proof["error_sha256"],fingerprint(ERROR))
        self.assertEqual(proof["tools"][1]["error_sha256"],fingerprint(REFUSAL))
        self.assertEqual([x["name"] for x in proof["tools"]],["read","write","read"])
        self.assertNotIn("synthetic attempted verdict",json.dumps(proof))

    def test_unqualified_terminal_tool_write_cases(self):
        def mod(case):
            def edit(r):
                tool=r[2]["content"][-1]; st=tool["state"]
                if case=='success':st["status"]="completed"
                elif case=='unknown_error':st["error"]["message"]="some other failure"
                elif case=='wrong_path':st["input"]["path"]="/work/tests/web/source.js"
                elif case=='unknown_tool':tool["name"]="bash"
                else:r[3]["content"].append(dict(tool))
            return edit
        for case in ('success','unknown_error','wrong_path','unknown_tool','extra_effect'):
            with self.subTest(case=case),self.assertRaises(ValueError):self.project(self.snapshot(edit=mod(case)))

    def test_unqualified_terminal_session_cases(self):
        for sql in ("UPDATE session_v2 SET parent_id='parent'", "UPDATE session_v2 SET resume_attempts=1",
                    "UPDATE session_v2 SET directory='/other'", "INSERT INTO event VALUES('unobserved')",
                    "INSERT INTO session_part VALUES('unobserved')", "UPDATE session_message SET session_id='other' WHERE seq=4",
                    "UPDATE session_message SET time_created=9999 WHERE seq=4"):
            with self.subTest(sql=sql),self.assertRaises(ValueError):self.project(self.snapshot(mutate=lambda c:c.execute(sql)))

    def test_terminal_error_disagreement_wrong_scope_and_time(self):
        for edit in (lambda r:r[-1]["error"].update(status=500), lambda r:r[-2].update(finish="stop"),
                     lambda r:r[1]["content"][0]["state"]["input"].update(path="/work/other")):
            with self.subTest(edit=edit),self.assertRaises(ValueError):self.project(self.snapshot(edit=edit))
        for args in (dict(session_id="ses_other"),dict(source_paths=["../outside"]),dict(finished_ms=1500)):
            with self.subTest(args=args),self.assertRaises(ValueError):self.project(self.snapshot(),**args)

    def test_snapshot_private_and_link_checks(self):
        db,wal=self.snapshot();db.chmod(0o644)
        with self.assertRaises(ValueError):self.project((db,wal))
        db.chmod(0o600);alias=db.parent/"alias";os.link(db,alias)
        with self.assertRaises(ValueError):self.project((db,wal))


if __name__ == "__main__":unittest.main()
