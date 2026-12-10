"""Authenticated Unix transport for the one approved hosted read-only trial."""

import asyncio
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import logging
from pathlib import Path
import re
from secrets import token_hex
import socket
import struct
import time

from .native_model_adapter import ModelResult, Unavailable, UnconfirmedTurn
from .handoff_store import digest
from .stokowski_cloudflare.ordinary_owner_transport import _peer_equals, _read_deadline
from .stokowski_ordinary_openrouter import ExactOpenRouterOffer
from .stokowski_ordinary_openrouter_worker import ordinary_account, run_ordinary_readonly, verified_ordinary_generation
from .stokowski_hosted_readonly import HostedReadOnlySender, VerifiedOpenRouterCompletion
from .provider_pool import ProviderRoute
from .stokowski_trial_author_transport import TrialAuthorEndpoint, _encode
from .stokowski_trial_hosted_worker import run_readonly

_LIMIT = 1024 * 1024
_STAGES = {"assess": "assess", "review": "independent-review"}
_DUPLEX = b"\0"
_CHALLENGE_TIMEOUT = 5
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


@dataclass(frozen=True)
class OrdinaryHostedReviewBinding:
    """Authenticated, long-lived custody identity for the ordinary reviewer.

    This is deliberately not a catalogue or allowance lease.  The caller and
    receiver use it to bind the existing enrolled role to one account and
    credential epoch.  Fresh offer and account evidence remains mandatory for
    a new send; original-only reconciliation may outlive the short offer TTL.
    """

    route: ProviderRoute
    source_sha256: str

    def __post_init__(self):
        route = self.route
        if (
            type(route) is not ProviderRoute
            or (route.repository, route.provider, route.client, route.roles)
            != ("maldous/uif", "openrouter", "opencode", frozenset({"review"}))
            or not all(re.fullmatch(r"[0-9a-f]{64}", value) for value in (
                route.account_sha256, route.credential_epoch_sha256, self.source_sha256,
            ))
        ):
            raise ValueError("Ordinary hosted reviewer lacks authenticated role enrollment")

    def evidence(self):
        return {
            "route_id": self.route.route_id,
            "account_sha256": self.route.account_sha256,
            "credential_epoch_sha256": self.route.credential_epoch_sha256,
            "source_sha256": self.source_sha256,
        }

    def current_for(self, role, offer, now=None):
        """Check immutable enrollment against an exact offer, not its TTL."""
        return (
            role == "review" and type(offer) is ExactOpenRouterOffer
            and (offer.model, offer.role) == (self.route.model, "review")
            and type(now) in (int, float) and now >= 0
            and digest({
                "model": offer.model, "canonical": offer.canonical, "upstream": offer.upstream,
                "provider_slug": offer.provider_slug, "endpoint_id": offer.endpoint_id, "role": role,
            }) == self.route.adapter_route_sha256
        )


def _review_enrollments(enrollment):
    if type(enrollment) is OrdinaryHostedReviewBinding:
        return (enrollment,)
    if type(enrollment) is tuple and enrollment and all(type(row) is OrdinaryHostedReviewBinding for row in enrollment):
        return enrollment
    raise ValueError("Ordinary hosted reviewer lacks authenticated role enrollment")


def _select_review_enrollment(enrollment, offer, evidence):
    matched = tuple(
        row for row in _review_enrollments(enrollment)
        if row.current_for("review", offer, 0) and evidence == row.evidence()
    )
    if len(matched) != 1:
        raise ValueError("Ordinary hosted packet differs from its authenticated reviewer enrollment")
    return matched[0]


def _read_exact(connection, count, *, timeout):
    data = bytearray()
    deadline = time.monotonic() + timeout
    while len(data) < count:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError("Hosted duplex socket timed out")
        connection.settimeout(remaining)
        chunk = connection.recv(count - len(data))
        if not chunk:
            raise ValueError("Hosted duplex socket closed")
        data.extend(chunk)
    return bytes(data)


def _read_frame(connection, *, timeout):
    size, = struct.unpack("!I", _read_exact(connection, 4, timeout=timeout))
    if not 0 < size <= _LIMIT:
        raise ValueError("Hosted duplex frame exceeds bound")
    raw = _read_exact(connection, size, timeout=timeout)
    value = json.loads(raw)
    if _encode(value) != raw:
        raise ValueError("Hosted duplex frame is not canonical")
    return value


