"""A single owner advances immutable Linear operations through verified effects."""

from dataclasses import asdict
from datetime import datetime, UTC
from contextlib import closing, contextmanager
from copy import deepcopy
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import time
import threading
from uuid import UUID, uuid4

from .publisher import (
    Publication,
    ReviewEvidence,
    PublicationPending,
    PublicationBlocked,
    PublicationNotSubmitted,
    PublicationUnavailable,
)
from .tracker import LinearError, LinearNotSubmitted, LinearUncertain, LinearRateLimited


_LINEAR_TRANSITIONS = {
    "started": ("started", "build"),
    "review": ("review", "push"),
    "done_write": ("done", "done"),
}
_LINEAR_EFFECTS = {"associate", "evidence", *_LINEAR_TRANSITIONS}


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
    reporter = None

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
            self.uri = db.as_uri() + "?mode=rw"
            self.db = sqlite3.connect(self.uri, uri=True)
            self.thread = threading.get_ident()
            self.writer = threading.Lock()
            self.db.execute("pragma synchronous=FULL")
            self.key = digest(config)
            self.debug = config.get("debug") is True
            if bootstrap:
                self.db.executescript("""
                    create table activation(key text primary key, generation text, cutoff text,
                      cursor text, last_sync text, scans integer);
                    create table excluded(id text primary key);
                    create table operations(id text primary key, state text, body text);
                    create table events(seq integer primary key, at text, op text, data text);
                    create table builds(operation text, attempt integer, scope text, body text,
                       primary key(operation, attempt));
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

    def reconfigure(self, previous, current):
        """Explicit offline migration of operational settings, never identity."""

        def invariant(config):
            value = json.loads(json.dumps(config))
            value.pop("service_release", None)
            value.pop("debug", None)
            value.pop("intake_enabled", None)
            value.pop("startup_fence", None)
            value["publisher"].pop("ruleset_witnesses", None)
            return value

        require(self.key == digest(previous))
        old, new_invariants = invariant(previous), invariant(current)
        if current.get("intake_enabled") is not True:
            # Retire obsolete routing lists without altering identities.
            for key in ("scope_terms", "other_scopes"):
                if key not in current:
                    old.pop(key, None)
        require(old == new_invariants)
        require(
            all(
                type(current.get(k, False)) is bool
                for k in ("debug", "service_release", "intake_enabled", "startup_fence")
            )
        )
        new = digest(current)
        require(new != self.key)
        with self.db:
            changed = self.db.execute(
                "update activation set key=? where key=?", (new, self.key)
            )
            require(changed.rowcount == 1)
            self.event(
                {},
                stage="configuration",
                outcome="verified",
                previous=self.key,
                current=new,
            )
        self.key = new
        self.debug = current.get("debug") is True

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

        def append(db):
            with db:
                db.execute(
                    "insert into events(at,op,data) values(?,?,?)",
                    (event["at"], event["operation"], json.dumps(event)),
                )
                db.execute(
                    "delete from events where seq <= (select max(seq)-10000 from events)"
                )

        with self.writer, self.connection() as db:
            append(db)
        print(json.dumps(event), flush=True)
        if self.reporter is not None:
            try:
                self.reporter(event)
            except Exception:
                # The authoritative record is already durable.
                pass

    def record_build(self, op, result):
        # The build thread records evidence only. The owner advances the operation.
        with self.writer, self.connection() as db, db:
            db.execute(
                "insert into builds values(?,?,?,?)",
                (op["op"], op["attempt"], op["scope"], json.dumps(result)),
            )

    @contextmanager
    def connection(self):
        if threading.get_ident() == self.thread:
            yield self.db
        else:
            with closing(sqlite3.connect(self.uri, uri=True)) as db:
                db.execute("pragma synchronous=FULL")
                yield db

    def completed_build(self, op):
        with self.connection() as db:
            row = db.execute(
                "select scope,body from builds where operation=? and attempt=?",
                (op["op"], op["attempt"]),
            ).fetchone()
        if row:
            require(row[0] == op["scope"])
            return json.loads(row[1])

    def save(self, op):
        with self.writer, self.connection() as db, db:
            db.execute(
                "update operations set state=?,body=? where id=?",
                (op["stage"], json.dumps(op), op["id"]),
            )

    def scan(self, client, binding, *, window=None, authorized=lambda: True):
        cutoff, cursor, scans = self.db.execute(
            "select cutoff,cursor,scans from activation"
        ).fetchone()
        through = client.server_time(binding)
        require(moment(through) >= moment(cursor))
        if window is not None:
            require(window[0] <= moment(through) < window[1])
        # Full reconciliation repairs late visibility. The regular scan overlaps
        # one minute to tolerate reordering across pages and API replicas.
        start = (
            cutoff
            if window is not None or scans % 30 == 0
            else datetime.fromtimestamp(
                max(moment(cutoff).timestamp(), moment(cursor).timestamp() - 60), UTC
            ).isoformat()
        )
        issues = client.list_created(binding, start, through)
        require(authorized())
        with self.writer, self.db:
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
                if window is not None and moment(issue["created_at"]) < window[0]:
                    require(self.db.execute(
                        "select 1 from operations where id=? and "
                        "json_extract(body,'$.created')=?", (uid, issue["created_at"])
                    ).fetchone())
                    continue
                if window is not None and uid not in window[2]:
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
            require(authorized())

    def active(self):
        with self.connection() as db:
            return [
                json.loads(row[0])
                for row in db.execute(
                    "select body from operations where state not in ('done','excluded','canceled') order by rowid"
                )
            ]


def routing_text(text):
    """Strip balanced Markdown emphasis while preserving identifier characters."""
    return re.sub(r"(?<!\w)(\*{1,3}|_{1,3}|`{1,2})(?=\S)(.+?)(?<=\S)\1(?!\w)",
                  r"\2", text)


def routing(text, config):
    """Resolve explicit routing against one enrolled project and repository."""
    project = config["binding"].get("project_name", "").casefold()
    repo = config["publisher"]["repository"].casefold()
    declared = False
    fence = None
    for line in text.splitlines():
        plain = line.lstrip()
        quoted = line.startswith(("    ", "\t"))
        while plain:
            marker = re.match(r"^(?:>[ \t]*|(?:[-+*]|\d+[.)]|#{1,6})[ \t]+)", plain)
            if not marker:
                break
            quoted |= marker[0].startswith(">")
            plain = plain[marker.end():].lstrip()
        delimiter = re.match(r"^(`{3,}|~{3,})", plain)
        if delimiter and not quoted:
            mark = delimiter[0]
            if fence is None:
                fence = mark
            elif mark[0] == fence[0] and len(mark) >= len(fence):
                fence = None
            continue
        plain = routing_text(plain).strip()
        if plain.startswith("~~") and plain.endswith("~~"):
            continue
        match = re.fullmatch(
            r"(project|target project|repository|repo|target)[ \t]*[:=][ \t]*(.*)",
            plain.strip(), re.I,
        )
        if not match:
            continue
        key, value = match.groups()
        value = value.strip().casefold().removesuffix(".")
        if value.startswith("~~") and value.endswith("~~"):
            continue
        allowed = {project} if "project" in key.casefold() else {
            repo, "https://github.com/" + repo,
        }
        if key.casefold() == "target":
            allowed.add(project)
        require(value in allowed - {""})
        if fence is None and not quoted:
            declared = True
    return declared



def classify(issue, config):
    binding = config["binding"]
    require(
        issue["native_creation"] is True
        and issue["creator_id"] in binding["creator_ids"]
    )
    require(issue["team_id"] == binding["team_id"] and not issue["archived"])
    require(issue["assignee_id"] is None and issue["delegate_id"] is None)
    require(not issue["parent_id"] and not issue["blocked_by"])
    text = issue["title"] + "\n\n" + (issue["description"] or "")
    from .build import request_hold
    from .scope import production_scope_requested

    require(not request_hold(text, repository=config["publisher"]["repository"]))
    require(not production_scope_requested(text))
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
            r"private|confidential|credentials?|secrets?|"
            r"do not merge|no automation)\b",
            text,
            re.I,
        )
    )

    explicit_project = routing(text, config)
    routing_prose = routing_text(text)
    require(
        issue["project_id"] == binding["project_id"]
        or (issue["project_id"] is None and explicit_project and not re.search(
            r"\b(?:which|whether|unclear|unknown|unsure|maybe|possibly|undecided|"
            r"instead of|other project|another project|if this belongs|"
            r"(?:do not|don['’]t|never|must not)\s+(?:target|assign|associate|route|use)|"
            r"not\s+(?:for|in))\b",
            routing_prose, re.I,
        ))
    )
    for repo in re.findall(
        r"(?:github\.com/|repository:\s*)([\w.-]+/[\w.-]+)", text, re.I
    ):
        require(repo.removesuffix(".git") == config["publisher"]["repository"])
    return text


class Engine:
    def __init__(
        self, journal, config, tracker, publisher, build, destination, *, executor=None
    ):
        self.j = journal
        require(journal.key == digest(config))
        self.config = config
        self.b = config["binding"]
        self.tracker = tracker
        self.pub = publisher
        self.build = build
        self.destination = destination
        self.stopping = threading.Event()
        self.cycle_revoked = False
        self.executor = executor
        self.running = None
        self.window = None
        self.window_current = None
        self.wave = threading.Event()
        self.integration = threading.Lock()

    def revoke(self, op=None):
        if op is None:
            self.cycle_revoked = True
        current = self.running
        if current and (op is None or current[0] == op["op"]):
            current[2].set()

    def _build(self, op, text, signal=None):
        from .worker import revoked, require_authority

        class BuildAuthority:
            def is_set(_):
                return (signal is not None and signal.is_set()) or self.interrupted()

        token = revoked.set(BuildAuthority() if self.window is not None else signal)
        try:
            require_authority()
            result = self.build(op, text)
            require_authority()
            self.j.record_build(op, result)
            return result
        finally:
            revoked.reset(token)

    def _candidate(self, op, text):
        require(not self.interrupted())
        if self.running:
            owner, future, _ = self.running
            if owner == op["op"]:
                if not future.done():
                    return None
                self.running = None
                future.result()
        if op.get("building"):
            result = self.j.completed_build(op)
            if result:
                op.pop("building")
                return result
        if self.running:
            return None
        op["attempt"] += 1
        op["building"] = True
        self.j.save(op)
        if self.executor:
            signal = threading.Event()
            self.running = (
                op["op"],
                self.executor.submit(self._build, deepcopy(op), text, signal),
                signal,
            )
            if self.interrupted():
                signal.set()
            return None
        result = self._build(op, text)
        op.pop("building")
        return result

    def advance(self, op, stage, **updates):
        op.update(stage=stage, failures=0, retry_at=0, **updates)
        op.pop("error", None)
        self.j.save(op)
        self.j.event(
            op,
            stage=stage,
            outcome="confirmed",
            candidate=op.get("target"),
            pr=op.get("pr"),
            checks=op.get("checks"),
            destination=op.get("proof"),
        )

    def effect(self, op, name, read, write):
        """Reconcile first. Only the same atomic GitHub merge is replayable."""
        require(not self.interrupted())
        existing = op["effects"].get(name)
        resumed_submission = existing is not None and (
            existing.get("prepared") is not True or existing.get("observed")
        )
        if not resumed_submission:
            require(not read())
            if not existing:
                op["effects"][name] = {"id": str(uuid4()), "intent": stamp(), "prepared": True}
                self.j.save(op)
            try:
                write()
            except LinearUncertain:
                raise
            except (PublicationNotSubmitted, LinearNotSubmitted):
                intent = op["effects"][name]
                boundary = intent.pop("submission_boundary", None)
                if boundary is not None:
                    intent["last_non_submission"] = boundary
                intent["prepared"] = True
                self.j.save(op)
                raise
            except (
                PublicationBlocked,
                PublicationPending,
                PublicationUnavailable,
                LinearError,
            ):
                # Keep Linear's original definitely-unsent intent across a
                # preflight failure. The next attempt revalidates all authority.
                if name not in _LINEAR_EFFECTS and op["effects"][name].get("prepared"):
                    del op["effects"][name]
                    self.j.save(op)
                raise
        receipt = read()
        if (
            resumed_submission
            and name == "merge"
            and not receipt
            and not existing.get("observed")
        ):
            # Conditional PUT targets one original PR and SHA. The same PR
            # cannot merge twice. No replacement PR, head or intent is created.
            write()
            receipt = read()
        if not receipt or (name == "evidence" and receipt != op["comment"]):
            # Matching text can block creation but cannot identify our write.
            raise Uncertain(name)
        intent = op["effects"][name]
        if not intent.get("observed"):
            intent["observed"] = stamp()
            if name in _LINEAR_EFFECTS:
                self.j.save(op)
        return receipt

    def check_service_merge(self, op):
        # The persisted merge boundary reserves only the installed service
        # destination. Ordinary source merges can advance develop meanwhile.
        for other in self.j.active():
            if other["op"] == op["op"] or other.get("contract") != "service":
                continue
            stage = other["stage"]
            merge = other["effects"].get("merge")
            if stage in ("destination", "evidence", "done_write") or (
                stage == "merge" and merge and merge.get("prepared") is not True
            ):
                raise Hold("Original service merge or installation awaits reconciliation")

    def step(self, op):
        t, b, p = self.tracker, self.b, self.pub
        uid, stage = op["id"], op["stage"]

        def read():
            return t.get_issue(b, uid)

        def mark_submission():
            intent = op["effects"][stage]
            if intent.get("prepared") is True:
                intent.pop("prepared")
                intent["submission_boundary"] = stamp()
                self.j.save(op)

        def before_linear_transport():
            require(not self.interrupted())
            require(op["effects"][stage].get("prepared") is True)
            mark_submission()
            if self.interrupted():
                raise LinearNotSubmitted("Service stopping before tracker submission")

        def before_github_transport():
            # The read-only authority guard already ran. Only journal and
            # shutdown checks may intervene after the final GitHub read.
            require(not self.interrupted())
            mark_submission()
            if self.interrupted():
                raise PublicationNotSubmitted("Service stopping before GitHub submission")

        def authorized(*, transport=True):
            if self.interrupted():
                raise PublicationBlocked("Service stopping")
            if stage == "push" and op.get("prior"):
                p.check_revision(Publication(**op["prior"]), op.get("pr"))
            t.validate(b)
            if read() != issue or self.interrupted():
                raise PublicationBlocked("Issue changed before submission")
            if transport:
                before_github_transport()

        def reconcile_publication():
            # An earlier submission can settle after authority has changed.
            # Read only the original GitHub effect, independent of new work.
            pending = op["effects"].get(stage)
            if stage not in ("merge", "pr", "push", "refresh_base") or not pending:
                return
            if pending.get("prepared") or pending.get("observed"):
                return
            target = Publication(**op["target"])
            if stage == "merge":
                observed = p.lookup_merge(target, op["pr"])
                if observed:
                    op["merged"] = asdict(observed)
            elif stage == "refresh_base":
                observed = p.pr_base(target, op["pr"]) == target.base_sha
            elif stage == "pr":
                observed = p.lookup_pr(target)
                if observed:
                    op.update(pr=observed.number, url=observed.url)
            else:
                observed = p.lookup_branch(target) == target.candidate_sha
            if observed:
                pending["observed"] = stamp()
                self.j.save(op)
                self.j.event(
                    op,
                    stage=stage,
                    outcome="original_observed",
                    pr=op.get("pr"),
                    merge=op.get("merged"),
                )

        if self.j.debug:
            self.j.event(
                op,
                stage=stage,
                outcome="checking",
                recorded_effects=sorted(op["effects"]),
            )
        reconcile_publication()
        issue = read()
        require(issue["id"] == uid and issue["created_at"] == op["created"])
        states = b["states"]
        state = next((k for k, v in states.items() if v == issue["state_id"]), None)
        stopped = state in ("canceled", "duplicate") or issue["archived"] or op.get("stopped")
        if stopped:
            self.revoke(op)
            op["stopped"] = True
            self.j.save(op)
        pending = op["effects"].get(stage)
        if (stage in _LINEAR_EFFECTS and pending
                and pending.get("prepared") is not True and not pending.get("observed")):
            if stage == "associate":
                observed = issue["project_id"] == b["project_id"]
            elif stage == "evidence":
                observed = t.find_comment(b, uid, op["body"]) == op["comment"]
            else:
                observed = state == _LINEAR_TRANSITIONS[stage][0]
            if observed:
                pending["observed"] = stamp()
                self.j.save(op)
        if stopped:
            if pending and pending.get("prepared") is True:
                pending["unsent"] = stamp()
            elif pending and not pending.get("observed"):
                raise Uncertain("canceled during submission")
            if "rollout" in op:
                # An interrupted replacement can leave either link changed.
                # Retain the operation until the actual installation reconciles.
                result = self.destination.reconcile_stopped(op)
                require(result in ("original_selected", "successor_verified"))
                op["stopped_installation"] = result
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
                lambda: t.set_project(b, uid, expected=issue, before_transport=before_linear_transport),
            )
            return self.advance(op, "started")
        require(issue["project_id"] == b["project_id"])
        if stage in _LINEAR_TRANSITIONS:
            role, following = _LINEAR_TRANSITIONS[stage]
            if stage == "done_write":
                self.verify(op, text, issue)
                require(t.find_comment(b, uid, op["body"]) == op["comment"])
            self.effect(
                op,
                stage,
                lambda: read()["state_id"] == states[role],
                lambda: t.set_state(b, uid, role, expected=issue,
                                    before_transport=before_linear_transport),
            )
            return self.advance(op, following)
        if stage == "build":
            require(state == ("review" if op.get("rebuild") else "started"))
            result = self._candidate(op, text)
            if result is None:
                return
            return self.advance(
                op, "push" if op.pop("rebuild", False) else "review", **result
            )
        require(state == "review")
        target = Publication(**op["target"])
        intent = op["effects"].get(stage)
        unsent = intent is not None and intent.get("prepared") is True
        refresh_confirmed = stage == "refresh_base" and intent and intent.get("observed")
        if stage in ("pr", "merge", "refresh_base") and (
            not intent or unsent or refresh_confirmed
        ):
            if p.base_tip(target.repository, target.base_branch) != target.base_sha:
                # No unresolved request can be superseded. Retain the same branch,
                # original PR, publication receipts and issue ownership.
                p.check_revision(target, op.get("pr"))
                if unsent:
                    op.setdefault("withdrawn", []).append(
                        dict(
                            stage=stage, intent=op["effects"].pop(stage), unsent=stamp()
                        )
                    )
                op.setdefault("revisions", []).append(
                    dict(
                        target=op["target"],
                        push=op["effects"].pop("push"),
                        refresh=op["effects"].pop("refresh_base", None),
                        checks=op.pop("checks", None),
                        checkout=op["checkout"],
                    )
                )
                return self.advance(op, "build", rebuild=True, prior=op["target"])
        if stage == "push":
            if "paths" in op:
                require(
                    op["contract"] == "source"
                    or (
                        op["contract"] == "service"
                        and self.config.get("service_release") is True
                    )
                )
                if op["contract"] == "service" and (not intent or unsent):
                    self.destination.preflight()
            if (not intent or unsent) and hasattr(p, "base_tip"):
                if p.base_tip(target.repository, target.base_branch) != target.base_sha:
                    if op.get("prior"):
                        p.check_revision(Publication(**op["prior"]), op.get("pr"))
                    else:
                        require(p.lookup_branch(target) is None)
                    if unsent:
                        op.setdefault("withdrawn", []).append(
                            dict(
                                stage=stage,
                                intent=op["effects"].pop(stage),
                                unsent=stamp(),
                            )
                        )
                    op.setdefault("superseded", []).append(op["target"])
                    return self.advance(op, "build", rebuild=True)

            def branch():
                if op.get("prior"):
                    require(target.previous_sha == op["prior"]["candidate_sha"])
                    sha = p.revision_branch(target)
                    if sha == target.previous_sha:
                        return None
                    require(sha == target.candidate_sha)
                    return sha
                sha = p.lookup_branch(target)
                require(sha is None or sha == target.candidate_sha)
                return sha

            def push():
                p.push_branch(target, Path(op["checkout"]), before_submit=authorized)

            self.effect(op, stage, branch, push)
            op.pop("prior", None)
            return self.advance(op, "refresh_base" if "pr" in op else "pr")
        if stage == "refresh_base":
            # GitHub can keep the old base SHA on a revised PR and its check
            # associations. Never retarget, relax merge checks or replay a PATCH.
            def current():
                return p.pr_base(target, op["pr"]) == target.base_sha

            if current():
                if unsent:
                    intent.pop("prepared")
                    intent["unsent"] = stamp()
                if intent and not intent.get("observed"):
                    intent["observed"] = stamp()
            else:
                history = [Publication(**entry["target"]) for entry in op["revisions"]]
                self.effect(
                    op, stage, current,
                    lambda: p.refresh_base(
                        target, op["pr"], history,
                        before_submit=lambda: authorized(transport=False),
                        before_transport=before_linear_transport,
                    ),
                )
            return self.advance(op, "merge")
        if stage == "pr":
            body = "Part of " + issue["url"]
            pr = self.effect(
                op,
                stage,
                lambda: p.lookup_pr(target),
                lambda: p.create_pr(
                    target,
                    "Implement " + issue["identifier"],
                    body,
                    before_submit=authorized,
                ),
            )
            return self.advance(op, "merge", pr=pr.number, url=pr.url)
        if stage == "merge":

            def verify_authority_before_merge():
                authorized(transport=False)
                if op["contract"] == "service":
                    self.destination.preflight()
                    self.check_service_merge(op)

            def verified(checks):
                op["checks"] = checks
                self.j.save(op)

            review = ReviewEvidence(
                target.candidate_sha, target.base_sha, op["reviewer"], ()
            )
            if stage not in op["effects"] or not p.lookup_merge(target, op["pr"]):
                op["checks"] = p.preflight(target, op["pr"], review)
                require(read() == issue)
            # Read-only preflight can overlap. Serialize only the exact
            # conditional merge and reconciliation on the shared base.
            with self.integration:
                if self.interrupted():
                    return
                merged = self.effect(
                    op,
                    stage,
                    lambda: p.lookup_merge(target, op["pr"]),
                    lambda: p.merge_pr(
                        target,
                        op["pr"],
                        review,
                        before_submit=verify_authority_before_merge,
                        on_verified=verified,
                        before_transport=before_github_transport,
                    ),
                )
            return self.advance(op, "destination", merged=asdict(merged))
        self.verify(op, text, issue)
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
                b, uid, op["body"], expected=issue, comment_id=op["comment"],
                before_transport=before_linear_transport,
            ),
        )
        require(observed == op["comment"])
        self.advance(op, "done_write")

    def verify(self, op, text, issue):
        target = Publication(**op["target"])
        observed = self.pub.lookup_merge(target, op["pr"])
        require(
            observed
            and observed.tree == target.candidate_tree
            and observed.url == op["url"]
        )
        require(observed.merge_sha == op["merged"]["merge_sha"])

        def before_switch():
            # Preparation can outlive the authority that permitted the merge.
            require(not self.interrupted() and op["owner"] == self.j.generation)
            self.tracker.validate(self.b)
            require(self.tracker.get_issue(self.b, op["id"]) == issue)
            require(not self.interrupted())

        if op["contract"] == "service":
            proof = self.destination(op, text, before_switch=before_switch)
        else:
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

    def interrupted(self):
        return (
            self.stopping.is_set() or self.cycle_revoked or self.wave.is_set()
            or (self.window is not None and datetime.now(UTC) >= self.window[1])
            or (self.window_current is not None and not self.window_current())
        )

    def tick(self, after_scan=None):
        if self.stopping.is_set():
            return
        self.scan(after_scan)
        self.progress(self.j.active())

    def scan(self, after_scan):
        self.cycle_revoked = False
        try:
            self.tracker.validate(self.b)
            if self.window is None:
                self.j.scan(self.tracker, self.b)
            else:
                self.j.scan(
                    self.tracker, self.b, window=self.window,
                    authorized=lambda: not self.interrupted(),
                )
        except Exception:
            self.revoke()
            raise
        if after_scan:
            after_scan()

    def progress(self, active):
        if self.running and self.running[1].done():
            # A held or canceled operation must not retain its build slot.
            # Completion remains bound to its own receipt, even after restart.
            key, future, _ = self.running
            self.running = None
            failure = future.exception()
            if failure:
                for op in active:
                    if op["op"] == key:
                        self.defer(op, failure)
                        break
        for op in active:
            if self.interrupted():
                return
            window = self.window
            if window is not None:
                if not window[0] <= moment(op["created"]) < window[1] or op["id"] not in window[2]:
                    continue
            if op.get("retry_at", 0) > time.time():
                continue
            try:
                # Re-read before each consequential boundary. Yield after a
                # local build so discovery can run again before publication.
                for _ in range(12):
                    if self.interrupted():
                        return
                    previous = op["stage"]
                    # All lanes share one integration branch and release pointer.
                    exclusive = (
                        op.get("contract") == "service" and previous in
                        ("destination", "evidence", "done_write")
                    )
                    if exclusive and not self.integration.acquire(blocking=False):
                        return
                    try:
                        self.step(op)
                    except SystemExit:
                        self.stopping.set()
                        raise
                    finally:
                        if exclusive:
                            self.integration.release()
                    if previous == "build" or op["stage"] in (
                        "done",
                        "excluded",
                        "canceled",
                    ):
                        break
            except LinearRateLimited:
                self.revoke()
                raise
            except Exception as exc:
                self.defer(op, exc)

    def defer(self, op, exc):
        self.revoke(op)
        op["failures"] = op.get("failures", 0) + 1
        op["error"] = type(exc).__name__
        op["retry_at"] = time.time() + min(900, 15 * 2 ** min(op["failures"], 6))
        self.j.save(op)
        self.j.event(
            op,
            stage=op["stage"],
            outcome=op["error"],
            retry_at=op["retry_at"],
            action="recheck_original",
        )
