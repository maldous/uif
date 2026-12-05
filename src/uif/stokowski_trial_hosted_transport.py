"""Authenticated Unix transport for the one approved hosted read-only trial."""

import asyncio
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import logging
from pathlib import Path
import re
import socket
import struct

from .native_model_adapter import ModelResult, Unavailable, UnconfirmedTurn
from .stokowski_cloudflare.ordinary_owner_transport import _peer_equals, _read_deadline
from .stokowski_ordinary_openrouter import ExactOpenRouterOffer
from .stokowski_ordinary_openrouter_worker import ordinary_account, run_ordinary_readonly
from .stokowski_hosted_readonly import HostedReadOnlySender, VerifiedOpenRouterCompletion
from .stokowski_trial_author_transport import TrialAuthorEndpoint, _encode
from .stokowski_trial_hosted_worker import run_readonly
from .stokowski_trial_openrouter_readback import KEY_SHA256

_LIMIT = 1024 * 1024
_STAGES = {"assess": "assess", "review": "independent-review"}
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class OrdinaryHostedEndpoint:
    """A separately enrolled read-only service for the ordinary Core owner."""

    path: Path
    role: str
    client_uid: int = 1000
    owner_uid: int = 883

    def __post_init__(self):
        if (self.role not in _STAGES or self.client_uid != 1000 or self.owner_uid != 883
                or self.path != Path("/run/uif-ordinary-hosted") / self.role / "worker.sock"):
            raise ValueError("Invalid ordinary hosted role binding")


def _validate(endpoint, role, model, packet):
    ordinary = type(endpoint) is OrdinaryHostedEndpoint
    fields = {"turn", "scope", "prompt", "prompt_sha256"} | ({"offer"} if ordinary else set())
    if type(packet) is not dict or set(packet) != fields:
        raise ValueError("Invalid hosted trial packet")
    turn, prompt = packet["turn"], packet["prompt"]
    offer = None
    if ordinary:
        offer = ExactOpenRouterOffer(**packet["offer"])
        model = offer.model
        if offer.role != role:
            raise ValueError("Ordinary hosted offer does not match the enrolled role")
        if endpoint.role != role or not re.fullmatch(r"[0-9a-f]{64}", str(packet["scope"])):
            raise ValueError("Ordinary hosted packet differs from its enrolled role")
    elif type(endpoint) is not TrialAuthorEndpoint:
        raise ValueError("Hosted endpoint is not enrolled")
    if (
        type(turn) is not dict or set(turn) != {
            "issue_id", "stage", "run", "attempt", "invocation", "runner", "model",
        }
        or (turn["stage"], turn["runner"], turn["model"]) != (_STAGES[role], "opencode", model)
        or (ordinary and not re.fullmatch(
            r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", str(turn["issue_id"]),
        ))
        or (not ordinary and turn["issue_id"] != endpoint.issue_id)
        or type(turn["run"]) is not int or turn["run"] < (1 if ordinary else 7)
        or type(turn["attempt"]) is not int or turn["attempt"] < 0
        or not isinstance(turn["invocation"], str) or not re.fullmatch(r"[0-9a-f]{32}", turn["invocation"])
        or (not ordinary and packet["scope"] != endpoint.scope_sha256)
        or type(prompt) is not str or not prompt.strip()
        or packet["prompt_sha256"] != sha256(prompt.encode()).hexdigest()
    ):
        raise ValueError("Hosted trial packet differs from its enrolled route")
    return offer