def _send_frame(connection, value, *, timeout):
    raw = _encode(value)
    if not 0 < len(raw) <= _LIMIT:
        raise ValueError("Hosted duplex frame exceeds bound")
    connection.settimeout(timeout)
    connection.sendall(struct.pack("!I", len(raw)) + raw)


async def _read_exact_async(connection, count):
    loop = asyncio.get_running_loop()
    data = bytearray()
    while len(data) < count:
        chunk = await loop.sock_recv(connection, count - len(data))
        if not chunk:
            raise ValueError("Hosted duplex socket closed")
        data.extend(chunk)
    return bytes(data)


async def _read_frame_async(connection, *, first_timeout=115):
    # Account/catalogue lookup and inference can legitimately precede the
    # first byte.  Once framing starts, retain the tight bounded completion.
    async with asyncio.timeout(first_timeout):
        first = await _read_exact_async(connection, 1)
    async with asyncio.timeout(_CHALLENGE_TIMEOUT):
        size, = struct.unpack("!I", first + await _read_exact_async(connection, 3))
        if not 0 < size <= _LIMIT:
            raise ValueError("Hosted duplex frame exceeds bound")
        raw = await _read_exact_async(connection, size)
    value = json.loads(raw)
    if _encode(value) != raw:
        raise ValueError("Hosted duplex frame is not canonical")
    return value


async def _send_frame_async(connection, value):
    raw = _encode(value)
    if not 0 < len(raw) <= _LIMIT:
        raise ValueError("Hosted duplex frame exceeds bound")
    async with asyncio.timeout(_CHALLENGE_TIMEOUT):
        await asyncio.get_running_loop().sock_sendall(connection, struct.pack("!I", len(raw)) + raw)


def _challenge(packet):
    return {
        "action": "assert-current", "turn": packet["turn"], "scope": packet["scope"],
        "prompt_sha256": packet["prompt_sha256"], "offer": packet["offer"],
        "enrollment": packet["enrollment"], "nonce": token_hex(16),
    }


def _validate(endpoint, role, model, packet, enrollment=None):
    ordinary = type(endpoint) is OrdinaryHostedEndpoint
    fields = {"turn", "scope", "prompt", "prompt_sha256"} | ({"offer"} if ordinary else set())
    if ordinary and role == "review":
        fields.add("enrollment")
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
        if role == "review" and (
            type(enrollment) is not OrdinaryHostedReviewBinding
            or packet["enrollment"] != enrollment.evidence()
            or not enrollment.current_for(role, offer, 0)
        ):
            raise ValueError("Ordinary hosted packet differs from its authenticated reviewer enrollment")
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


