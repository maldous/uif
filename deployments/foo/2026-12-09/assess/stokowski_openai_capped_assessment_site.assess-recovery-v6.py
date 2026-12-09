"""Scope a pre-approved, locally capped OpenAI Responses lane to UIF assessment."""
from __future__ import annotations

import asyncio
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess

from uif.handoff_store import Hold, digest
from uif.native_model_adapter import TurnKey, Unavailable
from uif.openai_quota_admission import ApiRoute
from uif.provider_discovery import Adapter, NormalProviderDiscovery
from uif.provider_pool import CappedResponsesBudget, PoolRequest, PoolSelection, ProviderRoute, RouteAvailability
from uif.stokowski_native_provider_runner import ModelCall, NativeStage, ReservedSender

_UNIT = "uif-openai-assess-owner.service"
_SOCKET = Path("/run/uif-openai-assessor/owner.sock")
_SPOOL = Path("/run/uif-openai-assessor-admissions")
_WORKSPACE = Path("/var/lib/uif-stokowski/native-core-workspaces/uif")
_POLICY = "uif.foo.openai-metered-assess-admission/1"
_PROVIDER = "openai-responses-capped"
_ISSUE = re.compile(r"UIF-[1-9][0-9]*")
_HEX = re.compile(r"[a-f0-9]{64}")


def _settlement(publication, stage, turn, route):
    handle = publication._open_scoped_directory(stage.workspace, (".stokowski",))
    try:
        raw = publication._read_regular_bytes("settlement.json", max_bytes=1024*1024, dir_fd=handle)
    finally:
        os.close(handle)
    record = json.loads(raw)
    intent = record.get("provider_intent") if type(record) is dict else None
    if (type(intent) is not dict
            or (record.get("identifier"), record.get("issue_id"), record.get("run"),
                record.get("attempt") or 0, record.get("state"), record.get("scope_sha256"),
                record.get("phase"))
            != (stage.issue_identifier, stage.issue_id, stage.run, stage.attempt,
                stage.stage, stage.scope_sha256, "report-unknown")
            or (intent.get("route_id"), intent.get("client"), intent.get("model"),
                intent.get("invocation"), intent.get("role"))
            != (route.route_id, route.client, route.model, turn.invocation, "assess")
            or intent.get("selected_route") != {**asdict(route), "roles": ["assess"]}):
        raise Unavailable("OpenAI assessment original was not retained")
    return sha256(raw).hexdigest()


def _owner_pid():
    proc = subprocess.run(("/usr/bin/systemctl", "show", _UNIT, "-p", "MainPID", "--value"),
                          timeout=2, capture_output=True, check=True, text=True)
    return int(proc.stdout.strip())


