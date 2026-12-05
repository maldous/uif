"""Return the exact accepted source-free report to Core's publisher stage."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re

from .native_model_adapter import ModelResult, TurnKey, Unavailable
from .stokowski_native_provider_runner import ModelCall, NativeStage


def _snapshot(stage: NativeStage, publication) -> tuple[str, str, dict]:
    directory = publication._open_scoped_directory(stage.workspace, (".stokowski",))
    try:
        record = json.loads(publication._read_regular_bytes(
            publication.RECORD.name, dir_fd=directory, max_bytes=1024 * 1024,
        ))
        current_binding = json.loads(publication._read_regular_bytes(
            publication.BINDING.name, dir_fd=directory, max_bytes=64 * 1024,
        ))
    finally:
        os.close(directory)
    if type(record) is not dict or set(record) != {
        "binding", "accepted_review", "publication_intent",
    }:
        raise ValueError("Source-free publication requires its original unsettled intent")

    binding = record["binding"]
    review = record["accepted_review"]
    intent = record["publication_intent"]
    if (
        type(binding) is not dict
        or binding.get("kind") != "source-free"
        or binding.get("state") != "independent-review"
        or binding.get("issue") != stage.issue_identifier
        or binding.get("issue_id") != stage.issue_id
        or binding.get("candidate") != stage.issue_id
        or type(binding.get("run")) is not int
        or binding["run"] != stage.run
        or binding.get("scope_sha256") != stage.scope_sha256
        or binding != current_binding
        or type(review) is not dict
        or not ("summary" in review or "claims" in review)
        or publication.full_accept(review, binding) is not True
        or publication.source_free_clean(stage.workspace) is not True
        or os.path.lexists(stage.workspace / ".stokowski" / "report.json")
        or type(intent) is not dict
        or set(intent) != {"binding", "operation"}
        or intent.get("binding") != binding
        or type(intent.get("operation")) is not str
        or not re.fullmatch(r"[0-9a-f]{32}", intent["operation"])
    ):
        raise ValueError("Accepted source-free publication no longer matches native custody")

    evidence = json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
    return intent["operation"], hashlib.sha256(evidence).hexdigest(), review


@dataclass(frozen=True)
class NativeSourceFreePublisher:
    """Return report bytes only. Core checks acceptance and writes to Linear."""

    stage: NativeStage
    turn: TurnKey
    record_sha256: str
    publication: object

    async def __call__(self, call: ModelCall) -> ModelResult:
        if (type(call) is not ModelCall or call.stage != self.stage or call.turn != self.turn
                or not callable(call.assert_current)):
            raise Unavailable("Inputs do not match the registered source-free publication")

        await call.assert_current()
        try:
            operation, digest, review = await asyncio.to_thread(
                _snapshot, self.stage, self.publication,
            )
        except (KeyError, OSError, TypeError, ValueError) as exc:
            raise Unavailable("Source-free publication requires reconciliation") from exc
        if operation != self.turn.invocation or digest != self.record_sha256:
            raise Unavailable("Source-free publication changed after registration")

        report = "```json\n" + json.dumps(review, sort_keys=True) + "\n```"
        return ModelResult(self.turn, "source-free-publication:" + operation, report)


def register_native_source_free_publication(
    stage: NativeStage, *, runner: str, model: str, publication,
) -> NativeSourceFreePublisher:
    """Bind one publisher to the matching already-admitted Core preflight."""

    if (type(stage) is not NativeStage or (stage.stage, stage.role) != ("publish", "publish")
            or not isinstance(stage.workspace, Path) or not stage.workspace.is_absolute()
            or not isinstance(runner, str) or not runner.strip()
            or not isinstance(model, str) or not model.strip()):
        raise ValueError("Invalid native source-free publication stage")
    operation, digest, _ = _snapshot(stage, publication)
    turn = TurnKey(stage.issue_id, stage.stage, stage.run, stage.attempt,
                   operation, runner, model)
    return NativeSourceFreePublisher(stage, turn, digest, publication)
