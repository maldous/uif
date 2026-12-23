"""Typed owner-private proof for a failed, already validated OffMenu review.

Never examines a live OpenCode database, accepts a model's verdict, or invokes
an external effect.  Inputs are a stable owner snapshot and independently
verified native identity/source/path facts; the caller retains raw custody.
"""
from __future__ import annotations

from contextlib import closing
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import sqlite3
import stat
import subprocess
import tempfile


PHASE = "offmenu-review-session-terminal-observation"
REFUSAL = {"type": "unknown", "message": "Target already exists. Use edit with a short unique match."}
MAX_DB = 64 * 1024 * 1024
MAX_MESSAGE = 8 * 1024 * 1024


def require(condition, why):
    if not condition:
        raise ValueError(why)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode()


def fingerprint(value):
    return digest(canonical(value))


def _object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate JSON member in terminal evidence")
        result[key] = value
    return result


def _json(raw):
    require(isinstance(raw, str) and 0 < len(raw.encode()) <= MAX_MESSAGE, "terminal message extent")
    value = json.loads(raw, object_pairs_hook=_object,
                       parse_constant=lambda _: (_ for _ in ()).throw(ValueError("invalid terminal JSON number")))
    require(type(value) is dict, "terminal message not object")
    return value


def _read_private(path, *, optional_empty=False):
    path = Path(path)
    require(path.is_absolute() and path.resolve() == path, "terminal snapshot path changed")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        before = os.fstat(fd)
        require(stat.S_ISREG(before.st_mode) and before.st_uid == os.geteuid() and before.st_nlink == 1
                and stat.S_IMODE(before.st_mode) == 0o600
                and (0 if optional_empty else 1) <= before.st_size <= MAX_DB,
                "terminal snapshot not private regular bounded owner file")
        with os.fdopen(fd, "rb", closefd=False) as f:
            data = f.read(MAX_DB + 1)
        after = os.fstat(fd)
        current = path.lstat()
        key = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
        require(len(data) == before.st_size and key(before) == key(after) == key(current),
                "terminal snapshot changed during read")
        return data
    finally:
        os.close(fd)


def _valid_source_paths(paths):
    require(type(paths) in (list, tuple) and len(paths) > 0 and len(set(paths)) == len(paths),
            "terminal review source paths absent")
    for p in paths:
        require(type(p) is str and PurePosixPath(p).as_posix() == p and not p.startswith("/")
                and all(x not in ("", ".", "..") for x in p.split("/")) and not p.startswith(".itervox/"),
                "terminal review source path invalid")
    return {"/work/" + p for p in paths}


def session_locator(work, claim):
    """Mirror the reviewed wrapper's exact role-specific session directory.

    Caller supplies the canonical original worktree already validated against
    its retained native route and Git source.  Never derive authority from a
    snapshot directory name or arbitrary model-provided path.
    """
    work = Path(work)
    require(work.is_absolute() and work.resolve() == work and work.is_dir()
            and work.stat().st_uid == os.geteuid()
            and claim.get("stage") == "review:offmenu-reviewer"
            and claim.get("role_profile") == "offmenu-reviewer"
            and re.fullmatch(r"run-[a-f0-9]+", claim.get("run_id", "")) is not None,
            "terminal reviewer locator original route/role differs")
    prior = work.stat()
    birth = subprocess.check_output(["/usr/bin/stat", "-c", "%w", str(work)], env={}, timeout=4).strip()
    require(birth not in (b"", b"-") and work.stat().st_ino == prior.st_ino
            and work.stat().st_dev == prior.st_dev, "terminal original worktree identity unavailable")
    raw = (f"hosted:{work}:{prior.st_ino}".encode() + birth + b"\0review\0" + claim["stage"].encode()
           + b"\0" + claim["run_id"].encode())
    return digest(raw)


