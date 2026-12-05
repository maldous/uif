"""Deterministic sender for Core's already-authorized Git publication turn.

Core remains the authority for issue custody, accepted review, publication
preflight, and canonical settlement.  This module only adapts one registered
``publish`` model call to an injected normal protected GitHub publisher.  It
does not discover credentials or provide a ``git``/``gh`` implementation: a
runtime may mount a publisher only when that existing authenticated port can
distinguish a proved pre-send refusal from an uncertain write.
"""

from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import re
from typing import Awaitable, Callable

from .native_model_adapter import ModelResult, Unavailable, UnconfirmedTurn
from .stokowski_native_provider_runner import ModelCall, NativeStage


_HEX32 = re.compile(r"[0-9a-f]{32}")
_HEX40 = re.compile(r"[0-9a-f]{40}")
_HEX64 = re.compile(r"[0-9a-f]{64}")
_REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
_BINDING_FIELDS = {
    "issue", "issue_id", "state", "run", "scope_sha256", "candidate",
    "branch", "repo", "base", "kind", "invocation",
    "integration_baseline", "human_context_sha256",
}


@dataclass(frozen=True)
class GitPublicationBinding:
    issue: str
    issue_id: str
    state: str
    run: int
    scope_sha256: str
    candidate: str
    branch: str
    repo: str
    base: str
    kind: str
    invocation: str
    integration_baseline: str
    human_context_sha256: str


@dataclass(frozen=True)
class RegisteredGitPublication:
    """Exact Core preflight record admitted to one native publish call."""

    stage: NativeStage
    runner: str
    model: str
    binding: GitPublicationBinding
    operation: str
    record_sha256: str


@dataclass(frozen=True)
class ProtectedGitPublicationRequest:
    """Immutable request for an existing normal protected publisher port."""

    workspace: Path
    binding: GitPublicationBinding
    operation: str
    record_sha256: str
    observation: str
    assert_current: Callable[[], Awaitable[None]]


@dataclass(frozen=True)
class ProtectedGitPublicationReceipt:
    """Correlated terminal response; Core canonical readback is still decisive."""

    binding: GitPublicationBinding
    operation: str
    candidate: str
    pr_url: str


ProtectedPublisher = Callable[
    [ProtectedGitPublicationRequest], Awaitable[ProtectedGitPublicationReceipt]
]


def _plain_record(record: object) -> dict:
    if type(record) is not dict or set(record) != {
        "binding", "accepted_review", "publication_intent",
    }:
        raise ValueError("Only an unsettled full Git publication record is supported")
    return record


def _safe_ref(value: object) -> bool:
    return (
        type(value) is str
        and bool(value)
        and not value.startswith(("-", "refs/"))
        and not value.endswith(("/", "."))
        and not any(token in value for token in ("..", "@{", "\\", " ", "~", "^", ":", "?", "*", "["))
    )


def _binding(value: object) -> GitPublicationBinding:
    if type(value) is not dict or set(value) != _BINDING_FIELDS:
        raise ValueError("Full Git publication binding is incomplete")
    binding = GitPublicationBinding(**value)
    if (
        not all(type(item) is str and item for item in (binding.issue, binding.issue_id))
        or binding.state != "independent-review"
        or type(binding.run) is not int
        or binding.run <= 0
        or not _HEX64.fullmatch(binding.scope_sha256)
        or not _HEX40.fullmatch(binding.candidate)
        or not _HEX40.fullmatch(binding.integration_baseline)
        or not _HEX32.fullmatch(binding.invocation)
        or not _HEX64.fullmatch(binding.human_context_sha256)
        or binding.kind != "git"
        or not _REPOSITORY.fullmatch(binding.repo)
        or not _safe_ref(binding.branch)
        or not _safe_ref(binding.base)
    ):
        raise ValueError("Full Git publication binding is invalid")
    return binding


def validated_git_publication_binding(value: object) -> GitPublicationBinding:
    """Validate the exact ordinary full-Git binding shared with publisher ports."""
    return _binding(value)