def serve_hosted_trial(connection, endpoint, role, model, current_owner_pid, assert_isolated, read_account=None, capture=None):
    """Serve one turn from the enrolled Core PID in the confined worker."""
    if type(endpoint) is OrdinaryHostedEndpoint and (endpoint.role != role or capture is None):
        raise ValueError("Ordinary hosted service requires protected original capture")
    peer_pid, peer_uid, _ = struct.unpack("iII", connection.getsockopt(
        socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("iII"),
    ))
    if peer_uid != endpoint.client_uid or peer_pid <= 0 or current_owner_pid() != peer_pid:
        raise PermissionError("Hosted trial caller is not the current Core")
    packet = json.loads(_read_deadline(connection, 4, limit=_LIMIT))
    ordinary = type(endpoint) is OrdinaryHostedEndpoint
    ordinary_metadata = ordinary and type(packet) is dict and set(packet) == {"action", "offer"} and packet["action"] == "account-readback"
    if ordinary_metadata or (not ordinary and packet == {"action": "account-readback"} and read_account is not None):
        if assert_isolated() is not True:
            raise PermissionError("Hosted worker custody changed")
        if ordinary_metadata:
            offered = ExactOpenRouterOffer(**packet["offer"])
            if offered.role != role and (role, offered.role) != ("assess", "author"):
                raise ValueError("Ordinary account read does not match the enrolled role")
            account = ordinary_account(offered)
        else:
            account = read_account()
        if current_owner_pid() != peer_pid:
            raise PermissionError("Hosted trial caller changed during account readback")
        connection.settimeout(4)
        connection.sendall(_encode({"account": account}))
        return
    readback = type(packet) is dict and packet.get("action") == "completion-readback"
    if readback:
        packet = {key: value for key, value in packet.items() if key != "action"}
    offer = _validate(endpoint, role, model, packet)
    if assert_isolated() is not True or current_owner_pid() != peer_pid:
        raise PermissionError("Hosted trial custody changed")
    logger.info("Hosted trial worker invocation=%s role=%s", packet["turn"]["invocation"], role)
    try:
        if ordinary:
            if readback:
                response, generation = run_ordinary_readonly(offer, packet["prompt"], original_response=capture.read(packet))
            else:
                capture.reserve(packet)
                response, generation = run_ordinary_readonly(
                    offer, packet["prompt"], retain=lambda raw: capture.retain(packet, raw),
                )
        elif capture is None:
            if readback:
                raise UnconfirmedTurn("hosted-capture-missing")
            response, generation = run_readonly(role, packet["prompt"])
        elif readback:
            original = capture.read(packet)
            response, generation = run_readonly(role, packet["prompt"], original_response=original)
        else:
            capture.assert_unused(packet)
            response, generation = run_readonly(
                role, packet["prompt"], retain=lambda raw: capture.retain(packet, raw),
            )
    except (OSError, ValueError, Unavailable, UnconfirmedTurn) as exc:
        codes = {
            "hosted-http-unconfirmed", "hosted-response-unconfirmed", "hosted-response-shape",
            "hosted-capture-failed", "hosted-generation-unconfirmed", "hosted-original-already-captured",
            "hosted-capture-missing",
        }
        candidate = str(exc) if type(exc) is UnconfirmedTurn else None
        logger.warning("Hosted trial worker disposition invocation=%s code=%s",
                       packet["turn"]["invocation"], candidate if candidate in codes else "hosted-worker-rejected")
        raise
    if current_owner_pid() != peer_pid:
        raise PermissionError("Hosted trial owner changed after submission")
    payload = _encode({
        "turn": packet["turn"], "prompt_sha256": packet["prompt_sha256"],
        "response": response, "generation": generation,
    })
    if len(payload) > _LIMIT:
        raise ValueError("Hosted worker response exceeds bound")
    connection.settimeout(4)
    connection.sendall(payload)


