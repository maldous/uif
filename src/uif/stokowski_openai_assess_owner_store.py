"""Dedicated holder for exact, already admitted OpenAI assessment originals.

This owner store does not admit Native work, infer balances, fabricate included
credit evidence, or issue releases for charges. A trusted site supplies the
existing admitted original and authenticated current credit/price observation.
"""
from contextlib import asynccontextmanager, contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import stat

from .native_model_adapter import Unavailable
from .openai_quota_admission import ApiCreditEvidence, allows_openai_api
from .stokowski_openai_responses_owner import OwnerBinding, OwnerReservation
from .stokowski_openai_responses_sender import ResponsesReply, ResponsesRequest


@dataclass(frozen=True)
class AdmittedAssessmentOriginal:
    request: ResponsesRequest
    evidence: ApiCreditEvidence
    request_upper_microusd: int
    # Any unsettled liability not represented in this dedicated store. The
    # upstream authenticated evidence producer, not a request caller, supplies it.
    other_unsettled_upper_microusd: int


_SCHEMA = """
CREATE TABLE IF NOT EXISTS original (
  attempt_key TEXT PRIMARY KEY,
  request_sha256 TEXT NOT NULL UNIQUE,
  organization TEXT NOT NULL,
  project TEXT NOT NULL,
  deadline REAL NOT NULL,
  upper_microusd INTEGER NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('reserved','entered','terminal','no-start')),
  status INTEGER,
  body BLOB,
  body_sha256 TEXT
) STRICT;
CREATE INDEX IF NOT EXISTS openai_reserved_project ON original(organization, project, state);
"""


def _sha(obj):
    return sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("ascii")).hexdigest()


def _ids(req):
    # A different route/model/key/body must not open another send for the
    # same Native assess attempt. Operation ID is part of the original digest.
    t = req.turn
    return _sha([t.issue_id, t.stage, t.run, t.attempt]), _sha({
        "turn": asdict(t), "route": asdict(req.route), "deadline": req.deadline.isoformat(),
        "body_sha256": sha256(req.body).hexdigest(), "method": req.method, "endpoint": req.endpoint,
    })


