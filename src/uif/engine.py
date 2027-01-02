"""A single owner advances immutable Linear operations through verified effects."""

from dataclasses import asdict
from datetime import datetime, timedelta, UTC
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
from typing import NamedTuple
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
_LINEAR_UPDATES = {"associate", *_LINEAR_TRANSITIONS}
_LINEAR_EFFECTS = {"evidence", *_LINEAR_UPDATES}
_INFERENCE_SETTLED = {
    "inference_denied", "inference_interrupted", "throttled", "usage_verified",
    "tool_response", "tool mismatch", "malformed tool response",
}
_INFERENCE_UNRESOLVED = {"inference_intent", "inference_uncertain", "unexpected_billing"}
_INFERENCE_OUTCOMES = _INFERENCE_UNRESOLVED | _INFERENCE_SETTLED
_INFERENCE_IDENTITY = ("operation", "issue", "generation", "attempt", "request_id", "stage", "model", "endpoint")


def retry_delay(op):
    return min(900, 15 * 2 ** min(op.get("failures", 0), 6))


def retry_ready(engine, op, now):
    """Scheduling hints never replace the original step's authority checks."""
    if op.get("retry_at", 0) <= now:
        return True
    if op.get("stage") != "build" or "inference_pending" in op:
        return False
    # Older journals may retain an administrative delay past Retry-After.
    floor = op.get("provider_not_before")
    if floor is not None:
        if floor > now:
            return False
        if op.get("error") == "CapacityError":
            return True
        # A same-attempt Hold retains the elapsed floor in the journal.
        # Continue to check a replacement grant without forcing a retry.
    check = getattr(engine, "recovery_changed", None)
    if not check or not op.get("recovery_wait") or op.get("error") not in ("Hold", "CapacityError"):
        return False
    try:
        return check(engine._route(op).config, op) is True
    except (LookupError, OSError, ValueError, TypeError, RuntimeError, OverflowError, AttributeError):
        return False


def update_receipt(issue, binding, stage):
    """A matching current value alone cannot identify a submitted issueUpdate."""
    if stage == "associate":
        field, target = "project_id", binding["project_id"]
    else:
        field, target = "state_id", binding["states"][_LINEAR_TRANSITIONS[stage][0]]
    if issue[field] == target:
        receipt = {key: issue[key] for key in ("id", "team_id", field)}
        if stage == "done_write":
            require(issue["completed_at"] is not None)
            receipt["completed_at"] = issue["completed_at"]
            receipt["completion_event"] = issue.get("completion_event")
        return receipt


def confirms_update(intent, receipt):
    if not receipt or not intent.get("reply"):
        return False
    if "completed_at" not in receipt:
        return receipt == intent["reply"]
    # Keep the native event alongside the reply. It must be the same event
    # on a later read, even after a crash between observation and advance.
    event = receipt.get("completion_event")
    if not event or receipt != dict(intent["reply"], completion_event=event):
        return False
    return intent.setdefault("completion_event", event) == event


class Hold(RuntimeError):
    """An authority, scope or destination condition is not satisfied."""


class Uncertain(Hold):
    """A submission is possible. Read back the original until confirmed."""


class DuplicateOutcome(Hold):
    """An exact overlapping request already has an original owner."""


class TransitionWriterUnavailable(Hold):
    """A human submitter and the coordinator cannot share transition attribution."""


def separate_writer(binding):
    """Rule out a known identity collision. The owner must still prove sole custody."""
    viewer, creators = binding.get("viewer_id"), binding.get("creator_ids")
    return bool(isinstance(viewer, str) and viewer and isinstance(creators, list)
                and creators and viewer not in creators)


def require_writer(binding):
    if not separate_writer(binding):
        raise TransitionWriterUnavailable("An independent Linear transition writer is required")


class InferenceAccountingPending(Uncertain):
    """The same operation cannot request more inference while usage is unresolved."""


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


class MonitoredWindow(NamedTuple):
    start: datetime
    end: datetime
    issues: frozenset[str]
    continuations: frozenset[tuple[str, str]] = frozenset()
    first_witness: datetime | None = None
    repositories: frozenset[tuple[str, int]] = frozenset()
    readback: str | None = None


