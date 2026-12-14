"""Durable per-request evidence for an enrolled ordinary author relay.

The relay records all upstream submissions before dispatch. The CLI's session
and step counters are never used to enumerate requests or establish billing.
"""

from contextlib import contextmanager
from dataclasses import asdict
import fcntl
from hashlib import sha256
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile
import time

from .native_model_adapter import Unavailable, UnconfirmedTurn
from .stokowski_ordinary_openrouter import ExactOpenRouterOffer
from .stokowski_ordinary_openrouter_worker import ordinary_account, verified_ordinary_generation
from .stokowski_trial_openrouter_readback import _get
from .stokowski_trial_author_transport import TrialAuthorOriginal

ORDINARY_AUTHOR_MAX_REQUESTS = 16
_MAX_BYTES = 128 * 1024
_MAX_WIRE_BYTES = 512 * 1024
_WIRE_FIELDS = frozenset({"model", "messages", "tools", "tool_choice", "parallel_tool_calls",
                          "max_tokens", "max_completion_tokens", "temperature"})
_DIGEST = re.compile(r"[0-9a-f]{64}")
_GENERATION = re.compile(r"gen-[A-Za-z0-9-]{1,140}")


def _canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _bounded_chat(body):
    messages = body.get("messages")
    tools = body.get("tools", [])
    caps = [body[field] for field in ("max_tokens", "max_completion_tokens") if field in body]
    return (
        type(messages) is list and 0 < len(messages) <= 256
        and all(
            type(message) is dict
            and message.keys() <= {"role", "content", "tool_calls", "tool_call_id", "name"}
            and type(message.get("role")) is str
            and message["role"] in {"system", "developer", "user", "assistant", "tool"}
            and (isinstance(message.get("content"), str)
                 or (message.get("role") == "assistant" and type(message.get("tool_calls")) is list))
            for message in messages
        )
        and type(tools) is list and len(tools) <= 64
        and all(type(tool) is dict and set(tool) == {"type", "function"}
                and tool["type"] == "function" and type(tool["function"]) is dict for tool in tools)
        and len(caps) <= 1 and all(type(cap) is int and 0 < cap <= 16384 for cap in caps)
    )


def _response_is_exact_zero(offer, response):
    usage = response.get("usage")
    models = {offer.model, offer.canonical, offer.catalogue_id} - {None}
    return (
        type(response.get("model")) is str
        and response["model"] in models and response.get("provider") == offer.upstream
        and type(usage) is dict and type(usage.get("cost")) in (int, float) and usage["cost"] == 0
    )