def _snapshot(publication, workspace: Path) -> tuple[dict, GitPublicationBinding, str, str]:
    record = _plain_record(publication.read(workspace, publication.RECORD))
    binding = _binding(record["binding"])
    if publication.full_accept(record["accepted_review"], record["binding"]) is not True:
        raise ValueError("Independent review does not accept this exact full Git candidate")
    if publication.clean_head(workspace, record["binding"]) is not True:
        raise ValueError("Accepted Git candidate is no longer the clean exact branch head")
    intent = record["publication_intent"]
    if (
        type(intent) is not dict
        or set(intent) != {"binding", "operation"}
        or intent.get("binding") != record["binding"]
        or type(intent.get("operation")) is not str
        or not _HEX32.fullmatch(intent["operation"])
    ):
        raise ValueError("Durable publication intent is not bound to this candidate")
    encoded = json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
    return record, binding, intent["operation"], hashlib.sha256(encoded).hexdigest()


def register_native_git_publication(
    stage: NativeStage, *, runner: str, model: str, publication,
) -> RegisteredGitPublication:
    """Bind the current Core record before constructing a ``ReservedSender``.

    The returned operation is the only valid ``ReservedSender.invocation`` for
    this registration.  Registration performs no remote observation or write;
    Core's preflight must already have saved and durably tracked the intent.
    """
    if (
        type(stage) is not NativeStage
        or stage.stage != "publish"
        or stage.role != "publish"
        or not isinstance(stage.workspace, Path)
        or not stage.workspace.is_absolute()
        or not isinstance(runner, str)
        or not runner.strip()
        or not isinstance(model, str)
        or not model.strip()
    ):
        raise ValueError("Native publication registration is invalid")
    _record, binding, operation, digest = _snapshot(publication, stage.workspace)
    if (
        binding.issue_id != stage.issue_id
        or binding.issue != stage.issue_identifier
        or binding.run != stage.run
        or binding.scope_sha256 != stage.scope_sha256
    ):
        raise ValueError("Native publish stage does not match the accepted candidate")
    return RegisteredGitPublication(stage, runner, model, binding, operation, digest)


def _matching_call(call: object, registered: RegisteredGitPublication) -> bool:
    if type(call) is not ModelCall or call.stage != registered.stage:
        return False
    turn = call.turn
    stage = call.stage
    return (
        turn.issue_id == stage.issue_id
        and turn.stage == stage.stage
        and turn.run == stage.run
        and turn.attempt == stage.attempt
        and turn.invocation == registered.operation
        and turn.runner == registered.runner
        and turn.model == registered.model
        and isinstance(call.prompt, str)
        and bool(call.prompt.strip())
        and callable(getattr(call, "assert_current", None))
    )


def _canonical_receipt(canonical: object, registered: RegisteredGitPublication) -> dict:
    if type(canonical) is not dict or canonical.get("binding") != asdict(registered.binding):
        raise ValueError("Canonical publication readback belongs to another candidate")
    pr = canonical.get("pr")
    if (
        type(pr) is not dict
        or type(pr.get("url")) is not str
        or not re.fullmatch(
            rf"https://github\.com/{re.escape(registered.binding.repo)}/pull/[1-9][0-9]*",
            pr["url"],
        )
        or canonical.get("integration_status") not in {"ahead", "identical"}
    ):
        raise ValueError("Canonical protected GitHub receipt is incomplete")
    return canonical


def _result(call: ModelCall, canonical: dict) -> ModelResult:
    pr = canonical["pr"]
    report = {
        "summary": "The exact accepted candidate is merged through the protected GitHub path.",
        "verdict": "complete",
        "claims": [{
            "claim": "Core independently read back the exact merged candidate and integration history.",
            "evidence": pr["url"],
            "source": "Core publication.canonical GitHub readback",
        }],
        "routing": {
            "issue": call.stage.issue_identifier,
            "state": call.stage.stage,
            "run": call.stage.run,
        },
    }
    text = "```json\n" + json.dumps(report, sort_keys=True) + "\n```"
    return ModelResult(call.turn, "github-publication:" + call.turn.invocation, text)