def continues_window(previous, current):
    """Only fresh admission can append named issues within one authorization."""
    return previous is None or (
        current is not None and previous[:2] == current[:2]
        and previous[2] <= current[2]
        and getattr(previous, "continuations", ()) == getattr(current, "continuations", ())
        and getattr(previous, "first_witness", None) == getattr(current, "first_witness", None)
        and getattr(previous, "readback", None) == getattr(current, "readback", None)
        and getattr(previous, "repositories", frozenset()) <= getattr(current, "repositories", frozenset())
    )


def permitted(window, op, generation):
    """A continuation can only refer to an original admitted under a prior lease."""
    if window is None:
        # Changing the service mode cannot extend a monitored owner's grant.
        return "admission" not in op
    if getattr(window, "continuations", ()):
        if (op["id"], op["op"]) not in window.continuations:
            return False
        prior = op.get("admission")
        return bool(
            prior and prior["generation"] == generation
            and op.get("owner", generation) == generation
            and window.first_witness is not None
            and moment(prior["opens_at"]) <= moment(op["created"])
            < moment(prior["expires_at"]) <= window.first_witness <= window.start
        )
    admission = op.get("admission")
    return bool(
        admission and admission["generation"] == generation
        and window[0] == moment(admission["opens_at"]) <= moment(op["created"])
        < moment(admission["expires_at"]) == window[1] and op["id"] in window[2]
        and admission.get("repository_id") == dict(getattr(window, "repositories", ())).get(op["id"])
    )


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

    def reconfigure(self, previous, current, *, route_clock=None, before_commit=None):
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
        before, after = previous.get("inference_routes"), current.get("inference_routes")
        entering = after == "live" and isinstance(before, list)
        restoring = before == "live" and isinstance(after, list)
        if entering or restoring:
            # Explicit stopped migration, preserving active owners and all intake boundaries.
            require(route_clock is not None and before_commit and before and after)
            require(current.get("hosted_public_scope") is True and current.get("intake_enabled")
                    and not current.get("startup_fence"))
            require(digest(current) == digest(dict(previous, inference_routes=after)))
            old["inference_routes"] = after
        if current.get("routes") or current.get("inference_routes"):
            if current.get("startup_fence") or not current.get("intake_enabled"):
                require("ordinary_after" not in current)
                old.pop("ordinary_after", None)
            elif previous.get("startup_fence") or not previous.get("intake_enabled"):
                # A flag change cannot backfill the monitored period. Only a
                # verified normal cutover can supply a fresh server boundary.
                require(route_clock is not None and "ordinary_after" in current and before_commit)
                require(moment(current["ordinary_after"]) >= moment(route_clock) + timedelta(seconds=1))
                new_invariants.pop("ordinary_after")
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
            if before_commit is not None:
                self.db.execute("begin immediate")
                before_commit()
            if entering or restoring:
                # Keep the exact preimage outside the rolling event log.
                # A native live enrollment has no restricted grant to restore.
                columns = {row[1] for row in self.db.execute("pragma table_info(activation)")}
                if "restricted_key" not in columns:
                    require(entering)
                    self.db.execute("alter table activation add column restricted_key text")
                policy_key = digest([self.generation, current["binding"], before if entering else after])
                if restoring:
                    require(self.db.execute(
                        "select restricted_key from activation where key=? and generation=?",
                        (self.key, self.generation),
                    ).fetchall() == [(policy_key,)])
                self.db.execute("update activation set restricted_key=? where key=? and generation=?",
                                (policy_key if entering else None, self.key, self.generation))
            changed = self.db.execute(
                "update activation set key=? where key=? and generation=?", (new, self.key, self.generation)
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
            startup, poll, latest = getattr(self, "_observation_sequences", (None, 0, 0))
            with db:
                if event.get("request_id_source") == "local" and event["outcome"] in _INFERENCE_OUTCOMES:
                    self._inference_event(db, event)
                inserted = db.execute(
                    "insert into events(at,op,data) values(?,?,?)",
                    (event["at"], event["operation"], json.dumps(event)),
                )
                if event["operation"] is None and event.get("stage") == "startup":
                    startup, poll, latest = inserted.lastrowid, 0, 0
                elif startup and event["operation"] is None and event.get("stage") == "poll":
                    latest = inserted.lastrowid
                    if not poll and event.get("outcome") == "success":
                        poll = latest
                cutoff = inserted.lastrowid - 10000
                if cutoff > 0:
                    # Recover observer pins once when reopening an existing journal.
                    # Keep the exact row and sequence for existing observers.
                    if startup is None:
                        saved = db.execute("""
                            select seq from events where op is null and
                            case when json_valid(data) then json_extract(data,'$.stage') end
                                = 'startup'
                            order by seq desc limit 1
                        """).fetchone()
                        startup = saved[0] if saved else 0
                        if startup:
                            first = db.execute("""
                                select seq from events where seq > ? and op is null and
                                case when json_valid(data) then
                                    json_extract(data,'$.stage') = 'poll' and
                                    json_extract(data,'$.outcome') = 'success' end
                                order by seq limit 1
                            """, (startup,)).fetchone()
                            poll = first[0] if first else 0
                            last = db.execute("""
                                select seq from events where seq > ? and op is null and
                                case when json_valid(data) then json_extract(data,'$.stage') end
                                    = 'poll'
                                order by seq desc limit 1
                            """, (startup,)).fetchone()
                            latest = last[0] if last else 0
                    # A later failure must never age out before the original success.
                    db.execute(
                        "delete from events where seq<=? and seq!=? and "
                        "(seq not in (?,?) or not exists(select 1 from events where seq=?))",
                        (cutoff, startup, poll, latest, startup),
                    )
            self._observation_sequences = startup, poll, latest

        with self.writer, self.connection() as db:
            append(db)
        print(json.dumps(event), flush=True)
        if self.reporter is not None:
            try:
                self.reporter(event)
            except Exception:
                # The authoritative record is already durable.
                pass

        if event.get("action") == "conflicting_generation":
            raise InferenceAccountingPending("Provider generation is already claimed")

    def _inference_event(self, db, event):
        # The operation's write-ahead receipt and rolling event commit together.
        row = db.execute(
            "select state,body from operations where id=?",
            (event["issue"],),
        ).fetchone()
        require(row is not None)
        state, body = row
        original = json.loads(body)
        require(
            original["op"] == event["operation"]
            and original["owner"] == event["generation"]
        )
        pending = original.get("inference_pending")
        disposition = event["outcome"]
        if disposition == "inference_intent":
            require(state == "build" and original["attempt"] == event["attempt"])
            if pending is not None:
                raise InferenceAccountingPending("Original inference accounting is unresolved")
            pending = event
        else:
            require(
                isinstance(pending, dict)
                and all(pending[key] == event[key] for key in _INFERENCE_IDENTITY)
            )
            if disposition == "usage_verified":
                require(pending["outcome"] == "inference_uncertain" and pending.get("lookup")
                        and event["receipt"] == digest(pending["lookup"]))
                ref = digest(pending["lookup"]["reference"])
                require(original["receipt_claims"][ref] == [event["request_id"], event["receipt"]])
                event["generation_digest"] = ref
            if disposition in ("tool_response", "usage_verified"):
                require(type(event.get("cost")) is int and event["cost"] == 0)
            if disposition in _INFERENCE_SETTLED:
                pending = None
            else:
                pending = {**pending, "outcome": disposition, "outcome_at": event["at"]}
                if disposition == "inference_uncertain" and "lookup" in event:
                    pending["lookup"] = event.pop("lookup")
                    event["lookup_digest"] = digest(pending["lookup"])
                    event["generation_digest"] = digest(pending["lookup"]["reference"])
            if "generation_digest" in event and disposition != "usage_verified":
                ref = event["generation_digest"]
                require(re.fullmatch("[a-f0-9]{64}", ref))
                if db.execute("select 1 from operations,json_each(body,'$.receipt_claims') as claim "
                              "where claim.key=? limit 1", (ref,)).fetchone():
                    # Reject reuse even when the original response had inline accounting.
                    if pending is None:
                        event["outcome"] = "inference_uncertain"
                        event.pop("cost", None)
                        pending = dict(original["inference_pending"], outcome=event["outcome"],
                                       outcome_at=event["at"])
                    pending.pop("lookup", None)
                    event["action"] = "conflicting_generation"
                else:
                    claims = original.get("receipt_claims", {})
                    claims[ref] = [event["request_id"], event.get("lookup_digest", digest(disposition))]
                    db.execute("update operations set body=json_set(body,'$.receipt_claims',json(?)) where id=?",
                               (json.dumps(claims), event["issue"]))
        if "retry_not_before" in event:
            deadline = event["retry_not_before"]
            require(disposition == "throttled" and event.get("throttle_signal") == "retry_after"
                    and type(deadline) in (int, float) and 0 <= deadline <= 253402300799)
            # Persist the provider floor with its receipt before returning from
            # the build. It must never defer native cancellation readback.
            if state == "build" and original["attempt"] == event["attempt"]:
                db.execute(
                    "update operations set body=json_set(body,'$.provider_not_before',?) where id=?",
                    (max(deadline, original.get("provider_not_before", 0)), event["issue"]),
                )
        if pending is None:
            db.execute(
                "update operations set body=json_remove(body,'$.inference_pending') where id=?",
                (event["issue"],),
            )
        else:
            db.execute(
                "update operations set body=json_set(body,'$.inference_pending',json(?)) where id=?",
                (json.dumps(pending), event["issue"]),
            )

    def require_inference_clear(self, op):
        with self.connection() as db:
            row = db.execute(
                "select json_type(body,'$.inference_pending') from operations "
                "where id=? and json_extract(body,'$.op')=?",
                (op["id"], op["op"]),
            ).fetchone()
        require(row is not None)
        if row[0] is not None:
            raise InferenceAccountingPending("Original inference accounting is unresolved")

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
        # Only a matching inference event owns this field. Stage snapshots can
        # predate either a new intent or its terminal accounting.
        with self.writer, self.connection() as db, db:
            if op["stage"] == "build":
                # A worker can persist Retry-After after the scheduler read its
                # snapshot. Never shorten a wait on that same build attempt.
                prior = db.execute(
                    "select json_extract(body,'$.provider_not_before') from operations where id=? and state='build' "
                    "and json_extract(body,'$.op')=? and json_extract(body,'$.attempt')=?",
                    (op["id"], op["op"], op["attempt"]),
                ).fetchone()
                if prior and prior[0] is not None:
                    op["provider_not_before"] = max(prior[0], op.get("provider_not_before", 0))
                    # A stale lane snapshot must observe the committed provider
                    # deadline in this same transaction. Keep earlier cancellation checks.
                    if op.get("error") == "CapacityError" and op.get("retry_at"):
                        op["retry_at"] = min(op["retry_at"], op["provider_not_before"])
            latest = db.execute("select json_extract(body,'$.receipt_claims') from operations where id=?",
                                (op["id"],)).fetchone()
            body = {key: value for key, value in op.items() if key not in ("inference_pending", "receipt_claims")}
            if latest and latest[0]:
                body["receipt_claims"] = json.loads(latest[0])
            body = json.dumps(body)
            db.execute(
                "update operations set state=?,body=case when "
                "json_type(body,'$.inference_pending') is not null then "
                "json_set(?,'$.inference_pending',json_extract(body,'$.inference_pending')) "
                "else ? end where id=?",
                (op["stage"], body, body, op["id"]),
            )

    def claim(self, op):
        """Reserve a comparable request in the same transaction as its first stage."""
        with self.writer, self.connection() as db, db:
            for (body,) in db.execute(
                "select body from operations where id<>? and state!='excluded' "
                "and json_extract(body,'$.request_key')=?",
                (op["id"], op["request_key"]),
            ):
                original = json.loads(body)
                if original["stage"] == "canceled":
                    # A canceled tracker issue can still own a published branch,
                    # open PR, accepted merge or unresolved provider request.
                    pushed = original["effects"].get("push")
                    if not (original.get("inference_pending") or original.get("revisions")
                            or original.get("pr")
                            or original.get("merged") or (pushed and not pushed.get("prepared"))):
                        continue
                if original["stage"] == "done":
                    finished = original["effects"]["done_write"]["reply"]["completed_at"]
                    same_batch = op.get("admission") and op["admission"] == original.get("admission")
                    if not same_batch and moment(op["created"]) > moment(finished):
                        continue
                raise DuplicateOutcome("Exact overlapping request already claimed")
            changed = db.execute(
                "update operations set state=?,body=? where id=? and state='new' "
                "and json_extract(body,'$.op')=?",
                (op["stage"], json.dumps(op), op["id"], op["op"]),
            )
            require(changed.rowcount == 1)

    def scan(self, client, binding, *, window=None, authorized=lambda: True, routes=(),
             ordinary_after=None):
        cutoff, cursor, scans = self.db.execute(
            "select cutoff,cursor,scans from activation"
        ).fetchone()
        through = client.server_time(binding)
        require(moment(through) >= moment(cursor))
        if ordinary_after is not None:
            require(window is None and moment(through) >= moment(ordinary_after))
            cutoff = max(cutoff, ordinary_after, key=moment)
        if window is not None:
            require(window[0] <= moment(through) < window[1])
            if getattr(window, "continuations", ()):
                # No discovery, cursor advancement, or new operations during
                # reconciliation. Never backfill admission on an old row.
                require(not window.issues and authorized())
                for uid, operation in window.continuations:
                    record = self.db.execute(
                        "select body from operations where id=?", (uid,)
                    ).fetchone()
                    require(record is not None)
                    op = json.loads(record[0])
                    require((op["id"], op["op"]) == (uid, operation)
                            and permitted(window, op, self.generation))
                require(authorized())
                return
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
                    known = self.db.execute(
                        "select json_extract(body,'$.created') from operations where id=?", (uid,)
                    ).fetchone()
                    if known:
                        require(known[0] == issue["created_at"])
                    else:
                        # A positively identified sibling is outside this binding.
                        # Missing, unbound and enrolled-project rows still fence intake.
                        project = issue.get("project_id")
                        require(project and binding.get("project_id")
                                and str(UUID(project)) == project
                                and project != binding["project_id"]
                                and not any(project == r["project_id"] and
                                            moment(issue["created_at"]) > moment(r["admit_after"])
                                            for r in routes))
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
                if routes:
                    # The first observed project is immutable for initial routing.
                    # Older journal entries remain on the original binding.
                    op["origin_project"] = issue["project_id"]
                if window is not None:
                    op["admission"] = dict(
                        generation=self.generation, opens_at=window[0].isoformat(),
                        expires_at=window[1].isoformat(),
                    )
                    if routes:
                        op["admission"]["repository_id"] = dict(window.repositories)[uid]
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
    from .build import request_hold, require_source
    from .scope import production_scope_requested

    repository = config["publisher"]["repository"]
    routed = "qualification" in config
    require(not request_hold(text, repository=repository, routed=routed))
    if routed:
        require_source(text, repository, config["paths"], config["qualification"])
    require(not production_scope_requested(text))
    require(len(text.split()) >= 3 and len(text.encode()) <= 16384)
    vague = r"(please\s+)?(fix|change|update|do|review|improve)\s+(it|this|that|something)[.!?\s]*"
    require(not re.fullmatch(vague, text, re.I))
    if re.fullmatch(vague, issue["title"], re.I):
        # An unfilled native form adds many words but supplies no outcome.
        from .scope import template_has_outcome
        require(template_has_outcome(issue["description"] or ""))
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


class Route(NamedTuple):
    config: dict
    publisher: object
    build: object


class Engine:
    def __init__(
        self, journal, config, tracker, publisher, build, destination, *,
        executor=None, cleared_review=None, routes=(),
    ):
        self.j = journal
        require(journal.key == digest(config))
        self.config = config
        self.b = config["binding"]
        self.tracker = tracker
        self.pub = publisher
        self.build = build
        self.cleared_review = cleared_review
        self.destination = destination
        self.routes = tuple(routes)
        require(len(self.routes) == len(config.get("routes", ())))
        self.stopping = threading.Event()
        self.cycle_revoked = False
        self.executor = executor
        self.running = None
        self.window = None
        self.accepted_window = None
        self.window_current = None
        self.wave = threading.Event()
        self.integration = threading.Lock()
        self.route_locks = {r.config["publisher"]["repository_id"]: threading.Lock()
                            for r in self.routes}

    def _route(self, op):
        """Earlier operations stay on the established primary binding."""
        primary = Route(self.config, self.pub, self.build)
        if "origin_project" not in op:
            require("repository_id" not in op)
            return primary
        matches = [route for route in (primary, *self.routes)
                   if route.config["publisher"]["repository_id"] == op["repository_id"]]
        require(len(matches) == 1)
        route = matches[0]
        require(op["origin_project"] in (None, route.config["binding"]["project_id"]))
        if route is not primary:
            require(moment(op["created"]) > moment(route.config["admit_after"]))
        return route

    def _new_route(self, op):
        """A native project selects a unique route. Ambiguity needs an explicit declaration."""
        primary = Route(self.config, self.pub, self.build)
        require(not op["effects"] and not op["attempt"] and "repository_id" not in op)
        project = op["origin_project"]
        choices = [route for route in (primary, *self.routes)
                   if project in (None, route.config["binding"]["project_id"])
                   and (route is primary or moment(op["created"]) > moment(route.config["admit_after"]))]
        if not choices:
            return None, None
        if project is None or len(choices) > 1:
            issue = self.tracker.get_issue(choices[0].config["binding"], op["id"])
            require(issue["id"] == op["id"] and issue["project_id"] == project
                    and issue["created_at"] == op["created"])
            text = issue["title"] + "\n\n" + (issue["description"] or "")
            matches = []
            for route in choices:
                try:
                    if routing(text, route.config):
                        matches.append(route)
                except Hold:
                    continue
            require(len(matches) == 1)
            return matches[0], issue
        return choices[0], None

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

        token = revoked.set(BuildAuthority())
        try:
            require_authority()
            result = self._route(op).build(op, text)
            require_authority()
            self.j.record_build(op, result)
            return result
        finally:
            revoked.reset(token)

    def _review_cleared(self, op, text):
        route = self._route(op)
        cleared = self.cleared_review if route.config is self.config else route.build.cleared_review
        return cleared is not None and cleared(op, text) is True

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
        if "inference_pending" in op:
            try:
                self.j.require_inference_clear(op)
            except InferenceAccountingPending:
                pending = op["inference_pending"]
                reconcile = getattr(self, "confirm_usage", None)
                if pending.get("lookup") and reconcile and reconcile(pending) is True:
                    self.j.event(op, **{k: pending[k] for k in
                                 ("request_id", "request_id_source", "stage", "model", "endpoint")},
                                 outcome="usage_verified", cost=0, receipt=digest(pending["lookup"]))
                    self.j.require_inference_clear(op)
                    op.pop("inference_pending")
                elif not self._review_cleared(op, text):
                    raise
            require(not self.interrupted())
        # Native authority and cancellation have already been rechecked. Keep
        # those checks on their own cadence while this provider request waits.
        deadline = op.get("provider_not_before")
        if deadline is not None and deadline > (now := time.time()):
            op["retry_at"] = min(deadline, now + retry_delay(op))
            self.j.save(op)
            return None
        op.pop("provider_not_before", None)
        # Check after native authority, completed work and provider deadlines.
        # A cleared review can finish without any new inference authorization.
        check = getattr(self, "expired_recovery_wait", None)
        wait = check(op) if check and "inference_pending" not in op else None
        if wait is not None and not self._review_cleared(op, text):
            error = Hold("outside recovery window")
            error.recovery_wait = wait
            raise error
        op.pop("recovery_wait", None)
        # The new attempt owns its own timing. Do not strand its asynchronous
        # completion behind the superseded wait after the wake-up is consumed.
        op["retry_at"] = 0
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
        next_op = dict(op, stage=stage, failures=0, retry_at=0, **updates)
        next_op.pop("error", None)
        next_op.pop("provider_not_before", None)
        next_op.pop("recovery_wait", None)
        if "request_key" in updates:
            self.j.claim(next_op)
        else:
            self.j.save(next_op)
        op.clear()
        op.update(next_op)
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
                reply = write()
                if name in _LINEAR_UPDATES:
                    # Linear validates success, UUID, team and target before
                    # returning. Persist the reply before a separate readback.
                    op["effects"][name]["reply"] = reply
                    self.j.save(op)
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
        if name in _LINEAR_UPDATES:
            # A successful mutation can report a value already set by another
            # caller. Preserve the reply without credit if identity is shared.
            require_writer(self.b)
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
        if (not receipt or (name == "evidence" and receipt != op["comment"])
                or (name in _LINEAR_UPDATES and not confirms_update(op["effects"][name], receipt))):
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
        require_writer(self.b)
        require(self.permits(op))
        initial = None
        if op["stage"] == "new" and "origin_project" in op:
            route, initial = self._new_route(op)
            if route is None:
                return self.advance(op, "excluded")
        else:
            route = self._route(op)
        config, p, _ = route
        t, b = self.tracker, config["binding"]
        uid, stage = op["id"], op["stage"]
        if "origin_project" in op:
            require_writer(b)
            if "admission" in op:
                require(config["publisher"]["repository_id"] == op["admission"]["repository_id"])
            if "target" in op:
                target = op["target"]
                require(target["operation_id"] == op["op"]
                        and target["repository"] == config["publisher"]["repository"]
                        and target["base_branch"] == config["publisher"]["base_branch"])
            if config is not self.config:
                require("rollout" not in op)
                if "target" in op:
                    from .build import route_path

                    profile = digest([config["qualification"], config["paths"], config["check_inputs"]])
                    require(op["contract"] == "source"
                            and op.get("paths") and all(
                                route_path(path, config["paths"], config["qualification"])
                                for path in op["paths"])
                            and op["qualification"] == dict(tree=op["target"]["candidate_tree"],
                                                           profile=profile))

        def read():
            return t.get_issue(b, uid)

        def mark_submission():
            intent = op["effects"][stage]
            if intent.get("prepared") is True:
                # Transport cannot start until this save returns. Keep defer's
                # snapshot prepared if the journal write fails before launch.
                marked = dict(intent, submission_boundary=stamp())
                del marked["prepared"]
                effects = {**op["effects"], stage: marked}
                self.j.save(dict(op, effects=effects))
                op["effects"] = effects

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
        require(initial is None or initial == issue)
        if stage == "new" and "origin_project" in op:
            require(issue["project_id"] == op["origin_project"])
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
            if stage == "evidence":
                observed = t.find_comment(b, uid, op["body"]) == op["comment"]
            else:
                require_writer(b)
                observed = confirms_update(pending, update_receipt(issue, b, stage))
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
        text = classify(issue, config)
        signature = digest(
            [uid, issue["creator_id"], issue["created_at"], text, issue["labels"]]
        )
        if stage == "new":
            require(state in ("triage", "backlog", "todo"))
            pin = {}
            if "origin_project" in op:
                t.validate(b)
                p._repository(write=True)
                p._rules()
                require(read() == issue and not self.interrupted())
                pin["repository_id"] = config["publisher"]["repository_id"]
            # Exclude presentation keys, assignees and issue UUIDs. Match
            # literal requests only, preserving case and substantive text.
            request_key = digest([
                b["workspace_id"], b["project_id"], config["publisher"]["repository"],
                issue["title"].strip(), (issue["description"] or "").replace("\r\n", "\n").strip(),
            ])
            return self.advance(
                op,
                "associate" if issue["project_id"] is None else "started",
                request_key=request_key,
                scope=signature,
                owner=self.j.generation,
                comment=str(uuid4()),
                **pin,
            )
        require(op["scope"] == signature and op["owner"] == self.j.generation)
        if config is self.config and "paths" in op:
            # An earlier build may have selected paths absent from the issue.
            # Reconcile submissions and cancellations above before blocking new effects.
            from .scope import _editable

            require(op["paths"] and all(_editable(path, routed=False) for path in op["paths"]))
        if stage == "associate":
            require(state in ("triage", "backlog", "todo"))
            self.effect(
                op,
                stage,
                lambda: update_receipt(read(), b, stage),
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
                lambda: update_receipt(read(), b, stage),
                lambda: t.set_state(b, uid, role, expected=issue,
                                    before_transport=before_linear_transport),
            )
            return self.advance(op, following)
        if stage == "build":
            require(state == ("review" if op.get("rebuild") else "started"))
            if self.routes and not self.running:
                t.validate(b)
                require(read() == issue and not self.interrupted())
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
            if op.get("contract") == "incomplete":
                # Legacy primary builds could clear review without all requested
                # paths. Never submit that tree, or discard an uncertain effect.
                from .scope import contract

                require(config is self.config and intent is None and not op.get("prior")
                        and not op.get("pr") and "inference_pending" not in op)
                require(contract(text, op["paths"], repository=target.repository) == "incomplete")
                require(p.base_tip(target.repository, target.base_branch) != target.base_sha)
                require(p.lookup_branch(target) is None)
                op.setdefault("superseded", []).append(op["target"])
                return self.advance(op, "build", rebuild=True)
            if "paths" in op:
                require(
                    op["contract"] == "source"
                    or (
                        op["contract"] == "service"
                        and (config.get("service_release") is True or
                             (config is self.config and getattr(self.destination, "paired", False) is True))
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
            with self.route_locks.get(op.get("repository_id"), self.integration):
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
        observed = self._route(op).publisher.lookup_merge(target, op["pr"])
        require(
            observed
            and observed.tree == target.candidate_tree
            and observed.url == op["url"]
        )
        require(observed.merge_sha == op["merged"]["merge_sha"])

        def local_authority():
            require(not self.interrupted() and op["owner"] == self.j.generation)
            require(self.permits(op))

        def before_switch():
            # Preparation can outlive the authority that permitted the merge.
            local_authority()
            self.tracker.validate(self.b)
            require(self.tracker.get_issue(self.b, op["id"]) == issue)
            local_authority()
            return local_authority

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
            or not separate_writer(self.b)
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
            require_writer(self.b)
            if self.routes:
                self.tracker.validate_team(self.b)
            else:
                self.tracker.validate(self.b)
            self.j.scan(
                self.tracker, self.b, window=self.window,
                authorized=lambda: not self.interrupted(),
                **(dict(routes=self.config.get("routes", ()), ordinary_after=self.config.get("ordinary_after"))
                   if self.routes or "ordinary_after" in self.config else {}),
            )
            if self.window is not None:
                # Pin only a server-time and journal-validated selection.
                # A rejected operation pair must remain correctable.
                self.accepted_window = self.window
        except Exception:
            self.revoke()
            raise
        if after_scan and not getattr(self.window, "continuations", ()):
            after_scan()

    def permits(self, op):
        return separate_writer(self.b) and permitted(self.window, op, self.j.generation)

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
            if not self.permits(op):
                continue
            if not retry_ready(self, op, time.time()):
                continue
            try:
                # Re-read before each consequential boundary. Yield after a
                # local build so discovery can run again before publication.
                for _ in range(12):
                    if self.interrupted():
                        return
                    previous = op["stage"]
                    # Only the primary repository owns the release pointer.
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
        op.pop("recovery_wait", None)
        if op["stage"] == "build" and getattr(exc, "recovery_wait", None):
            op["recovery_wait"] = exc.recovery_wait
        op["retry_at"] = time.time() + retry_delay(op)
        self.j.save(op)
        self.j.event(
            op,
            stage=op["stage"],
            outcome=op["error"],
            retry_at=op["retry_at"],
            action="recheck_original",
        )