def bind_hosted_trial_sender(endpoint, route, role, *, readback=False, ordinary_offer=None):
    """Bind the enrolled Core caller to its separately confined exact role."""
    if type(endpoint) not in {TrialAuthorEndpoint, OrdinaryHostedEndpoint} or endpoint.owner_uid != 883 or role not in _STAGES:
        raise ValueError("Invalid hosted trial endpoint")
    ordinary = type(endpoint) is OrdinaryHostedEndpoint
    if ordinary != (type(ordinary_offer) is ExactOpenRouterOffer) or (
        ordinary and (
            (ordinary_offer.model, ordinary_offer.role) != (route.model, role)
            or route.credential_epoch_sha256 != KEY_SHA256
        )
    ):
        raise ValueError("Native hosted route lacks its exact ordinary offer")

    def exchange(packet):
        body = _encode(packet)
        if len(body) > _LIMIT:
            raise Unavailable("Hosted request exceeds bound")
        sent = False
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.settimeout(115)
                connection.connect(str(endpoint.path))
                _peer_equals(connection, endpoint.owner_uid)
                sent = True
                connection.sendall(body)
                connection.shutdown(socket.SHUT_WR)
                reply = json.loads(_read_deadline(connection, 115, limit=_LIMIT))
            if (
                type(reply) is not dict or set(reply) != {"turn", "prompt_sha256", "response", "generation"}
                or reply["turn"] != packet["turn"] or reply["prompt_sha256"] != packet["prompt_sha256"]
            ):
                raise ValueError("Hosted result does not match its original")
            return reply
        except Exception:
            if sent:
                raise UnconfirmedTurn("Hosted trial original requires reconciliation") from None
            raise Unavailable("Hosted trial worker could not be authenticated") from None

    async def invoke(call):
        if call.assert_current is None or (
            type(endpoint) is TrialAuthorEndpoint and call.stage.scope_sha256 != endpoint.scope_sha256
        ) or (call.stage.issue_id, call.stage.run, call.stage.attempt) != (
            call.turn.issue_id, call.turn.run, call.turn.attempt
        ):
            raise Unavailable("Hosted trial requires its current native fence")
        await call.assert_current()
        packet = {
            "turn": asdict(call.turn), "scope": call.stage.scope_sha256, "prompt": call.prompt,
            "prompt_sha256": sha256(call.prompt.encode()).hexdigest(),
        }
        if ordinary:
            packet["offer"] = asdict(ordinary_offer)
        _validate(endpoint, role, route.model, packet)
        wire = {**packet, "action": "completion-readback"} if readback else packet
        try:
            reply = await asyncio.to_thread(exchange, wire)
        except UnconfirmedTurn:
            if readback:
                raise
            # This invocation still owns Core's persisted intent. Ask only
            # for its sealed response, with no second provider submission.
            await call.assert_current()
            try:
                reply = await asyncio.to_thread(exchange, {**packet, "action": "completion-readback"})
            except Unavailable:
                raise UnconfirmedTurn("Hosted original readback unavailable") from None
        await call.assert_current()
        try:
            response, generation = reply["response"], reply["generation"]
            result = ModelResult(call.turn, generation["id"], response["choices"][0]["message"]["content"])
        except (IndexError, KeyError, TypeError):
            raise UnconfirmedTurn("Hosted worker result has no original generation") from None
        return VerifiedOpenRouterCompletion(
            result, response, generation, reviewer_uid=endpoint.owner_uid,
            repository_inaccessible=True, account_sha256=route.account_sha256,
            credential_epoch_sha256=route.credential_epoch_sha256,
        )

    return HostedReadOnlySender(route, role, invoke, ordinary_offer=ordinary_offer)


def bind_hosted_account_reader(endpoint, *, offer=None):
    """Read redacted quota evidence without sending a model prompt."""
    def read():
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.settimeout(15)
                connection.connect(str(endpoint.path))
                _peer_equals(connection, endpoint.owner_uid)
                request = {"action": "account-readback"}
                if offer is not None:
                    request["offer"] = asdict(offer)
                connection.sendall(_encode(request))
                connection.shutdown(socket.SHUT_WR)
                result = json.loads(_read_deadline(connection, 15, limit=4096))
            return result["account"] if set(result) == {"account"} else None
        except Exception:
            return None

    async def observe():
        return await asyncio.to_thread(read)

    return observe
