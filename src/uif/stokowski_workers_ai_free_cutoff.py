"""Foo/UIF direct Workers Free cutoff + separate local 7500-neuron ceiling.

This is explicitly not a provider-wide 7500-neuron guarantee. No sampled
analytics, paid fallback, gateway or remote authority supplies this policy.
"""
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from hashlib import sha256
import asyncio
import json
import re
import socket
import struct
import subprocess
import time
from pathlib import Path
from functools import partial
from .handoff_store import digest
from .native_model_adapter import TurnKey, ModelResult, Unavailable, UnconfirmedTurn
from .provider_discovery import Adapter, NormalProviderDiscovery
from .provider_pool import PoolRequest, PoolSelection, ProviderRoute, RouteAvailability
from .stokowski_cloudflare.client import MODEL_RESERVATIONS, MAX_OUTPUT_TOKENS
from .stokowski_native_provider_runner import NativeStage, ModelCall, ReservedSender

POLICY = "uif.workers-free-cutoff.local-7500/1"
ACCOUNT = "ecc31e887c4ab56a99f0db62e9c7213a"
MODELS = frozenset(MODEL_RESERVATIONS)
PROJECT = "ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0"
WORKSPACE = "af4f493a-b39f-4eaf-a9b4-ed11debdf98c"
ADDRESS = "/run/uif-workers-free-assess/owner.sock"
UNIT = "uif-workers-free-assess.service"
LOCAL_MAX = 7_500_000
BILLING_BOUND = 10_000_000
MAX = 1024 * 1024
OPERATION = re.compile(r"[a-f0-9]{32,64}")
SHA = re.compile(r"[a-f0-9]{64}")
ISSUE = re.compile(r"UIF-[1-9][0-9]*")