def project_terminal_snapshot(db_path, wal_path, *, session_id, session_locator_sha256,
                              identifier, source_paths, started_ms, finished_ms):
    """Only exact typed terminal429 with one known ineffective verdict write.

    DB and WAL must already be exact owner-controlled, stable private captures.
    The caller authenticates locator against the reviewed launcher and original
    native role. Reads only this session; does not return message/file contents.
    """
    require(re.fullmatch(r"ses_[A-Za-z0-9]+", session_id) is not None
            and re.fullmatch(r"[a-f0-9]{64}", session_locator_sha256) is not None
            and re.fullmatch(r"UIF-[1-9][0-9]*", identifier) is not None
            and type(started_ms) is int and type(finished_ms) is int and 0 < started_ms < finished_ms,
            "terminal review identity/time window")
    source_paths = _valid_source_paths(source_paths)
    db_path, wal_path = Path(db_path), Path(wal_path)
    require(db_path.parent == wal_path.parent and db_path != wal_path, "terminal DB/WAL pair differs")
    owner = db_path.parent.lstat()
    require(db_path.parent.resolve() == db_path.parent and stat.S_ISDIR(owner.st_mode)
            and stat.S_IMODE(owner.st_mode) == 0o700 and owner.st_uid == os.geteuid(),
            "terminal snapshot directory is not owner private")
    db, wal = _read_private(db_path), _read_private(wal_path, optional_empty=True)
    # Re-read the complete pair before interpreting it. This does not establish
    # a live database capture protocol; only an already frozen owner archive.
    require(_read_private(db_path) == db and _read_private(wal_path, optional_empty=True) == wal,
            "terminal DB/WAL pair changed")
    require(db.startswith(b"SQLite format 3\x00") and len(wal) > 32,
            "terminal snapshot is not a retained DB/WAL pair")
    with tempfile.TemporaryDirectory(prefix="offmenu-review-observe-") as t:
        p = Path(t) / "observation.db"
        for out, raw in ((p, db), (Path(str(p) + "-wal"), wal)):
            fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(raw)
        # Work only on a disposable private copy; SQLite may materialize SHM.
        with closing(sqlite3.connect(p.as_uri() + "?mode=ro", uri=True)) as c:
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA query_only=ON")
            c.execute("PRAGMA trusted_schema=OFF")
            wanted = {"session_v2", "session_message", "session_part", "event"}
            tables = {r[0]: r[1] for r in c.execute("SELECT name,type FROM sqlite_master WHERE name IN ('session_v2','session_message','session_part','event')")}
            require(tables == {n: "table" for n in wanted}, "terminal snapshot schema differs")
            require(c.execute("SELECT count(*) FROM session_v2").fetchone()[0] == 1
                    and c.execute("SELECT count(*) FROM session_part").fetchone()[0] == 0
                    and c.execute("SELECT count(*) FROM event").fetchone()[0] == 0,
                    "terminal snapshot has unrelated or unprojected activity")
            s = c.execute("SELECT id,directory,parent_id,fork_session_id,fork_boundary,workspace_id,"
                          "time_created,time_updated,time_busy,time_idle,idle_outcome,time_suspended,"
                          "time_compacting,time_archived,resume_attempts,revert,share_url "
                          "FROM session_v2 WHERE id=?", (session_id,)).fetchone()
            require(s is not None and s["directory"] == "/work" and s["idle_outcome"] == "failed"
                    and s["resume_attempts"] == 0 and all(s[k] is None for k in
                        ("parent_id", "fork_session_id", "fork_boundary", "workspace_id", "time_suspended",
                         "time_compacting", "time_archived", "revert", "share_url")),
                    "terminal session not an independent failed root")
            require(all(type(s[k]) is int for k in ("time_created", "time_updated", "time_busy", "time_idle"))
                    and started_ms <= s["time_created"] <= s["time_busy"] <= s["time_updated"] <= s["time_idle"] <= finished_ms,
                    "terminal session time bound")
            require(c.execute("SELECT count(*) FROM session_message").fetchone()[0] == 6,
                    "terminal snapshot message count differs")
            rows = c.execute("SELECT id,session_id,type,seq,time_created,time_updated,data FROM session_message "
                             "WHERE session_id=? ORDER BY seq", (session_id,)).fetchall()
            require(len(rows) == 6 and [r["type"] for r in rows] == ["user", "assistant", "assistant", "assistant", "assistant", "idle"]
                    and len({r["id"] for r in rows}) == 6 and [r["seq"] for r in rows] == [4,5,13,27,35,57]
                    and all(rows[i]["seq"] < rows[i+1]["seq"] for i in range(5))
                    and all(type(r["time_created"]) is int and type(r["time_updated"]) is int
                            and s["time_busy"] <= r["time_created"] <= r["time_updated"] <= finished_ms for r in rows)
                    and all(rows[i]["time_updated"] <= rows[i+1]["time_created"] for i in range(5))
                    and rows[-1]["time_created"] == s["time_idle"], "terminal message identity/chronology differs")
            messages = [_json(r["data"]) for r in rows]
            user, terminal, idle = messages[0], messages[-2], messages[-1]
            require(isinstance(user.get("text"), str) and bool(user["text"]) and user.get("files") == []
                    and set(user) == {"text", "files", "time"}, "unqualified terminal review input")
            error = terminal.get("error")
            require(terminal.get("finish") == "error" and terminal.get("content") == []
                    and type(error) is dict and error.get("type") == "provider.rate-limit" and type(error.get("status")) is int
                    and error["status"] == 429 and idle.get("outcome") == "failed" and idle.get("error") == error
                    and set(idle) == {"error", "outcome", "time"}, "terminal provider rate-limit not independently observed")
            review_dir = "/work/.itervox/review/" + identifier + "/offmenu-reviewer"
            tools = []
            for i, (name, status, allowed) in enumerate((("read", "completed", source_paths),
                    ("write", "error", {review_dir + "/verdict.json"}), ("read", "completed", {review_dir})), 1):
                msg = messages[i]
                content = msg.get("content")
                require(msg.get("finish") == "tool-calls" and type(content) is list and all(type(x) is dict for x in content)
                        and [x.get("type") for x in content] in ((["tool"], ["reasoning", "tool"]) if i == 2 else (["tool"],)),
                        "unexpected model activity before terminal failure")
                tool = content[-1]
                st = tool.get("state")
                require(tool.get("name") == name and tool.get("executed") is False and type(st) is dict
                        and st.get("status") == status and type(st.get("input")) is dict,
                        "terminal tool identity/outcome differs")
                inp = st["input"]
                require(inp.get("path") in allowed, "terminal reviewer tool path outside exact source/role")
                if name == "read":
                    require(set(inp) == {"path"} and set(st) == {"content", "input", "metadata", "status"},
                            "terminal read tool has additional unprojected input or result")
                else:
                    require(set(inp) == {"path", "content"} and type(inp["content"]) is str and bool(inp["content"])
                            and set(st) == {"error", "input", "status"} and st["error"] == REFUSAL,
                            "terminal verdict write was not exact existing-file refusal")
                row = {"seq": rows[i]["seq"], "name": name, "status": status, "path": inp["path"],
                       "input_sha256": fingerprint(inp), "state_sha256": fingerprint(st)}
                if name == "write":
                    row["error_sha256"] = fingerprint(st["error"])
                tools.append(row)
            return {"version": 1, "phase": PHASE, "session_id": session_id,
                    "session_locator_sha256": session_locator_sha256, "db_sha256": digest(db), "wal_sha256": digest(wal),
                    "directory": "/work", "resume_attempts": 0, "idle_outcome": "failed",
                    "time_busy": s["time_busy"], "time_idle": s["time_idle"],
                    "user_message_sha256": fingerprint(user), "assistant_terminal_sha256": fingerprint(terminal),
                    "idle_message_sha256": fingerprint(idle), "error_type": "provider.rate-limit", "error_status": 429,
                    "error_sha256": fingerprint(error), "tools": tools}
