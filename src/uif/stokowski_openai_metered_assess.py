"""Explicitly authorized local-budget OpenAI assessment. Never claims grant-only."""
from __future__ import annotations

import asyncio
import base64
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import os
import stat
from http.client import HTTPSConnection
import json
from pathlib import Path
import re
from typing import Callable

from .native_model_adapter import (ModelResult, OpenAIAssessTerminalFailure, TurnKey,
                                   Unavailable, UnconfirmedTurn)
from .openai_quota_admission import ApiRoute
from .stokowski_native_provider_runner import ModelCall, NativeStage
from .stokowski_openai_assess_owner_store import ResponsesOriginalStore, _ids
from .stokowski_openai_assess_owner_transport import (
    _read, _reply, _reply_wire, _request, _request_wire, _verify_peer, _write,
)
from .stokowski_openai_responses_sender import (
    ENDPOINT, ResponsesReply, ResponsesRequest, _completed_response,
)

LOCAL_CAP_MICROUSD = 1_000_000
MAX_OUTPUT_TOKENS = 8192
MAX_BODY = 1024 * 1024
MAX_SECONDS = 120
# 2026-12-09 AEDT readback, Standard global, full long-context bound.
# https://developers.openai.com/api/docs/models/gpt-6-luna
# https://developers.openai.com/api/docs/pricing
# NanoUSD/token. Count maximum published input AND maximum 12h cache write
# additively, plus max billable reasoning/output; do not rely on actual token
# estimates, caches, a grant, a discount or the provider checkout stopping.
PRICE_BOUNDS = {"gpt-6-luna": (1_050_000, 200, 500, 750)}
PRICE_EVIDENCE_SHA256 = sha256(json.dumps(
    PRICE_BOUNDS, sort_keys=True, separators=(",", ":")).encode("ascii")).hexdigest()
_SHA = re.compile(r"[a-f0-9]{64}")
_ISSUE = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")
_INVOCATION = re.compile(r"[A-Za-z0-9_-]{1,240}")
_SCHEMA = """
CREATE TABLE IF NOT EXISTS metered_usage_day (
  attempt_key TEXT PRIMARY KEY REFERENCES original(attempt_key),
  reserve_utc_day TEXT NOT NULL,
  terminal_utc_day TEXT
) STRICT;
CREATE INDEX IF NOT EXISTS metered_usage_day_read ON metered_usage_day(reserve_utc_day);
CREATE TABLE IF NOT EXISTS metered_original_model (
  attempt_key TEXT PRIMARY KEY REFERENCES original(attempt_key),
  model TEXT NOT NULL
) STRICT;
"""


def utcnow():
    return datetime.now(timezone.utc)


def metered_max_microusd(model, max_output_tokens):
    if (model not in PRICE_BOUNDS or type(max_output_tokens) is not int
            or not 16 <= max_output_tokens <= MAX_OUTPUT_TOKENS):
        raise Unavailable("Model or output bound has no approved daily quote")
    max_input, input_nanos, cache_nanos, output_nanos = PRICE_BOUNDS[model]
    return (max_input * (input_nanos + cache_nanos) + max_output_tokens * output_nanos + 999) // 1000


def metered_body(model, prompt, output):
    if (type(prompt) is not str or not prompt.strip() or len(prompt) > MAX_BODY
            or type(output) is not int or not 16 <= output <= MAX_OUTPUT_TOKENS):
        raise Unavailable("Exact bounded plain-text assessment required")
    body=json.dumps({"model":model, "input":prompt, "max_output_tokens":output,
                     "store":False, "stream":False, "service_tier":"default"}).encode("ascii")
    if not 0 < len(body) <= MAX_BODY:
        raise Unavailable("Assessment exceeds protected owner body limit")
    return body