def serve_hosted_trial(connection, endpoint, role, model, current_owner_pid, assert_isolated,
                       read_account=None, capture=None, ordinary_enrollment=None):
    """Serve one turn from the enrolled Core PID in the confined worker."""
    if type(endpoint) is OrdinaryHostedEndpoint and (endpoint.role != role or capture is None):
        raise ValueError("Ordinary hosted service requires protected original capture")
    if type(endpoint) is OrdinaryHostedEndpoint and role == "review":
        try:
            _review_enrollments(ordinary_enrollment)
        except ValueError as exc:
            raise PermissionError("Ordinary hosted reviewer lacks its enrolled role binding") from exc
    peer_pid, peer_uid, _ = struct.unpack("iII", connection.getsockopt(
        socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("iII"),
    ))
    if peer_uid != endpoint.client_uid or peer_pid <= 0 or current_owner_pid() != peer_pid:
        raise PermissionError("Hosted trial caller is not the current Core")
    connection.settimeout(4)
    prefix = connection.recv(1, socket.MSG_PEEK)
    duplex = prefix == _DUPLEX
    if duplex:
        connection.recv(1)
        packet = _read_frame(connection, timeout=_CHALLENGE_TIMEOUT)
    else:
        packet = json.loads(_read_deadline(connection, 4, limit=_LIMIT))
    ordinary = type(endpoint) is OrdinaryHostedEndpoint
    ordinary_metadata = ordinary and type(packet) is dict and packet.get("action") == "account-readback" and (
        set(packet) == {"action", "offer"}
        or role == "review" and set(packet) == {"action", "offer", "enrollment"}
    )
    if ordinary_metadata or (not ordinary and packet == {"action": "account-readback"} and read_account is not None):
        if assert_isolated() is not True:
            raise PermissionError("Hosted worker custody changed")
        if ordinary_metadata:
            offered = ExactOpenRouterOffer(**packet["offer"])
            if offered.role != role and (role, offered.role) != ("assess", "author"):
                raise ValueError("Ordinary account read does not match the enrolled role")
            binding = _select_review_enrollment(ordinary_enrollment, offered, packet.get("enrollment")) if role == "review" else None
            account = ordinary_account(
                offered,
                **({
                    "account_sha256": binding.route.account_sha256,
                    "credential_epoch_sha256": binding.route.credential_epoch_sha256,
                } if binding is not None else {}),
            )
            if binding is not None and account is not None:
                account = {**account, "source_sha256": binding.source_sha256}
        else:
            account = read_account()
        if current_owner_pid() != peer_pid:
            raise PermissionError("Hosted trial caller changed during account readback")
        if duplex:
            _send_frame(connection, {"account": account}, timeout=_CHALLENGE_TIMEOUT)
        else:
            connection.settimeout(4)
            connection.sendall(_encode({"account": account}))
        return
    readback = type(packet) is dict and packet.get("action") == "completion-readback"
    if readback:
        packet = {key: value for key, value in packet.items() if key != "action"}
    if ordinary and role == "review" and not readback and not duplex:
        # A legacy half-duplex client cannot prove the actual Core task stayed
        # current after account/catalogue lookup, so it has no send authority.
        raise Unavailable("Ordinary hosted reviewer requires a current duplex challenge")
    offered = ExactOpenRouterOffer(**packet["offer"]) if ordinary else None
    binding = _select_review_enrollment(ordinary_enrollment, offered, packet.get("enrollment")) if ordinary and role == "review" else None
    offer = _validate(endpoint, role, model, packet, binding)
    if assert_isolated() is not True or current_owner_pid() != peer_pid:
        raise PermissionError("Hosted trial custody changed")
    logger.info("Hosted trial worker invocation=%s role=%s", packet["turn"]["invocation"], role)
    try:
        if ordinary:
            kwargs = {} if binding is None else {
                "account_sha256": binding.route.account_sha256,
                "credential_epoch_sha256": binding.route.credential_epoch_sha256,
            }
            kwargs["assert_current"] = lambda: (
                assert_isolated() is True and current_owner_pid() == peer_pid
            )
            if role == "review" and not readback:
                def authorize_send():
                    if not duplex:
                        return False
                    challenge = _challenge(packet)
                    _send_frame(connection, challenge, timeout=_CHALLENGE_TIMEOUT)
                    response = _read_frame(connection, timeout=_CHALLENGE_TIMEOUT)
                    return (
                        response == {**challenge, "action": "current"}
                        and assert_isolated() is True and current_owner_pid() == peer_pid
                    )
                kwargs["authorize_send"] = authorize_send
            if readback:
                response, generation = run_ordinary_readonly(
                    offer, packet["prompt"], original_response=capture.read(packet), **kwargs,
                )
            else:
                capture.reserve(packet)
                response, generation = run_ordinary_readonly(
                    offer, packet["prompt"], retain=lambda raw: capture.retain(packet, raw), **kwargs,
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
        # The protected provider call has already completed.  This can no
        # longer be classified as a no-send denial merely because custody
        # changed before the local response was emitted.
        raise UnconfirmedTurn("Hosted trial owner changed after submission")
    reply = {
        "turn": packet["turn"], "prompt_sha256": packet["prompt_sha256"],
        "response": response, "generation": generation,
    }
    if duplex:
        _send_frame(connection, reply, timeout=_CHALLENGE_TIMEOUT)
    else:
        payload = _encode(reply)
        if len(payload) > _LIMIT:
            raise ValueError("Hosted worker response exceeds bound")
        connection.settimeout(4)
        connection.sendall(payload)


def _exchange(endpoint, packet):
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


async def _exchange_current_challenge(endpoint, packet, call):
    """Duplex ordinary-review send with the *calling task's* fresh fence.

    The protected worker performs its account/catalogue GETs before sending
    the challenge.  EOF/cancellation before the positive ACK means no POST;
    after the ACK, any lost response is an original-operation uncertainty.
    """
    connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    connection.setblocking(False)
    acknowledged = False
    try:
        loop = asyncio.get_running_loop()
        async with asyncio.timeout(115):
            await loop.sock_connect(connection, str(endpoint.path))
            _peer_equals(connection, endpoint.owner_uid)
            await loop.sock_sendall(connection, _DUPLEX)
            await _send_frame_async(connection, packet)
            challenge = await _read_frame_async(connection)
            expected = {
                "action", "turn", "scope", "prompt_sha256", "offer", "enrollment", "nonce",
            }
            if (
                type(challenge) is not dict or set(challenge) != expected
                or any(challenge.get(key) != packet[key] for key in (
                    "turn", "scope", "prompt_sha256", "offer", "enrollment",
                ))
                or not isinstance(challenge.get("nonce"), str)
                or re.fullmatch(r"[0-9a-f]{32}", challenge["nonce"]) is None
            ):
                raise Unavailable("Hosted review challenge differs from its original")
            # This await runs in the actual Core task, not a helper thread.
            await call.assert_current()
            # A partially completed send may still have reached the worker;
            # from this point forward the original must be reconciled.
            acknowledged = True
            await _send_frame_async(connection, {**challenge, "action": "current"})
            reply = await _read_frame_async(connection)
        if (
            type(reply) is not dict or set(reply) != {"turn", "prompt_sha256", "response", "generation"}
            or reply["turn"] != packet["turn"] or reply["prompt_sha256"] != packet["prompt_sha256"]
        ):
            raise ValueError("Hosted result does not match its original")
        return reply
    except asyncio.CancelledError:
        if acknowledged:
            raise UnconfirmedTurn("Hosted review original requires reconciliation") from None
        raise
    except Unavailable:
        if acknowledged:
            raise UnconfirmedTurn("Hosted review original requires reconciliation") from None
        raise
    except Exception:
        if acknowledged:
            raise UnconfirmedTurn("Hosted review original requires reconciliation") from None
        raise Unavailable("Hosted review challenge was not acknowledged") from None
    finally:
        connection.close()


def bind_hosted_trial_sender(endpoint, route, role, *, readback=False, ordinary_offer=None, enrollment=None):
    """Bind the enrolled Core caller to its separately confined exact role."""
    if type(endpoint) not in {TrialAuthorEndpoint, OrdinaryHostedEndpoint} or endpoint.owner_uid != 883 or role not in _STAGES:
        raise ValueError("Invalid hosted trial endpoint")
    ordinary = type(endpoint) is OrdinaryHostedEndpoint
    if ordinary != (type(ordinary_offer) is ExactOpenRouterOffer) or (
        ordinary and (ordinary_offer.model, ordinary_offer.role) != (route.model, role)
    ) or (not ordinary and enrollment is not None) or (
        ordinary and role == "review" and (
            type(enrollment) is not OrdinaryHostedReviewBinding or enrollment.route != route
        )
    ) or (ordinary and role != "review" and enrollment is not None):
        raise ValueError("Native hosted route lacks its exact ordinary offer")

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
            if enrollment is not None:
                packet["enrollment"] = enrollment.evidence()
        _validate(endpoint, role, route.model, packet, enrollment)
        wire = {**packet, "action": "completion-readback"} if readback else packet
        try:
            if ordinary and role == "review" and not readback:
                reply = await _exchange_current_challenge(endpoint, wire, call)
            else:
                reply = await asyncio.to_thread(_exchange, endpoint, wire)
        except UnconfirmedTurn:
            if readback:
                raise
            # This invocation still owns Core's persisted intent. Ask only
            # for its sealed response, with no second provider submission.
            try:
                await call.assert_current()
            except Unavailable:
                raise UnconfirmedTurn("Hosted trial original lost its current fence") from None
            try:
                reply = await asyncio.to_thread(_exchange, endpoint, {**packet, "action": "completion-readback"})
            except Unavailable:
                raise UnconfirmedTurn("Hosted original readback unavailable") from None
        try:
            await call.assert_current()
        except Unavailable:
            raise UnconfirmedTurn("Hosted trial original lost its current fence") from None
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


def bind_hosted_account_reader(endpoint, *, offer=None, enrollment=None, worker_pid=None):
    """Read redacted quota evidence without sending a model prompt."""
    ordinary = type(endpoint) is OrdinaryHostedEndpoint
    if worker_pid is not None and (not ordinary or endpoint.role != "assess" or not callable(worker_pid)):
        raise ValueError("Pinned worker peer applies only to ordinary assessment")
    if ordinary and (
        type(offer) is not ExactOpenRouterOffer
        or endpoint.role == "review" and (type(enrollment) is not OrdinaryHostedReviewBinding or not enrollment.current_for("review", offer, 0))
        or endpoint.role != "review" and enrollment is not None
    ):
        raise ValueError("Ordinary account reader lacks its exact enrolled route")

    def read():
        try:
            expected_pid = worker_pid() if worker_pid is not None else None
            if worker_pid is not None and (type(expected_pid) is not int or expected_pid <= 0):
                return None
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.settimeout(15)
                connection.connect(str(endpoint.path))
                _peer_equals(connection, endpoint.owner_uid)
                if expected_pid is not None:
                    pid, _, _ = struct.unpack("iII", connection.getsockopt(
                        socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("iII"),
                    ))
                    if pid != expected_pid:
                        return None
                request = {"action": "account-readback"}
                if offer is not None:
                    request["offer"] = asdict(offer)
                if enrollment is not None:
                    request["enrollment"] = enrollment.evidence()
                connection.sendall(_encode(request))
                connection.shutdown(socket.SHUT_WR)
                result = json.loads(_read_deadline(connection, 15, limit=4096))
                if worker_pid is not None and worker_pid() != expected_pid:
                    return None
            return result["account"] if set(result) == {"account"} else None
        except Exception:
            return None

    async def observe():
        return await asyncio.to_thread(read)

    return observe


def bind_ordinary_completion_readback(endpoint, route, role, *, ordinary_offer, enrollment):
    """Read only the sealed original after transient loss; never resend it.

    Unlike a normal sender this recovery path intentionally does not require an
    unexpired catalogue offer.  The worker rechecks the mounted credential and
    zero-cap account against the enrolled binding, then reads the exact original
    generation.  Callers still supply the native current fence.
    """
    if (
        type(endpoint) is not OrdinaryHostedEndpoint or endpoint.role != role or role != "review"
        or type(ordinary_offer) is not ExactOpenRouterOffer
        or type(enrollment) is not OrdinaryHostedReviewBinding or enrollment.route != route
        or not enrollment.current_for(role, ordinary_offer, 0)
    ):
        raise ValueError("Ordinary recovery lacks its exact reviewer enrollment")

    async def readback(call):
        if call.assert_current is None or (call.stage.issue_id, call.stage.run, call.stage.attempt) != (
            call.turn.issue_id, call.turn.run, call.turn.attempt
        ):
            raise Unavailable("Hosted recovery requires its current native fence")
        await call.assert_current()
        packet = {
            "turn": asdict(call.turn), "scope": call.stage.scope_sha256, "prompt": call.prompt,
            "prompt_sha256": sha256(call.prompt.encode()).hexdigest(), "offer": asdict(ordinary_offer),
            "enrollment": enrollment.evidence(), "action": "completion-readback",
        }
        _validate(endpoint, role, route.model, {key: value for key, value in packet.items() if key != "action"}, enrollment)
        reply = await asyncio.to_thread(_exchange, endpoint, packet)
        await call.assert_current()
        try:
            result = ModelResult(call.turn, reply["generation"]["id"], reply["response"]["choices"][0]["message"]["content"])
        except (IndexError, KeyError, TypeError):
            raise UnconfirmedTurn("Hosted worker result has no original generation") from None
        try:
            choices = reply["response"]["choices"]
            message = choices[0]["message"]
            exact_result = (
                verified_ordinary_generation(ordinary_offer, reply["response"], reply["generation"])
                and len(choices) == 1 and choices[0]["finish_reason"] == "stop"
                and message["role"] == "assistant" and not message.get("tool_calls")
                and message["content"] == result.text and result.session_id == reply["generation"]["id"]
            )
        except (IndexError, KeyError, TypeError):
            exact_result = False
        if not exact_result:
            raise UnconfirmedTurn("Hosted recovery original differs from its exact generation")
        return result

    return readback