@dataclass(frozen=True)
class NativeGitPublisherSender:
    """One registered deterministic sender mounted at the model-runner seam."""

    registered: RegisteredGitPublication
    publication: object
    publish: ProtectedPublisher

    async def __call__(self, call: ModelCall) -> ModelResult:
        if (
            type(self.registered) is not RegisteredGitPublication
            or not callable(self.publish)
            or not _matching_call(call, self.registered)
        ):
            raise Unavailable("Inputs do not identify the registered native Git publication")

        try:
            record, binding, operation, digest = _snapshot(
                self.publication, self.registered.stage.workspace
            )
        except Exception as exc:
            raise Unavailable("Registered native Git publication changed before dispatch") from exc
        if (
            binding != self.registered.binding
            or operation != self.registered.operation
            or digest != self.registered.record_sha256
        ):
            raise Unavailable("Registered native Git publication changed before dispatch")

        try:
            observation = await asyncio.to_thread(
                self.publication.observe, self.registered.stage.workspace, record
            )
        except Exception as exc:
            raise Unavailable("Exact GitHub publication outcome cannot be observed") from exc

        if observation == "merged":
            try:
                canonical = _canonical_receipt(
                    await asyncio.to_thread(
                        self.publication.canonical, self.registered.stage.workspace, record
                    ),
                    self.registered,
                )
            except Exception as exc:
                raise Unavailable("Existing merge is not canonically settled") from exc
            return _result(call, canonical)
        if observation not in {"absent", "branch-present", "open"}:
            raise Unavailable("Original Git publication requires reconciliation")

        owner_assert_current = call.assert_current

        async def assert_current() -> None:
            try:
                await owner_assert_current()
                current = await asyncio.to_thread(
                    _snapshot, self.publication, self.registered.stage.workspace
                )
            except Exception as exc:
                raise RuntimeError("Native publication custody is no longer current") from exc
            _record, current_binding, current_operation, current_digest = current
            if (
                current_binding != self.registered.binding
                or current_operation != self.registered.operation
                or current_digest != self.registered.record_sha256
            ):
                raise RuntimeError("Native publication record changed before write")

        request = ProtectedGitPublicationRequest(
            self.registered.stage.workspace,
            self.registered.binding,
            self.registered.operation,
            self.registered.record_sha256,
            observation,
            assert_current,
        )
        try:
            receipt = await self.publish(request)
        except Unavailable:
            # The injected port may use this only for a proved pre-send refusal.
            raise
        except Exception as exc:
            raise UnconfirmedTurn("Protected GitHub publication outcome is unknown") from exc

        if (
            type(receipt) is not ProtectedGitPublicationReceipt
            or receipt.binding != self.registered.binding
            or receipt.operation != self.registered.operation
            or receipt.candidate != self.registered.binding.candidate
        ):
            raise UnconfirmedTurn("Protected publisher returned an uncorrelated receipt")

        try:
            current, current_binding, current_operation, current_digest = _snapshot(
                self.publication, self.registered.stage.workspace
            )
            if (
                current_binding != self.registered.binding
                or current_operation != self.registered.operation
                or current_digest != self.registered.record_sha256
            ):
                raise ValueError("Publication record changed during the protected write")
            if await asyncio.to_thread(
                self.publication.observe, self.registered.stage.workspace, current
            ) != "merged":
                raise ValueError("Protected publisher did not reach an exact merged outcome")
            canonical = _canonical_receipt(
                await asyncio.to_thread(
                    self.publication.canonical, self.registered.stage.workspace, current
                ),
                self.registered,
            )
            if receipt.pr_url != canonical["pr"]["url"]:
                raise ValueError("Protected publisher receipt differs from canonical PR")
        except Exception as exc:
            raise UnconfirmedTurn(
                "Protected GitHub publication completed without canonical confirmation"
            ) from exc
        return _result(call, canonical)