def _spool_fd():
    fd = os.open(_SPOOL, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    st = os.fstat(fd)
    if (st.st_uid, st.st_gid, stat.S_IMODE(st.st_mode)) != (1000, 1000, 0o750):
        os.close(fd)
        raise Unavailable("OpenAI assessment proof directory changed")
    return fd


def compose(release, *, composition, publication, contract, credential_epoch, owner_sha,
            organization, project, models, max_output_tokens, peer_uid):
    """Add only exact enrolled assess routes. Invoke after existing role composition."""
    owner = release.observe_owner
    discovery = release.discovery
    routes = []

    for model in models:
        api = ApiRoute(organization, project, credential_epoch, model, "responses.create")
        amount = contract.metered_max_microusd(model, max_output_tokens)
        if type(amount) is not int or not 0 < amount <= 1_000_000:
            raise ValueError("No bounded cost for OpenAI assessment model")
        route = ProviderRoute("openai-capped-assess-" + sha256(model.encode()).hexdigest()[:16],
            _PROVIDER, "responses", model, owner_sha, digest({"organization": organization}),
            credential_epoch, digest({"route":asdict(api), "policy":_POLICY, "daily_microusd":1_000_000,
                                      "output_tokens":max_output_tokens, "request_upper_microusd":amount}),
            owner.workspace_id, owner.project_id, owner.repository, frozenset({"assess"}))

        def build(route, api, amount):
            async def fetch():
                try:
                    return await contract.read_metered_budget(
                        socket_path=_SOCKET, owner_uid=peer_uid, current_owner_pid=_owner_pid)
                except (OSError, TimeoutError, ValueError, Unavailable, subprocess.SubprocessError):
                    return None

            def project_status(status, request):
                if (type(status) is not dict or type(request) is not PoolRequest
                        or (request.key.workspace_id, request.key.project_id, request.repository,
                            request.role, request.intent)
                        != (route.workspace_id, route.project_id, route.repository, "assess", "new")
                        or route.route_id not in request.route_ids
                        or status.get("model") != route.model
                        or status.get("credential_epoch") != route.credential_epoch_sha256
                        or status.get("usable") is not True):
                    return None
                budget = CappedResponsesBudget(status["daily_limit_microusd"], status["remaining_microusd"], amount)
                return RouteAvailability(route, request, "available", status["at"], status["until"],
                                         digest(status), False, True, True, capped_responses=budget)

            async def reserve_sender(stage, choice, review=None):
                if (review is not None or type(stage) is not NativeStage or type(choice) is not PoolSelection
                        or choice.route != route or type(choice.observation) is not RouteAvailability
                        or (stage.stage, stage.role, stage.permission_mode) != ("assess", "assess", "plan")
                        or not _ISSUE.fullmatch(stage.issue_identifier) or not _HEX.fullmatch(stage.scope_sha256)
                        or stage.workspace != _WORKSPACE / stage.issue_identifier):
                    return None
                selection = choice.observation.request
                pair = composition._running.get()
                if pair is None:
                    return None
                grant, original = pair
                if (grant.scope.key.issue_id != stage.issue_id or grant.scope_sha256 != stage.scope_sha256
                        or (grant.scope.key.workspace_id, grant.scope.key.project_id, grant.source.repository)
                        != (route.workspace_id, route.project_id, route.repository)
                        or original.project != "UIF" or selection.key.issue_id != stage.issue_id
                        or selection.scope_sha256 != stage.scope_sha256 or selection.intent != "new"):
                    return None
                operation = selection.operation_id

                async def current_no_write(through=None):
                    if composition._running.get() != (grant, original):
                        return None
                    try:
                        current = await asyncio.to_thread(composition.remote.read_claim,
                            original.project, original.attempt_id, True)
                        if (current is None or current.attempt_id != original.attempt_id
                                or current.project != original.project or current.lease.fence != original.lease.fence
                                or current.lease.expires_at <= (through or datetime.now(timezone.utc)).timestamp()
                                or not await asyncio.to_thread(composition.current_no_write, current)):
                            return None
                    except (Hold, OSError, TimeoutError, ValueError):
                        return None
                    return current

                if await current_no_write() is None:
                    return None

                async def invoke(call):
                    if (type(call) is not ModelCall or call.stage != stage or not callable(call.assert_current)
                            or call.turn != TurnKey(stage.issue_id, stage.stage, stage.run, stage.attempt,
                                                   operation, route.client, route.model)):
                        raise Unavailable("OpenAI request does not match the selected Native attempt")
                    await call.assert_current()
                    deadline = min(datetime.now(timezone.utc) + timedelta(seconds=55),
                                   datetime.fromtimestamp(choice.observation.expires_at, timezone.utc),
                                   datetime.fromtimestamp(original.lease.expires_at - 0.001, timezone.utc))
                    if deadline <= datetime.now(timezone.utc):
                        raise Unavailable("OpenAI assessment observation or Native claim expired")
                    body = contract.metered_body(route.model, call.prompt, max_output_tokens)
                    body_sha = sha256(body).hexdigest()
                    proof_name = None

                    async def read_proof(active_call, request):
                        nonlocal proof_name
                        if active_call is not call or (request.turn, request.route, request.deadline, request.body) != (
                                call.turn, api, deadline, body):
                            raise Unavailable("OpenAI assessment request changed before admission")
                        await call.assert_current()
                        current = await current_no_write(deadline)
                        if current is None:
                            raise Unavailable("OpenAI assessment no-write claim is not current")
                        await call.assert_current()
                        retained = _settlement(publication, stage, call.turn, route)
                        claim_hash = digest(asdict(current))
                        proof = contract.MeteredNativeProof(stage.scope_sha256, claim_hash, retained)
                        packet = {"schema":_POLICY, **asdict(proof),
                                  "request_sha256":contract.metered_request_sha256(request),
                                  "body_sha256":body_sha, "core_pid":os.getpid(),
                                  "deadline":deadline.isoformat(), "approved_max_output_tokens":max_output_tokens}
                        fd = _spool_fd()
                        try:
                            name = retained + ".json"
                            out = os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW,
                                          0o440, dir_fd=fd)
                            proof_name = name
                            with os.fdopen(out, "wb") as stream:
                                stream.write(json.dumps(packet, sort_keys=True).encode("ascii"))
                                stream.flush()
                                os.fchmod(stream.fileno(), 0o440)
                                os.fsync(stream.fileno())
                        finally:
                            os.close(fd)
                        return proof

                    try:
                        sender = contract.bind_metered_core_sender(
                            socket_path=_SOCKET,
                            owner_uid=peer_uid, current_owner_pid=_owner_pid,
                            route=api, max_output_tokens=max_output_tokens, deadline=deadline,
                            expected_body_sha256=body_sha, read_proof=read_proof)
                        return await sender(call)
                    finally:
                        if proof_name is not None:
                            try:
                                fd = _spool_fd()
                                try:
                                    os.unlink(proof_name, dir_fd=fd)
                                finally:
                                    os.close(fd)
                            except (OSError, Unavailable):
                                # Stale close cannot make a healthy retained terminal ambiguous.
                                pass

                return ReservedSender(stage, route.route_id, route.client, route.model, operation, invoke, selected_route=route)

            return Adapter(route, fetch, project_status), (route, reserve_sender)

        routes.append(build(route, api, amount))

    if not routes:
        raise ValueError("No authenticated, cost-bounded OpenAI model")
    return replace(release, observe_owner=replace(owner, routes=(*owner.routes, *(p[0].route for p in routes))),
        discovery=NormalProviderDiscovery((*discovery.adapters, *(p[0] for p in routes)),
            clock=discovery.clock, interval=discovery.interval, timeout=discovery.timeout,
            diagnostics=discovery.diagnostics),
        hosted=(*release.hosted, *(p[1] for p in routes)))