def metered_quote(req):
    if (type(req) is not ResponsesRequest or type(req.turn) is not TurnKey
            or type(req.route) is not ApiRoute or req.route.operation != "responses.create"
            or req.method != "POST" or req.endpoint != ENDPOINT
            or (req.turn.stage, req.turn.runner, req.turn.model) != ("assess", "responses", req.route.model)
            or type(req.turn.issue_id) is not str or not _ISSUE.fullmatch(req.turn.issue_id)
            or type(req.turn.invocation) is not str or not _INVOCATION.fullmatch(req.turn.invocation)
            or type(req.turn.run) is not int or req.turn.run < 1
            or type(req.turn.attempt) is not int or req.turn.attempt < 0
            or type(req.deadline) is not datetime or req.deadline.tzinfo is not timezone.utc
            or type(req.body) is not bytes or not 0 < len(req.body) <= MAX_BODY):
        raise Unavailable("Not an exact eligible OpenAI assessment original")
    try:
        body = json.loads(req.body)
        if (type(body) is not dict or set(body) != {"model","input","max_output_tokens","store","stream","service_tier"}
                or body["model"] != req.route.model or body["store"] is not False
                or body["stream"] is not False or body["service_tier"] != "default"
                or metered_body(req.route.model, body["input"], body["max_output_tokens"]) != req.body):
            raise ValueError("noncanonical payload")
    except (TypeError, ValueError, KeyError):
        raise Unavailable("Unapproved OpenAI request shape") from None
    return metered_max_microusd(req.route.model, body["max_output_tokens"])


@dataclass(frozen=True)
class MeteredNativeProof:
    scope_sha256: str
    claim_receipt_sha256: str
    retained_intent_sha256: str

    def __post_init__(self):
        if any(type(x) is not str or _SHA.fullmatch(x) is None for x in (
                self.scope_sha256, self.claim_receipt_sha256, self.retained_intent_sha256)):
            raise ValueError("Exact real Native proof digests required")


@dataclass(frozen=True)
class MeteredAssessAdmission:
    request: ResponsesRequest
    claim_receipt_sha256: str
    scope_sha256: str
    approved_max_output_tokens: int


class MeteredResponsesLedger(ResponsesOriginalStore):
    """Same exact original store, distinct approved metered liability ledger."""

    def __init__(self, directory: Path, *, now=utcnow):
        # The base object's included methods are not used or exposed on this
        # transport. No synthetic credit evidence or alternate policy fallback.
        async def not_included(_):
            return None
        super().__init__(directory, observe_admitted_original=not_included,
                         resolve_owner_credential=lambda _: None, now=now)
        with self._open() as db:
            db.executescript(_SCHEMA)

    @staticmethod
    def _day(now):
        return now.date().isoformat()

    def _check_clock(self, req):
        now = self.now()
        if (type(now) is not datetime or now.tzinfo is not timezone.utc
                or not now < req.deadline <= now + timedelta(seconds=MAX_SECONDS)
                or now.date() != req.deadline.date()):
            raise Unavailable("Assessment cannot reserve outside current UTC budget day")
        return now

    def _day_total(self, db, now):
        day = self._day(now)
        # An unresolved send may eventually be charged on a later day. Count
        # it across rollover; terminal results count reserve/terminal day but
        # are never refunded against already-used allowance.
        return int(db.execute("""
            SELECT COALESCE(SUM(o.upper_microusd),0)
            FROM original o JOIN metered_usage_day d USING (attempt_key)
            WHERE o.state <> 'no-start' AND
                (o.state <> 'reserved' OR o.deadline > ?) AND
                (d.reserve_utc_day = ? OR d.terminal_utc_day = ? OR o.state = 'entered')
            """, (now.timestamp(),day,day)).fetchone()[0])

    def budget(self, *, now=None):
        now = self.now() if now is None else now
        with self._open() as db:
            total = self._day_total(db,now)
        return {"policy":"foo-openai-assess-usd1-utc-day/1",
                "utc_day":self._day(now), "remaining_microusd":max(0,LOCAL_CAP_MICROUSD-total),
                "observed_at":now.isoformat(),
                "price_evidence_sha256":PRICE_EVIDENCE_SHA256, "models":sorted(PRICE_BOUNDS)}

    def reserve_metered(self, req):
        upper, (key, original) = metered_quote(req), _ids(req)
        with self._mutation() as db:
            now = self._check_clock(req)
            db.execute("UPDATE original SET state='no-start' WHERE state='reserved' AND deadline<=?",
                       (now.timestamp(),))
            row = self._row(db, key)
            if row is not None:
                day = db.execute("SELECT reserve_utc_day FROM metered_usage_day WHERE attempt_key=?",
                                 (key,)).fetchone()
                if row[:3] != (original,upper,"reserved") or day != (self._day(now),):
                    raise Unavailable("Native original already entered, expired, or changed")
                # A matching exact reservation made before this schema upgrade
                # can be backfilled from the authenticated original request.
                db.execute("INSERT OR IGNORE INTO metered_original_model VALUES(?,?)",
                           (key, req.route.model))
                return upper, original
            if self._day_total(db,now)+upper > LOCAL_CAP_MICROUSD:
                raise Unavailable("Foo OpenAI USD 1 daily allowance exhausted")
            db.execute("""INSERT INTO original
                (attempt_key, request_sha256, organization, project, deadline, upper_microusd, state)
                VALUES(?,?,?,?,?,?,'reserved')""",
                (key, original, req.route.organization, req.route.project, req.deadline.timestamp(), upper))
            db.execute("INSERT INTO metered_usage_day VALUES(?,?,NULL)",(key,self._day(now)))
            db.execute("INSERT INTO metered_original_model VALUES(?,?)", (key, req.route.model))
        return upper, original

    def mark_metered_entered(self, req, upper):
        key, original = _ids(req)
        with self._mutation() as db:
            now = self._check_clock(req)
            row = self._row(db,key)
            day = db.execute("SELECT reserve_utc_day FROM metered_usage_day WHERE attempt_key=?",
                             (key,)).fetchone()
            if (row is None or row[:3] != (original,upper,"reserved")
                    or day != (self._day(now),) or self._day_total(db,now)>LOCAL_CAP_MICROUSD):
                return False
            return db.execute(
                "UPDATE original SET state='entered' WHERE attempt_key=? AND state='reserved'",
                (key,)).rowcount == 1

    def retain_metered(self, reply):
        req = reply.request
        _reply_wire(reply, req)  # validates status, exact request and bounded private body
        key, original = _ids(req)
        with self._mutation() as db:
            changed = db.execute(
                "UPDATE original SET state='terminal',status=?,body=?,body_sha256=? "
                "WHERE attempt_key=? AND request_sha256=? AND state='entered'",
                (reply.http_status, reply.body, sha256(reply.body).hexdigest(), key,original)).rowcount
            if changed != 1:
                raise Unavailable("Exact OpenAI assessment HTTP receipt could not be retained")
            db.execute("UPDATE metered_usage_day SET terminal_utc_day=? WHERE attempt_key=?",
                       (self._day(self.now()),key))


