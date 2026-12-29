"""A single owner advances immutable Linear operations through verified effects."""

from dataclasses import asdict
from datetime import datetime, UTC
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import time
from uuid import UUID, uuid4

from .publisher import (
    Publication,
    ReviewEvidence,
    PublicationPending,
    PublicationBlocked,
    PublicationUnavailable,
)
from .tracker import LinearError, LinearUncertain, LinearRateLimited


class Hold(RuntimeError):
    """An authority, scope or destination condition is not satisfied."""


class Uncertain(Hold):
    """A submission is possible. Read back the original until confirmed."""


def stamp():
    return datetime.now(UTC).isoformat()


def digest(data):
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def require(condition):
    if not condition:
        raise Hold("unconfirmed prerequisite")


def moment(value):
    date = datetime.fromisoformat(value)
    require(date.tzinfo is not None)
    return date


def private(path):
    st = path.lstat()
    require(
        not path.is_symlink() and st.st_uid == os.getuid() and not st.st_mode & 0o077
    )


class Journal:
    def __init__(self, root, config, *, bootstrap=False):
        self.root = Path(root)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        private(self.root)
        self.lock = open(self.root / "owner.lock", "ab")
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            db = self.root / "state.db"
            if bootstrap:
                db.touch(mode=0o600, exist_ok=False)
            private(db)
            self.db = sqlite3.connect(db.as_uri() + "?mode=rw", uri=True)
            self.db.execute("pragma synchronous=FULL")
            self.key = digest(config)
            if bootstrap:
                self.db.executescript("""
                    create table activation(key text primary key, generation text, cutoff text,
                      cursor text, last_sync text, scans integer);
                    create table excluded(id text primary key);
                    create table operations(id text primary key, state text, body text);
                    create table events(seq integer primary key, at text, op text, data text);
                """)
            else:
                a = self.db.execute("select key,generation from activation").fetchall()
                require(len(a) == 1 and a[0][0] == self.key)
                self.generation = a[0][1]
        except BaseException:
            self.close()
            raise

    def close(self):
        if hasattr(self, "db"):
            self.db.close()
        self.lock.close()

    def activate(self, snapshot):
        cutoff = snapshot["server_time"]
        require(moment(cutoff) == moment(snapshot["cursor"]))
        ids = [(str(UUID(i)),) for i in snapshot["existing_ids"]]
        self.generation = str(uuid4())
        with self.db:
            require(not self.db.execute("select 1 from activation").fetchone())
            self.db.executemany("insert into excluded values(?)", ids)
            self.db.execute(
                "insert into activation values(?,?,?,?,?,0)",
                (self.key, self.generation, cutoff, cutoff, None),
            )

    def event(self, op, **fields):
        event = dict(
            at=stamp(),
            generation=self.generation,
            operation=op.get("op"),
            issue=op.get("id"),
            attempt=op.get("attempt"),
            **fields,
        )
        with self.db:
            self.db.execute(
                "insert into events(at,op,data) values(?,?,?)",
                (event["at"], event["operation"], json.dumps(event)),
            )
            self.db.execute(
                "delete from events where seq <= (select max(seq)-10000 from events)"
            )
        print(json.dumps(event), flush=True)

    def save(self, op):
        with self.db:
            self.db.execute(
                "update operations set state=?,body=? where id=?",
                (op["stage"], json.dumps(op), op["id"]),
            )

    def scan(self, client, binding):
        cutoff, cursor, scans = self.db.execute(
            "select cutoff,cursor,scans from activation"
        ).fetchone()
        through = client.server_time(binding)
        require(moment(through) >= moment(cursor))
        # Full reconciliation repairs late visibility. The regular scan overlaps
        # one minute to tolerate reordering across pages and API replicas.
        start = (
            cutoff
            if scans % 30 == 0
            else datetime.fromtimestamp(
                max(moment(cutoff).timestamp(), moment(cursor).timestamp() - 60), UTC
            ).isoformat()
        )
        issues = client.list_created(binding, start, through)
        with self.db:
            for issue in issues:
                uid = str(UUID(issue["id"]))
                if (
                    uid != issue["id"]
                    or issue["team_id"] != binding["team_id"]
                    or not moment(cutoff)
                    < moment(issue["created_at"])
                    <= moment(through)
                    or self.db.execute(
                        "select 1 from excluded where id=?", (uid,)
                    ).fetchone()
                ):
                    continue
                op = dict(
                    id=uid,
                    op=str(uuid4()),
                    created=issue["created_at"],
                    stage="new",
                    attempt=0,
                    effects={},
                )
                self.db.execute(
                    "insert or ignore into operations values(?,?,?)",
                    (uid, "new", json.dumps(op)),
                )
            self.db.execute(
                "update activation set cursor=?,last_sync=?,scans=scans+1",
                (through, stamp()),
            )

    def active(self):
        return [
            json.loads(row[0])
            for row in self.db.execute(
                "select body from operations where state not in ('done','excluded','canceled') order by rowid"
            )
        ]