def wire(v):
    return json.dumps(v, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def pid(unit):
    return int(subprocess.check_output(("/usr/bin/systemctl", "show", "--property=MainPID",
                                       "--value", unit), text=True, timeout=3).strip())


def peer(sock):
    return struct.unpack("iII", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[:2]


def recvn(s, n):
    if not 0 < n <= MAX:
        raise ValueError("Workers owner frame size")
    t = bytearray()
    while len(t) < n:
        b = s.recv(n-len(t))
        if not b:
            raise ValueError("Workers owner frame incomplete")
        t.extend(b)
    return bytes(t)


def read(s):
    return json.loads(recvn(s, struct.unpack("!I", recvn(s, 4))[0]))


def write(s, value):
    raw = wire(value)
    if not 0 < len(raw) <= MAX:
        raise ValueError("Workers owner frame size")
    s.sendall(struct.pack("!I", len(raw)) + raw)


def call_owner(uid, payload, timeout):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect(ADDRESS)
        expected = pid(UNIT)
        if expected <= 0 or peer(s) != (expected, uid):
            raise Unavailable("Workers AI owner is not current")
        write(s, payload)
        evidence = read(s)
        if pid(UNIT) != expected or peer(s) != (expected, uid):
            raise ValueError("Workers AI owner changed during response")
        return evidence


ORIGINAL_SCHEMA = "uif.workers-free-assess.original/1"


def _completed_original(result, original):
    return (type(result) is dict and set(result) == {"status", "original", "receipt", "text"}
            and result["status"] == "completed" and result["original"] == original
            and type(result["receipt"]) is str
            and re.fullmatch(r"[A-Za-z0-9_-]{1,256}", result["receipt"]) is not None
            and type(result["text"]) is str and bool(result["text"].strip()))


async def observe_original(uid, *, operation, original):
    """Read the exact owner receipt without arranging or replaying a send."""
    if (type(operation) is not str or not OPERATION.fullmatch(operation)
            or type(original) is not str or not SHA.fullmatch(original)):
        raise Unavailable("Workers AI original lacks exact retained identity")
    found = await asyncio.to_thread(call_owner, uid,
        {"action": "observe", "operation": operation, "original": original}, 5)
    return found if _completed_original(found, original) else None


@dataclass(frozen=True)
class Bound:
    route: ProviderRoute
    uid: int

    def adapter(self):
        async def fetch():
            try:
                return await asyncio.to_thread(call_owner, self.uid,
                    {"action":"status", "model":self.route.model}, 4)
            except (OSError, ValueError, subprocess.SubprocessError, Unavailable):
                return None

        def project(value, req):
            if (type(value) is not dict or type(req) is not PoolRequest
                or (req.key.workspace_id, req.key.project_id, req.repository, req.role, req.intent)
                != (WORKSPACE, PROJECT, "maldous/uif", "assess", "new")
                or self.route.route_id not in req.route_ids or value.get("policy") != POLICY
                or value.get("credential_epoch") != self.route.credential_epoch_sha256
                or value.get("model") != self.route.model or value.get("usable") is not True):
                return None
            return RouteAvailability(self.route, req, "available", value["at"], value["until"],
                                      digest(value), True, True, True)

        return Adapter(self.route, fetch, project)

    async def reserve_sender(self, stage, choice, review=None):
        if (review is not None or type(stage) is not NativeStage or type(choice) is not PoolSelection
            or (stage.stage, stage.role, stage.permission_mode) != ("assess", "assess", "plan")
            or not ISSUE.fullmatch(stage.issue_identifier) or not SHA.fullmatch(stage.scope_sha256)
            or stage.workspace != Path("/var/lib/uif-stokowski/native-core-workspaces/uif")/stage.issue_identifier
            or choice.route != self.route or type(choice.observation) is not RouteAvailability):
            return None
        selected = choice.observation.request
        operation = selected.operation_id
        if (not OPERATION.fullmatch(operation) or selected.key.issue_id != stage.issue_id
            or selected.scope_sha256 != stage.scope_sha256 or selected.intent != "new"):
            return None

        async def invoke(call):
            if (type(call) is not ModelCall or call.stage != stage or type(call.turn) is not TurnKey
                or not callable(call.assert_current)
                or call.turn != TurnKey(stage.issue_id, stage.stage, stage.run, stage.attempt,
                                        operation, self.route.client, self.route.model)
                or type(call.prompt) is not str or not call.prompt.strip()):
                raise Unavailable("Workers AI call differs from Native original")
            body = {"model":self.route.model, "messages":[{"role":"user","content":call.prompt}],
                    "max_tokens":MAX_OUTPUT_TOKENS, "stream":False}
            if len(wire(body)) > 128000:
                raise Unavailable("Workers AI request exceeds allowed size")
            payload = {"action":"submit", "policy":POLICY, "operation":operation, "issue":stage.issue_id,
                "identifier":stage.issue_identifier, "scope":stage.scope_sha256,
                "run":stage.run, "attempt":stage.attempt, "body":body}
            await call.assert_current()
            original = digest(payload)
            retain = getattr(call, "retain_assess_request", None)
            if retain is not None:
                await retain({"schema": ORIGINAL_SCHEMA, "operation": operation, "original": original})
            try:
                result = await asyncio.to_thread(call_owner, self.uid, payload, 65)
            except Exception:
                raise UnconfirmedTurn("Observe the same Workers AI original; do not replay") from None

            # Only this correlated owner response proves the original did not enter.
            if result == {"status": "declined_before_entry", "original": original}:
                raise Unavailable("Workers AI local budget or enrollment unavailable")
            try:
                if not _completed_original(result, original):
                    raise ValueError("Workers AI original terminal is unavailable")
                await call.assert_current()
                return ModelResult(call.turn, result["receipt"], result["text"])
            except Exception:
                # Losing current custody after the provider boundary is never no-start.
                raise UnconfirmedTurn("Observe the same Workers AI original; do not replay") from None

        return ReservedSender(stage, self.route.route_id, self.route.client,
                              self.route.model, operation, invoke, selected_route=self.route)


def compose(release, *, uid, credential_epoch, owner_sha):
    """Called on the existing assess release before bind_mixed_routing."""
    from dataclasses import replace
    ports = []
    owner = release.observe_owner
    for model in sorted(MODELS):
        route_id = "workers-free-assess-" + sha256(model.encode()).hexdigest()[:16]
        route = ProviderRoute(route_id, "cloudflare", "workers-ai", model, owner_sha,
            digest({"account_id":ACCOUNT}), credential_epoch,
            digest({"account_id":ACCOUNT,"model":model,"policy":POLICY}), WORKSPACE, PROJECT,
            "maldous/uif", frozenset({"assess"}))
        ports.append(Bound(route, uid))
    seen = release.discovery
    return replace(release, observe_owner=replace(owner, routes=(*owner.routes, *(p.route for p in ports))),
        discovery=NormalProviderDiscovery((*seen.adapters, *(p.adapter() for p in ports)),
            clock=seen.clock, interval=seen.interval, timeout=seen.timeout,
            diagnostics=seen.diagnostics), hosted=(*release.hosted, *((p.route,p.reserve_sender) for p in ports)))


def mount_owner_model_set(release, *, roster, uid, credential_epoch, owner_sha):
    """Mount the current protected Workers Assess account; no inference here."""
    from .stokowski_dynamic_roster import ProviderEnrollment
    from .stokowski_mounted_assessment_feed import (
        QualifiedAssessmentOwnerRow, mount_dynamic_assessment_owner,
    )
    from .stokowski_workers_ai_model_policy import MAX_MODELS, MODEL_ID

    account_digest = digest({"account_id": ACCOUNT})
    enrollment = ProviderEnrollment("cloudflare", "workers-ai", owner_sha, account_digest,
                                    credential_epoch, WORKSPACE, PROJECT, "maldous/uif",
                                    frozenset({"assess"}))

    async def read_qualified():
        try:
            result = await asyncio.to_thread(call_owner, uid, {"action": "model-set"}, 4)
        except (OSError, ValueError, subprocess.SubprocessError, Unavailable):
            return None
        if (type(result) is not dict or set(result) != {"policy", "credential_epoch", "models"}
                or result["policy"] != POLICY or result["credential_epoch"] != credential_epoch
                or type(result["models"]) is not list or len(result["models"]) > MAX_MODELS):
            return None
        rows, names = [], set()
        for value in result["models"]:
            if (type(value) is not dict or set(value) != {
                    "policy", "credential_epoch", "model", "usable", "at", "until"}
                    or value["policy"] != POLICY or value["credential_epoch"] != credential_epoch
                    or type(value["usable"]) is not bool or type(value["model"]) is not str
                    or not MODEL_ID.fullmatch(value["model"]) or value["model"] in names):
                return None
            model = value["model"]
            names.add(model)
            if not value["usable"]:
                continue
            route = ProviderRoute("workers-free-assess-" + sha256(model.encode()).hexdigest()[:16],
                "cloudflare", "workers-ai", model, owner_sha, account_digest, credential_epoch,
                digest({"account_id": ACCOUNT, "model": model, "policy": POLICY}), WORKSPACE, PROJECT,
                "maldous/uif", frozenset({"assess"}))
            port = Bound(route, uid)
            rows.append(QualifiedAssessmentOwnerRow(port.adapter(), value, port.reserve_sender))
        return tuple(rows)

    return mount_dynamic_assessment_owner(release, roster=roster, enrollment=enrollment,
                                          read_qualified=read_qualified)