def metered_request_sha256(req):
    metered_quote(req)
    return _ids(req)[1]


def bind_core_proof_spool(*, directory: Path, core_uid: int, reader_gid: int, current_core_pid, route):
    """Use the actual Core-published immutable proof receipt, not caller claims."""
    if (not directory.is_absolute() or type(core_uid) is not int or type(reader_gid) is not int
            or not callable(current_core_pid) or type(route) is not ApiRoute):
        raise ValueError("Enrolled Core receipt spool required")

    async def resolve(req, proof):
        if req.route != route or type(proof) is not MeteredNativeProof:
            return None
        pid=current_core_pid()
        if type(pid) is not int or pid <= 1 or not utcnow() < req.deadline:
            return None
        root=os.open(directory,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            inode=os.fstat(root)
            if (not stat.S_ISDIR(inode.st_mode) or (inode.st_uid,inode.st_gid)!=(core_uid,reader_gid)
                    or inode.st_mode & 0o027):
                raise Unavailable("Native proof spool ownership changed")
            fd=os.open(proof.retained_intent_sha256+".json",
                       os.O_RDONLY|os.O_NONBLOCK|os.O_NOFOLLOW,dir_fd=root)
            try:
                info=os.fstat(fd)
                if (not stat.S_ISREG(info.st_mode) or (info.st_uid,info.st_gid)!=(core_uid,reader_gid)
                        or info.st_mode & 0o037 or info.st_nlink!=1 or not 1<=info.st_size<=8192):
                    raise Unavailable("Native proof receipt custody unavailable")
                raw=os.read(fd,8193)
                if len(raw)!=info.st_size:
                    raise Unavailable("Native proof receipt changed")
            finally:
                os.close(fd)
        finally:
            os.close(root)
        supplied=json.loads(raw)
        if type(supplied) is not dict:
            return None
        max_output=supplied.get("approved_max_output_tokens")
        expected={
            "schema":"uif.foo.openai-metered-assess-admission/1", **asdict(proof),
            "request_sha256":metered_request_sha256(req),
            "body_sha256":sha256(req.body).hexdigest(), "core_pid":pid,
            "deadline":req.deadline.isoformat(), "approved_max_output_tokens":max_output,
        }
        if supplied!=expected or type(max_output) is not int or not 16<=max_output<=MAX_OUTPUT_TOKENS:
            return None
        return MeteredAssessAdmission(req,proof.claim_receipt_sha256,proof.scope_sha256,max_output)

    return resolve


def _check_admission(admitted, req, proof):
    output = json.loads(req.body)["max_output_tokens"]
    if (type(admitted) is not MeteredAssessAdmission or admitted.request != req
            or admitted.scope_sha256 != proof.scope_sha256
            or admitted.claim_receipt_sha256 != proof.claim_receipt_sha256
            or type(admitted.approved_max_output_tokens) is not int
            or not output <= admitted.approved_max_output_tokens <= MAX_OUTPUT_TOKENS):
        raise Unavailable("Current authoritative Native provider admission unavailable")


def _send_and_retain(store, req, key):
    # Standalone fixed HTTPS transport, no redirects, retries, tools, or
    # policy substitution. Persist even if the caller stops waiting.
    timeout=(req.deadline-store.now()).total_seconds()
    if not 0 < timeout <= MAX_SECONDS:
        raise Unavailable("Marked OpenAI assessment deadline expired")
    conn=HTTPSConnection("api.openai.com",timeout=timeout)
    try:
        conn.request("POST","/v1/responses",body=req.body,headers={
            "Authorization":"Bearer "+key,"Content-Type":"application/json",
            "OpenAI-Organization":req.route.organization,"OpenAI-Project":req.route.project})
        http=conn.getresponse()
        body=http.read(MAX_BODY+1)
        if len(body)>MAX_BODY:
            raise Unavailable("Marked OpenAI result exceeded retention bounds")
        reply=ResponsesReply(req,http.status,body)
    finally:
        conn.close()
    store.retain_metered(reply)
    return reply


def bind_metered_owner_connection(*, core_uid, current_core_pid, resolve_admitted,
                                  store, resolve_owner_credential, enrolled_route=None,
                                  enrolled_routes=None):
    if enrolled_routes is None and type(enrolled_route) is ApiRoute:
        enrolled_routes = (enrolled_route,)
    elif enrolled_route is not None:
        raise ValueError("Use exactly one dedicated owner enrollment form")
    if (type(store) is not MeteredResponsesLedger or type(enrolled_routes) is not tuple
            or not 0 < len(enrolled_routes) <= 128 or not all(map(callable, (
            current_core_pid, resolve_admitted, resolve_owner_credential)))
            or any(type(route) is not ApiRoute or route.operation != "responses.create"
                   or type(route.model) is not str or route.model not in PRICE_BOUNDS
                   or type(route.credential_epoch) is not str or not _SHA.fullmatch(route.credential_epoch)
                   or not all(type(value) is str and value for value in (route.organization, route.project))
                   for route in enrolled_routes)):
        raise ValueError("Dedicated metered owner inputs not enrolled")
    first = enrolled_routes[0]
    if (len({route.model for route in enrolled_routes}) != len(enrolled_routes)
            or any((route.organization, route.project, route.credential_epoch)
                   != (first.organization, first.project, first.credential_epoch)
                   for route in enrolled_routes)):
        raise ValueError("Dedicated metered routes must share exact account, project and epoch")
    routes = {route.model: route for route in enrolled_routes}

    def current_key(route):
        try:
            key = resolve_owner_credential(route)
        except (Unavailable, OSError, ValueError, TypeError, KeyError):
            key = None
        if type(key) is not str or not re.fullmatch(r"[A-Za-z0-9_-]{16,512}", key):
            raise Unavailable("Dedicated metered credential unavailable")
        return key

    def model_status(route, now, until, daily):
        try:
            current_key(route)
        except Unavailable:
            credential_ready = False
        else:
            credential_ready = True
        return {**daily, "models": sorted(routes), "model": route.model,
                "credential_epoch": route.credential_epoch,
                "at": now.timestamp(), "until": until.timestamp(),
                "daily_limit_microusd": LOCAL_CAP_MICROUSD,
                "usable": credential_ready and now < until and
                    daily["remaining_microusd"] >= metered_max_microusd(route.model, 16)}

    async def handle(reader, writer):
        try:
            _verify_peer(writer,core_uid,current_core_pid())
            async with asyncio.timeout(5):
                frame=await _read(reader)
                if frame in ({"action":"budget"},{"action":"model-set"}):
                    now=store.now()
                    daily=store.budget(now=now)
                    until=min(now+timedelta(seconds=30),
                              (now+timedelta(days=1)).replace(hour=0,minute=0,second=0,microsecond=0))
                    if frame["action"] == "budget":
                        row = model_status(first, now, until, daily)
                        response = {"budget": row}
                    else:
                        response = {"models": [model_status(route, now, until, daily)
                                               for _, route in sorted(routes.items())]}
                    _verify_peer(writer,core_uid,current_core_pid())
                    await _write(writer, response)
                    return
                if (type(frame) is dict and set(frame) == {"action", "attempt_key", "original", "model"}
                        and frame["action"] == "observe-original"):
                    attempt, original, model = frame["attempt_key"], frame["original"], frame["model"]
                    if (not all(type(x) is str and _SHA.fullmatch(x) for x in (attempt, original))
                            or type(model) is not str or not 0 < len(model) <= 256):
                        raise Unavailable("Exact retained original required")
                    # Historic owner model binding is written with the original.
                    # Pre-upgrade rows without this evidence retain their legacy
                    # active-route check. Observation never reserves or resends.
                    with store._open() as db:
                        row = db.execute(
                            "SELECT o.status,o.body,o.body_sha256,m.model FROM original o "
                            "LEFT JOIN metered_original_model m USING(attempt_key) "
                            "WHERE o.attempt_key=? AND o.request_sha256=? AND o.organization=? AND o.project=? "
                            "AND o.state='terminal'",
                            (attempt, original, first.organization, first.project),
                        ).fetchone()
                    observed = None
                    if row is not None:
                        status, body, checksum, retained_model = row
                        if type(body) is not bytes or sha256(body).hexdigest() != checksum:
                            raise Unavailable("Retained HTTP outcome integrity mismatch")
                        bound = retained_model == model if retained_model is not None else model in routes
                        if not bound and retained_model is None and status == 200:
                            # Pre-upgrade terminal success has provider-authored
                            # model evidence; the consumer still validates the
                            # complete response and the exact Native locator.
                            try:
                                envelope = json.loads(body)
                            except (UnicodeError, ValueError):
                                envelope = None
                            bound = (type(envelope) is dict and envelope.get("object") == "response"
                                     and envelope.get("status") == "completed"
                                     and envelope.get("model") == model)
                        if bound:
                            observed = {"http_status": status, "body": base64.b64encode(body).decode("ascii")}
                    _verify_peer(writer,core_uid,current_core_pid())
                    await _write(writer, {"original": original, "observed": observed})
                    return
                if type(frame) is not dict or frame.get("action") not in ("reserve-metered","observe"):
                    raise ValueError("Metered operation shape")
                req=_request(frame["request"])
                if req.route != routes.get(req.route.model):
                    raise Unavailable("Request route is not enrolled at this owner")
                metered_quote(req)
                if frame["action"]=="observe" and set(frame)=={"action","request"}:
                    prior=await store.read_original(req)
                    await _write(writer,{"observed":None if prior is None else _reply_wire(prior,req)})
                    return
                if frame["action"]!="reserve-metered" or set(frame)!={"action","request","proof"}:
                    raise ValueError("Metered reserve shape")
                proof=MeteredNativeProof(**frame["proof"])
                _check_admission(await resolve_admitted(req,proof),req,proof)
                current_key(req.route)  # Check the exact local credential before reserving budget.
                upper, original=store.reserve_metered(req)
                await _write(writer,{"upper_microusd":upper,"original_sha256":original})
            async with asyncio.timeout((req.deadline-store.now()).total_seconds()):
                if await _read(reader)!={"action":"send-original"}:
                    return
                _verify_peer(writer,core_uid,current_core_pid())
                _check_admission(await resolve_admitted(req,proof),req,proof)
                key=current_key(req.route)
                if not store.mark_metered_entered(req,upper):
                    raise Unavailable("Original no longer owns a metered reservation")
                retained=await asyncio.to_thread(_send_and_retain,store,req,key)
                await _write(writer,{"reply":_reply_wire(retained,req)})
        except (Unavailable,TimeoutError,OSError,ValueError,TypeError,KeyError,EOFError):
            # Never infer an absent HTTP effect from an interrupted connection.
            return
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass
    return handle


def _native_assess_report(text):
    value=text.strip()
    if value.startswith("\x60\x60\x60"):
        prefix="\x60\x60\x60json\n"
        suffix="\n\x60\x60\x60"
        if not value.startswith(prefix) or not value.endswith(suffix):
            raise ValueError("Assessment must be one whole fenced JSON report")
        value=value[len(prefix):-len(suffix)]
    parsed=json.loads(value)
    if type(parsed) is not dict:
        raise ValueError("Native assessment result must be a report")
    return parsed


def bind_metered_core_sender(*, socket_path, owner_uid, current_owner_pid, route,
                             max_output_tokens, deadline, expected_body_sha256, read_proof):
    if (type(route) is not ApiRoute or route.model not in PRICE_BOUNDS
            or type(expected_body_sha256) is not str or not _SHA.fullmatch(expected_body_sha256)
            or not callable(current_owner_pid) or not callable(read_proof)):
        raise ValueError("Exact metered candidate is not enrolled")

    async def invoke(call):
        if type(call) is not ModelCall or type(call.stage) is not NativeStage or not callable(call.assert_current):
            raise Unavailable("Current Native assessment call required")
        stage, turn = call.stage, call.turn
        if ((stage.role,stage.stage,stage.permission_mode)!=("assess","assess","plan")
                or (turn.issue_id,turn.stage,turn.run,turn.attempt)
                != (stage.issue_id,stage.stage,stage.run,stage.attempt)):
            raise Unavailable("Metered route does not bind Native assessment stage")
        body=metered_body(route.model,call.prompt,max_output_tokens)
        if sha256(body).hexdigest()!=expected_body_sha256:
            raise Unavailable("Original assessment body differs from preselection")
        req=ResponsesRequest(turn,route,deadline,body)
        upper=metered_quote(req)
        await call.assert_current()
        proof=await read_proof(call,req)
        if type(proof) is not MeteredNativeProof or proof.scope_sha256!=stage.scope_sha256:
            raise Unavailable("Native approval proof not current")
        retain = getattr(call, "retain_assess_request", None)
        if retain is not None:
            attempt_key, original = _ids(req)
            await retain({"schema": "uif.openai-metered-assess.original/1",
                          "operation": turn.invocation, "attempt_key": attempt_key,
                          "original": original, "model": route.model,
                          "max_output_tokens": max_output_tokens})
        sent=False
        try:
            async with asyncio.timeout((deadline-utcnow()).total_seconds()):
                reader,writer=await asyncio.open_unix_connection(socket_path)
                try:
                    _verify_peer(writer,owner_uid,current_owner_pid())
                    await _write(writer,{"action":"reserve-metered","request":_request_wire(req),
                                         "proof":asdict(proof)})
                    expected={"upper_microusd":upper,"original_sha256":_ids(req)[1]}
                    if await _read(reader)!=expected:
                        raise Unavailable("Metered assessment wasn't reserved")
                    await call.assert_current()
                    sent=True
                    await _write(writer,{"action":"send-original"})
                    response=await _read(reader)
                    if type(response) is not dict or set(response)!={"reply"}:
                        raise UnconfirmedTurn("Metered assessment outcome unconfirmed")
                    payload=_reply(response["reply"],req)
                    if json.loads(payload.body).get("service_tier") != "default":
                        raise UnconfirmedTurn("Provider did not confirm priced Standard processing")
                    receipt,text=_completed_response(req,payload,max_output_tokens)
                    report=_native_assess_report(text)
                    await call.assert_current()
                    return ModelResult(turn,receipt,"\x60\x60\x60json\n"+json.dumps(report)+"\n\x60\x60\x60")
                finally:
                    writer.close()
                    try:
                        await writer.wait_closed()
                    except OSError:
                        pass
        except asyncio.CancelledError:
            raise
        except Exception:
            if sent:
                raise UnconfirmedTurn("Metered assessment original must be observed; never replay") from None
            raise
    return invoke


async def read_metered_budget(*, socket_path, owner_uid, current_owner_pid):
    async with asyncio.timeout(5):
        reader,writer=await asyncio.open_unix_connection(socket_path)
        try:
            _verify_peer(writer,owner_uid,current_owner_pid())
            await _write(writer,{"action":"budget"})
            result=await _read(reader)
            if type(result) is not dict or set(result)!={"budget"}:
                raise Unavailable("Owner budget readback unavailable")
            return result["budget"]
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass


async def read_metered_model_set(*, socket_path, owner_uid, current_owner_pid):
    """Read one complete authenticated observation without reserving or sending."""
    async with asyncio.timeout(5):
        reader,writer=await asyncio.open_unix_connection(socket_path)
        try:
            _verify_peer(writer,owner_uid,current_owner_pid())
            await _write(writer,{"action":"model-set"})
            result=await _read(reader)
            _verify_peer(writer,owner_uid,current_owner_pid())
            if type(result) is not dict or set(result)!={"models"} or type(result["models"]) is not list:
                raise Unavailable("Owner model set readback unavailable")
            rows=result["models"]
            if not 0 < len(rows) <= 128 or any(type(row) is not dict for row in rows):
                raise Unavailable("Owner model set is malformed")
            names=[row.get("model") for row in rows]
            if (not all(type(name) is str for name in names) or names!=sorted(set(names))
                    or any(row.get("models")!=names for row in rows)):
                raise Unavailable("Owner model set is incomplete")
            return tuple(rows)
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass

def _terminal_assess_failure(reply, locator, turn):
    status = reply.http_status
    if 300 <= status <= 599:
        reason = "http-error"
    elif status == 200:
        try:
            envelope = json.loads(reply.body)
        except (UnicodeError, ValueError):
            return None
        if (type(envelope) is not dict or envelope.get("object") != "response"
                or envelope.get("model") != locator["model"]
                or envelope.get("service_tier") != "default"
                or type(envelope.get("id")) is not str
                or re.fullmatch(r"resp_[A-Za-z0-9_-]{1,200}", envelope["id"]) is None
                or envelope.get("status") not in {"failed", "incomplete"}):
            return None
        reason = "provider-" + envelope["status"]
    else:
        return None
    return OpenAIAssessTerminalFailure(turn, locator["attempt_key"], locator["original"], status,
                                       sha256(reply.body).hexdigest(), reason)


async def observe_metered_assess_original(*, socket_path, owner_uid, current_owner_pid, locator, turn):
    """Read one exact terminal Assess outcome without resending its prompt."""
    if (type(locator) is not dict or set(locator) != {
            "schema", "operation", "attempt_key", "original", "model", "max_output_tokens"}
            or locator["schema"] != "uif.openai-metered-assess.original/1"
            or type(turn) is not TurnKey
            or (turn.stage, turn.runner, turn.model, turn.invocation)
               != ("assess", "responses", locator["model"], locator["operation"])
            or locator["attempt_key"] != sha256(json.dumps(
                [turn.issue_id, turn.stage, turn.run, turn.attempt],
                sort_keys=True, separators=(",", ":")).encode("ascii")).hexdigest()
            or type(locator["original"]) is not str or not _SHA.fullmatch(locator["original"])
            or type(locator["max_output_tokens"]) is not int
            or not 16 <= locator["max_output_tokens"] <= MAX_OUTPUT_TOKENS):
        raise Unavailable("Exact retained Responses locator required")
    async with asyncio.timeout(5):
        reader, writer = await asyncio.open_unix_connection(socket_path)
        try:
            _verify_peer(writer, owner_uid, current_owner_pid())
            await _write(writer, {"action": "observe-original", "attempt_key": locator["attempt_key"],
                                  "original": locator["original"], "model": locator["model"]})
            response = await _read(reader)
            _verify_peer(writer, owner_uid, current_owner_pid())
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass
    if (type(response) is not dict or set(response) != {"original", "observed"}
            or response["original"] != locator["original"]):
        raise Unavailable("Retained result does not identify the exact original")
    row = response["observed"]
    if row is None:
        return None
    # Response validation uses the model and bounded output. This descriptor
    # has no credential, prompt or sender and is never used as an API request.
    proof_only = ResponsesRequest(turn, ApiRoute("", "", "", turn.model, "responses.create"),
                                  utcnow(), b"")
    reply = _reply(row, proof_only)
    failure = _terminal_assess_failure(reply, locator, turn)
    if failure is not None:
        return failure
    if json.loads(reply.body).get("service_tier") != "default":
        raise Unavailable("Provider did not confirm priced Standard processing")
    receipt, content = _completed_response(proof_only, reply, locator["max_output_tokens"])
    report = _native_assess_report(content)
    return ModelResult(turn, receipt, "\x60\x60\x60json\n"+json.dumps(report)+"\n\x60\x60\x60")