def classify(issue, config):
    binding = config["binding"]
    require(
        issue["native_creation"] is True
        and issue["creator_id"] in binding["creator_ids"]
    )
    require(issue["team_id"] == binding["team_id"] and not issue["archived"])
    require(issue["assignee_id"] is None and issue["delegate_id"] is None)
    require(not issue["parent_id"] and not issue["blocked_by"])
    text = issue["title"] + "\n" + (issue["description"] or "")
    require(len(text.split()) >= 3 and len(text.encode()) <= 16384)
    require(
        not re.fullmatch(
            r"(please\s+)?(fix|change|update|do|review|improve)\s+(it|this|that|something)[.!?\s]*",
            text,
            re.I,
        )
    )
    require(
        not any(
            x.casefold() in {label.casefold() for label in issue["labels"]}
            for x in config["hold_labels"]
        )
    )
    require(
        not re.search(
            r"\b(on hold|do not (?:start|publish|execute)|paused|embargo|"
            r"private|confidential|credentials?|secrets?|production|"
            r"do not merge|no automation|lean|proof programme)\b",
            text,
            re.I,
        )
    )

    def matches(terms):
        return any(
            re.search(r"(?<!\w)" + re.escape(t) + r"(?!\w)", text, re.I) for t in terms
        )

    require(not matches(config["other_scopes"]))
    require(
        issue["project_id"] == binding["project_id"]
        or (issue["project_id"] is None and matches(config["scope_terms"]))
    )
    for repo in re.findall(
        r"(?:github\.com/|repository:\s*)([\w.-]+/[\w.-]+)", text, re.I
    ):
        require(repo.removesuffix(".git") == config["publisher"]["repository"])
    return text