class ResponsesOriginalStore:
    def __init__(self, directory, *, observe_admitted_original, resolve_owner_credential,
                 now=lambda: datetime.now(timezone.utc)):
        directory = Path(directory)
        info = directory.stat(follow_symlinks=False)
        if (not directory.is_absolute() or not stat.S_ISDIR(info.st_mode)
                or info.st_uid != os.getuid() or info.st_mode & 0o077
                or not all(map(callable, (observe_admitted_original, resolve_owner_credential, now)))):
            raise ValueError("Dedicated state directory and enrolled owner inputs required")
        self.path = directory / "responses-originals.sqlite"
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            f = os.fstat(fd)
            if not stat.S_ISREG(f.st_mode) or f.st_uid != os.getuid() or f.st_mode & 0o077:
                raise ValueError("Unsafe original ledger")
        finally:
            os.close(fd)
        self.observe_admitted_original = observe_admitted_original
        self.resolve_owner_credential = resolve_owner_credential
        self.now = now
        with self._open() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(_SCHEMA)

    @contextmanager
    def _open(self):
        db = sqlite3.connect(self.path, timeout=2.5, isolation_level=None)
        try:
            db.execute("PRAGMA synchronous=FULL")
            yield db
        finally:
            db.close()

    @contextmanager
    def _mutation(self):
        with self._open() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise

    @staticmethod
    def _row(db, key):
        return db.execute(
            "SELECT request_sha256,upper_microusd,state,status,body,body_sha256 FROM original WHERE attempt_key=?",
            (key,),
        ).fetchone()

    @staticmethod
    def _held(db, req, key, now):
        # Only a reservation for which durable state proves send never
        # entered may expire without an upstream observation.
        db.execute("UPDATE original SET state='no-start' WHERE state='reserved' AND deadline<=?",
                   (now.timestamp(),))
        value = db.execute(
            "SELECT COALESCE(SUM(upper_microusd),0) FROM original "
            "WHERE organization=? AND project=? AND attempt_key<>? AND state<>'no-start'",
            (req.route.organization, req.route.project, key),
        ).fetchone()[0]
        return int(value)

    async def _admitted(self, req):
        if (type(req) is not ResponsesRequest or req.turn.stage != "assess"
                or req.turn.runner != "responses" or req.route.operation != "responses.create"
                or type(req.body) is not bytes or not 0 < len(req.body) <= 1024 * 1024):
            raise Unavailable("Only exact ordinary assessment originals are accepted")
        admitted = await self.observe_admitted_original(req)
        if (type(admitted) is not AdmittedAssessmentOriginal or admitted.request != req
                or type(admitted.evidence) is not ApiCreditEvidence or admitted.evidence.route != req.route
                or type(admitted.request_upper_microusd) is not int or admitted.request_upper_microusd < 1
                or type(admitted.other_unsettled_upper_microusd) is not int
                or admitted.other_unsettled_upper_microusd < 0):
            raise Unavailable("Current authenticated Native/credit binding unavailable")
        return admitted

    def _allowed(self, db, admitted, key, now):
        req = admitted.request
        held = admitted.other_unsettled_upper_microusd + self._held(db, req, key, now)
        if not allows_openai_api(req.route, admitted.evidence, intent="new", now=now,
                                 deadline=req.deadline, unsettled_upper_microusd=held,
                                 request_upper_microusd=admitted.request_upper_microusd):
            raise Unavailable("Existing OpenAI included-credit admission unavailable")
        return held

    async def resolve_spec(self, req):
        admitted = await self._admitted(req)
        return OwnerBinding(req.route, req.turn.issue_id, req.turn.run, req.turn.attempt,
                            sha256(req.body).hexdigest(), req.deadline, admitted.request_upper_microusd,
                            self.resolve_owner_credential, self.reserve_original, self.now)

    @asynccontextmanager
    async def reserve_original(self, req):
        admitted = await self._admitted(req)
        k, original = _ids(req)
        upper = admitted.request_upper_microusd
        with self._mutation() as db:
            now = self.now()
            held = self._allowed(db, admitted, k, now)
            row = self._row(db, k)
            if row is None:
                db.execute(
                    "INSERT INTO original(attempt_key,request_sha256,organization,project,deadline,upper_microusd,state) "
                    "VALUES(?,?,?,?,?,?,'reserved')",
                    (k, original, req.route.organization, req.route.project, req.deadline.timestamp(), upper),
                )
            elif row[:3] != (original, upper, "reserved"):
                raise Unavailable("Native attempt already entered or original differs")

        async def mark_first_send(actual):
            if actual != req:
                return False
            current = await self._admitted(req)
            if current.request_upper_microusd != upper:
                return False
            with self._mutation() as db:
                self._allowed(db, current, k, self.now())
                return db.execute(
                    "UPDATE original SET state='entered' "
                    "WHERE attempt_key=? AND request_sha256=? AND state='reserved'",
                    (k, original),
                ).rowcount == 1

        async def persist_response(reply):
            if (type(reply) is not ResponsesReply or reply.request != req
                    or type(reply.http_status) is not int or not 100 <= reply.http_status <= 599
                    or type(reply.body) is not bytes or len(reply.body) > 1024 * 1024):
                return False
            checksum = sha256(reply.body).hexdigest()
            with self._mutation() as db:
                row = self._row(db, k)
                if row == (original, upper, "terminal", reply.http_status, reply.body, checksum):
                    return True
                return db.execute(
                    "UPDATE original SET state='terminal',status=?,body=?,body_sha256=? "
                    "WHERE attempt_key=? AND request_sha256=? AND state='entered'",
                    (reply.http_status, reply.body, checksum, k, original),
                ).rowcount == 1

        yield OwnerReservation(req, admitted.evidence, held, upper, mark_first_send, persist_response)

    async def read_original(self, req):
        k, original = _ids(req)
        with self._open() as db:
            row = self._row(db, k)
        if row is None:
            return None
        if row[0] != original:
            raise Unavailable("Exact original differs from retained Native attempt")
        if row[2] != "terminal":
            return None
        if type(row[4]) is not bytes or sha256(row[4]).hexdigest() != row[5]:
            raise Unavailable("Retained HTTP outcome integrity mismatch")
        return ResponsesReply(req, row[3], row[4])