class AuthorGenerationJournal:
    """Serialize one Core original in the existing protected receipt directory."""

    def __init__(self, directory, original, offer, *, credential_epoch_sha256, max_requests):
        if (
            not isinstance(directory, Path) or not directory.is_absolute() or directory.resolve(strict=True) != directory
            or type(original) is not TrialAuthorOriginal or not re.fullmatch(r"[0-9a-f]{32}", original.invocation)
            or not _DIGEST.fullmatch(original.scope_sha256) or type(original.run) is not int or original.run < 1
            or type(original.attempt) is not int or original.attempt < 0
            or type(offer) is not ExactOpenRouterOffer or offer.role != "author"
            or not _DIGEST.fullmatch(credential_epoch_sha256)
            or type(max_requests) is not int or not 1 <= max_requests <= ORDINARY_AUTHOR_MAX_REQUESTS
        ):
            raise ValueError("Protected author journal binding differs")
        owner = directory.stat()
        if owner.st_uid != os.geteuid() or stat.S_IMODE(owner.st_mode) != 0o700:
            raise ValueError("Protected author journal directory is not private")
        self.directory = directory
        self.journal = directory / (original.invocation + ".generations.json")
        self.lock = directory / (original.invocation + ".generations.lock")
        self.offer = offer
        self.epoch = credential_epoch_sha256
        self.binding = {"original": asdict(original), "offer": asdict(offer),
                        "credential_epoch_sha256": self.epoch, "max_requests": max_requests}

    @contextmanager
    def _locked(self):
        fd = os.open(self.lock, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            self._verify_fd(fd)
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)

    @staticmethod
    def _verify_fd(fd):
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
            or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600
        ):
            raise UnconfirmedTurn("Protected author generation record custody changed")

    def _read(self):
        try:
            fd = os.open(self.journal, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return {"binding": self.binding, "requests": [], "closed": False}
        with os.fdopen(fd, "rb") as file:
            self._verify_fd(file.fileno())
            raw = file.read(_MAX_BYTES + 1)
        if len(raw) > _MAX_BYTES:
            raise UnconfirmedTurn("Protected author generation record exceeds its bound")
        try:
            data = json.loads(raw)
        except ValueError:
            raise UnconfirmedTurn("Protected author generation record is invalid") from None
        if type(data) is not dict or data.get("binding") != self.binding or type(data.get("requests")) is not list:
            raise UnconfirmedTurn("Protected author generation record belongs to another original")
        return data

    def _save(self, data):
        raw = _canonical(data)
        if len(raw) > _MAX_BYTES:
            raise UnconfirmedTurn("Protected author generation record exceeds its bound")
        with NamedTemporaryFile(dir=self.directory, delete=False) as file:
            path = Path(file.name)
            try:
                file.write(raw)
                file.flush()
                os.fsync(file.fileno())
                path.replace(self.journal)
                fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
            finally:
                path.unlink(missing_ok=True)

    def forward(self, body, *, purpose, key, send):
        """Persist before sending exact zero-price wire; never replay a body."""
        if (
            type(body) is not dict or body.get("model") != self.offer.model
            or not body.keys() <= _WIRE_FIELDS
            or not _bounded_chat(body)
            or purpose not in {"main", "auxiliary"} or type(key) is not bytes
            or sha256(key).hexdigest() != self.epoch
        ):
            raise Unavailable("Author request differs from its protected enrollment")
        wire = {**body, "provider": {
            "only": [self.offer.provider_slug], "allow_fallbacks": False, "require_parameters": True,
            "max_price": {"prompt": 0, "completion": 0, "request": 0},
        }}
        if "max_tokens" not in wire and "max_completion_tokens" not in wire:
            wire["max_completion_tokens"] = 16384
        encoded = _canonical(wire)
        if len(encoded) > _MAX_WIRE_BYTES:
            raise Unavailable("Author request exceeds its protected relay bound")
        digest = sha256(encoded).hexdigest()
        from .stokowski_foo_writer_barrier import guard_send
        with guard_send(), self._locked():
            data = self._read()
            requests = data["requests"]
            if data["closed"] or any(row["request_sha256"] == digest for row in requests):
                raise UnconfirmedTurn("Original author request requires reconciliation")
            if len(requests) >= self.binding["max_requests"]:
                raise Unavailable("Original author request budget is exhausted")
            if any(row["state"] != "captured" or not _response_is_exact_zero(self.offer, row["response"])
                   for row in requests):
                raise UnconfirmedTurn("Prior upstream submission is unresolved")
            row = {"ordinal": len(requests) + 1, "purpose": purpose, "request_sha256": digest, "state": "reserved"}
            requests.append(row)
            self._save(data)
            try:
                response = send(wire, key)
                if type(response) is not dict or not _GENERATION.fullmatch(str(response.get("id"))):
                    raise ValueError()
                # Capture only correlation and cost inputs, never prompts or responses.
                row["response"] = {key: response.get(key) for key in ("id", "model", "provider")}
                usage = response.get("usage")
                row["response"]["usage"] = {"cost": usage.get("cost")} if type(usage) is dict else {}
                row["state"] = "captured"
                self._save(data)
            except (OSError, ValueError, TypeError):
                raise UnconfirmedTurn("Original upstream author submission is unresolved") from None
            if not _response_is_exact_zero(self.offer, row["response"]):
                raise UnconfirmedTurn("Author response identity or cost is unproved")
        return response

    def reconcile(self, key, lookup):
        """Close submission and verify each captured generation by readback only."""
        if type(key) is not bytes or sha256(key).hexdigest() != self.epoch:
            raise Unavailable("Original author evidence has no matching protected credential")
        with self._locked():
            data = self._read()
            data["closed"] = True
            self._save(data)
            rows = data["requests"]
            if not rows or not any(row["purpose"] == "main" for row in rows):
                raise UnconfirmedTurn("Author attempt has no recorded main request")
            seen = set()
            receipts = []
            for row in rows:
                response = row.get("response")
                if row["state"] != "captured" or type(response) is not dict:
                    raise UnconfirmedTurn("Author attempt has an unresolved upstream submission")
                identifier = response["id"]
                if identifier in seen:
                    raise UnconfirmedTurn("Author generations do not uniquely match submitted requests")
                seen.add(identifier)
                try:
                    generation = lookup(identifier, key)
                    if not verified_ordinary_generation(self.offer, response, generation):
                        raise ValueError()
                except (OSError, ValueError, KeyError, TypeError):
                    raise UnconfirmedTurn("Author generation identity or zero cost is unproved") from None
                receipts.append({"ordinal": row["ordinal"], "purpose": row["purpose"],
                                 "request_sha256": row["request_sha256"], "generation": identifier,
                                 "model": generation["model"], "upstream": generation["provider_name"],
                                 "total_cost": 0})
            data["verified"] = receipts
            self._save(data)
            return {"binding": self.binding, "requests": tuple(receipts)}

    def verified_receipt(self):
        """Read finalized protected evidence for use before checkout adoption."""
        with self._locked():
            record = self._read()
            rows = record.get("requests")
            verified = record.get("verified")
            if (
                record.get("closed") is not True or type(verified) is not list or not verified
                or len(verified) != len(rows) or not any(row.get("purpose") == "main" for row in verified)
            ):
                raise UnconfirmedTurn("Protected author result has no finalized generation evidence")
            seen = set()
            for ordinal, (actual, receipt) in enumerate(zip(rows, verified, strict=True), 1):
                response = actual.get("response", {})
                if (
                    actual.get("state") != "captured" or actual.get("ordinal") != ordinal
                    or type(receipt.get("generation")) is not str or receipt["generation"] in seen
                    or any(receipt.get(key) != actual.get(key) for key in ("ordinal", "purpose", "request_sha256"))
                    or not verified_ordinary_generation(self.offer, response, {
                        "id": receipt.get("generation"), "model": receipt.get("model"),
                        "provider_name": receipt.get("upstream"), "total_cost": receipt.get("total_cost"),
                    })
                ):
                    raise UnconfirmedTurn("Protected author generation evidence differs from the original")
                seen.add(receipt["generation"])
            return {"binding": self.binding, "requests": tuple(verified)}


def post_author_request(journal, body, *, purpose, key):
    """Submit only to the exact OpenRouter path through the protected relay."""
    if type(journal) is not AuthorGenerationJournal or type(key) is not bytes:
        raise Unavailable("Ordinary author relay is not enrolled")
    account = ordinary_account(journal.offer, key=key)
    if not account or account["remaining"] <= 0 or not journal.offer.current(time.time()):
        raise Unavailable("Ordinary author endpoint or account allowance is unavailable")

    def send(wire, credential):
        connection = HTTPSConnection("openrouter.ai", timeout=90)
        try:
            connection.request("POST", "/api/v1/chat/completions", body=_canonical(wire), headers={
                "Authorization": "Bearer " + credential.decode("ascii"),
                "Content-Type": "application/json",
            })
            response = connection.getresponse()
            data = response.read(_MAX_WIRE_BYTES + 1)
            if response.status != 200 or len(data) > _MAX_WIRE_BYTES:
                raise UnconfirmedTurn("Original author HTTP result is unresolved")
            return json.loads(data)
        finally:
            connection.close()

    return journal.forward(body, purpose=purpose, key=key, send=send)


def reconcile_author_requests(journal, key):
    """Recheck OpenRouter generation receipts without a POST capability."""
    if type(journal) is not AuthorGenerationJournal:
        raise Unavailable("Ordinary author relay is not enrolled")
    return journal.reconcile(key, lambda identifier, credential: _get(
        "/api/v1/generation?id=" + identifier, credential,
    ))