class Engine:
    def __init__(self, journal, config, tracker, publisher, build, destination):
        self.j = journal
        require(journal.key == digest(config))
        self.config = config
        self.b = config["binding"]
        self.tracker = tracker
        self.pub = publisher
        self.build = build
        self.destination = destination

    def advance(self, op, stage, **updates):
        op.update(stage=stage, failures=0, retry_at=0, **updates)
        op.pop("error", None)
        self.j.save(op)
        self.j.event(op, stage=stage, outcome="confirmed", candidate=op.get("target"))

    def effect(self, op, name, read, write):
        """Reconcile first. Only the same atomic GitHub merge is replayable."""
        existing = op["effects"].get(name)
        if not existing:
            require(not read())
            op["effects"][name] = {"id": str(uuid4()), "intent": stamp()}
            self.j.save(op)
            try:
                write()
            except LinearUncertain:
                raise
            except (
                PublicationBlocked,
                PublicationPending,
                PublicationUnavailable,
                LinearError,
            ):
                # These adapter exceptions guarantee failure BEFORE submission.
                del op["effects"][name]
                self.j.save(op)
                raise
        receipt = read()
        if existing and name == "merge" and not receipt:
            # Conditional PUT targets one original PR and SHA. The same PR
            # cannot merge twice. No replacement PR, head or intent is created.
            write()
            receipt = read()
        if not receipt:
            raise Uncertain(name)
        op["effects"][name]["observed"] = stamp()
        return receipt

    def step(self, op):
        t, b, p = self.tracker, self.b, self.pub
        uid, stage = op["id"], op["stage"]

        def read():
            return t.get_issue(b, uid)

        issue = read()
        require(issue["id"] == uid and issue["created_at"] == op["created"])
        states = b["states"]
        state = next((k for k, v in states.items() if v == issue["state_id"]), None)
        if state in ("canceled", "duplicate") or issue["archived"] or op.get("stopped"):
            op["stopped"] = True
            self.j.save(op)
            if stage in op["effects"] and not op["effects"][stage].get("observed"):
                if stage == "merge":
                    receipt = p.lookup_merge(Publication(**op["target"]), op["pr"])
                    if receipt:
                        op["merged"] = asdict(receipt)
                elif stage == "pr":
                    receipt = p.lookup_pr(Publication(**op["target"]))
                    if receipt:
                        op.update(pr=receipt.number, url=receipt.url)
                elif stage == "push":
                    receipt = (
                        p.lookup_branch(Publication(**op["target"]))
                        == op["target"]["candidate_sha"]
                    )
                elif stage == "evidence":
                    receipt = t.find_comment(b, uid, op["body"]) == op["comment"]
                elif stage == "associate":
                    receipt = issue["project_id"] == b["project_id"]
                else:
                    receipt = False
                if not receipt:
                    raise Uncertain("canceled during submission")
                op["effects"][stage]["observed"] = stamp()
            # Never infer that a previously submitted publication was canceled.
            if op["effects"]:
                self.j.event(
                    op,
                    stage=stage,
                    outcome="stopped_reconcile_original",
                    effects=op["effects"],
                )
            return self.advance(op, "canceled")
        if stage == "new" and issue["project_id"] not in (None, b["project_id"]):
            return self.advance(op, "excluded")
        text = classify(issue, self.config)
        signature = digest(
            [uid, issue["creator_id"], issue["created_at"], text, issue["labels"]]
        )
        if stage == "new":
            require(state in ("triage", "backlog", "todo"))
            return self.advance(
                op,
                "associate" if issue["project_id"] is None else "started",
                scope=signature,
                owner=self.j.generation,
                comment=str(uuid4()),
            )
        require(op["scope"] == signature and op["owner"] == self.j.generation)
        if stage == "associate":
            require(state in ("triage", "backlog", "todo"))
            self.effect(
                op,
                stage,
                lambda: read()["project_id"] == b["project_id"],
                lambda: t.set_project(b, uid, expected=issue),
            )
            return self.advance(op, "started")
        require(issue["project_id"] == b["project_id"])
        if stage in ("started", "review", "done_write"):
            role, following = {
                "started": ("started", "build"),
                "review": ("review", "push"),
                "done_write": ("done", "done"),
            }[stage]
            if stage == "done_write":
                self.verify(op, text)
                require(t.find_comment(b, uid, op["body"]) == op["comment"])
            self.effect(
                op,
                stage,
                lambda: read()["state_id"] == states[role],
                lambda: t.set_state(b, uid, role, expected=issue),
            )
            return self.advance(op, following)
        if stage == "build":
            require(state == ("review" if op.get("rebuild") else "started"))
            op["attempt"] += 1
            self.j.save(op)
            result = self.build(op, text)
            return self.advance(
                op, "push" if op.pop("rebuild", False) else "review", **result
            )
        require(state == "review")
        target = Publication(**op["target"])
        if stage == "push":
            if "paths" in op:
                require(
                    op["contract"] == "source"
                    or (
                        op["contract"] == "service"
                        and self.config.get("service_release") is True
                    )
                )
            if stage not in op["effects"] and hasattr(p, "base_tip"):
                if p.base_tip(target.repository, target.base_branch) != target.base_sha:
                    require(p.lookup_branch(target) is None)
                    op.setdefault("superseded", []).append(op["target"])
                    return self.advance(op, "build", rebuild=True)

            def branch():
                sha = p.lookup_branch(target)
                require(sha is None or sha == target.candidate_sha)
                return sha

            self.effect(
                op, stage, branch, lambda: p.push_branch(target, Path(op["checkout"]))
            )
            return self.advance(op, "pr")
        if stage == "pr":
            body = (
                "Part of " + issue["url"] + "\n\nTested tree " + target.candidate_tree
            )
            pr = self.effect(
                op,
                stage,
                lambda: p.lookup_pr(target),
                lambda: p.create_pr(target, "Implement " + issue["identifier"], body),
            )
            return self.advance(op, "merge", pr=pr.number, url=pr.url)
        if stage == "merge":
            review = ReviewEvidence(
                target.candidate_sha, target.base_sha, op["reviewer"], ()
            )
            if stage not in op["effects"] or not p.lookup_merge(target, op["pr"]):
                op["checks"] = p.preflight(target, op["pr"], review)
                require(read() == issue)
            merged = self.effect(
                op,
                stage,
                lambda: p.lookup_merge(target, op["pr"]),
                lambda: p.merge_pr(target, op["pr"], review),
            )
            return self.advance(op, "destination", merged=asdict(merged))
        self.verify(op, text)
        if stage == "destination":
            body = (
                f"Accepted {op['url']}\n\nMerge {op['merged']['merge_sha']}\n\n"
                f"Verified tree {target.candidate_tree}\n\nOperation {op['op']}\n\n"
                f"Destination {op['proof']['kind']} with receipt {digest(op['proof'])}"
            )
            return self.advance(op, "evidence", body=body)
        require(stage == "evidence")
        observed = self.effect(
            op,
            stage,
            lambda: t.find_comment(b, uid, op["body"]),
            lambda: t.add_comment(
                b, uid, op["body"], expected=issue, comment_id=op["comment"]
            ),
        )
        require(observed == op["comment"])
        self.advance(op, "done_write")

    def verify(self, op, text):
        target = Publication(**op["target"])
        observed = self.pub.lookup_merge(target, op["pr"])
        require(
            observed
            and observed.tree == target.candidate_tree
            and observed.url == op["url"]
        )
        require(observed.merge_sha == op["merged"]["merge_sha"])
        proof = self.destination(op, text)
        require(
            proof
            and proof["tree"] == target.candidate_tree
            and proof["commit"] == observed.merge_sha
            and proof["kind"] == op["contract"]
        )
        if "proof" in op:
            require(digest(proof) == digest(op["proof"]))
        op["proof"] = proof

    def tick(self, after_scan=None):
        self.tracker.validate(self.b)
        self.j.scan(self.tracker, self.b)
        if after_scan:
            after_scan()
        for op in self.j.active():
            if op.get("retry_at", 0) > time.time():
                continue
            try:
                # Re-read before each consequential boundary. Yield after a
                # local build so discovery can run again before publication.
                for _ in range(12):
                    previous = op["stage"]
                    self.step(op)
                    if previous == "build" or op["stage"] in (
                        "done",
                        "excluded",
                        "canceled",
                    ):
                        break
            except LinearRateLimited:
                raise
            except Exception as exc:
                op["failures"] = op.get("failures", 0) + 1
                op["error"] = type(exc).__name__
                op["retry_at"] = time.time() + min(
                    900, 15 * 2 ** min(op["failures"], 6)
                )
                self.j.save(op)
                self.j.event(
                    op,
                    stage=op["stage"],
                    outcome=op["error"],
                    retry_at=op["retry_at"],
                    action="recheck_original",
                )
