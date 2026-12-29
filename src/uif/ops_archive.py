"""Verify one retained archive against the existing private history store."""

import gzip
import json
import os
import re
import sqlite3
import zlib
from contextlib import closing
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from time import time
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from .ops_admin import CONFIRMATION_SECONDS, DEFINITIONS, Capability, Owner
from .ops_controls import CoordinatorControls, private_file
from .ops_history import _PAGE, _RETENTION_DAYS, _private, _time
from .ops_requests import canonical, identifier

if TYPE_CHECKING:
    from .ops_requests import Inbox

_MAX_SEGMENT_BYTES = 2 * 1024 * 1024
_MAX_DECODED_BYTES = 4 * 1024 * 1024


def _segment_range(name, digest):
    DEFINITIONS[Capability.ARCHIVE_VERIFY].validate(
        {"segment": name, "archive_sha256": digest}
    )
    first_s, last_s, named_digest = name.removesuffix(".jsonl.gz").split("-")
    first, last = int(first_s), int(last_s)
    if named_digest != digest or first > last:
        raise ValueError("Archive request does not bind to one sealed segment")
    return first, last


def verify_segment(directory: Path, name: str, digest: str, *, now: datetime) -> dict:
    """Check a sealed segment without initializing, rewriting, or repairing history."""
    first, last = _segment_range(name, digest)

    directory = directory.absolute()
    _private(directory, directory=True)
    archive = directory / "archive"
    _private(archive, directory=True)
    database = directory / "history.db"
    os.close(private_file(database, os.O_RDONLY))
    with closing(
        sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=1)
    ) as db:
        db.row_factory = sqlite3.Row
        db.execute("begin")
        segment = db.execute(
            "select sha256,first,last,events,bytes from segment where name=?", (name,)
        ).fetchone()
        if segment is None:
            return {"result": "unavailable", "reason": "segment_unregistered"}
        receipts_present = (
            db.execute("select 1 from receipt limit 1").fetchone() is not None
        )
    if (
        (segment["sha256"], segment["first"], segment["last"]) != (digest, first, last)
        or type(segment["events"]) is not int
        or not 1 <= segment["events"] <= _PAGE
        or type(segment["bytes"]) is not int
        or not 1 <= segment["bytes"] <= _MAX_SEGMENT_BYTES
    ):
        return {"result": "failed", "reason": "manifest_mismatch"}

    try:
        with os.fdopen(private_file(archive / name, os.O_RDONLY), "rb") as stream:
            compressed = stream.read(segment["bytes"] + 1)
    except FileNotFoundError:
        return {"result": "failed", "reason": "sealed_file_missing"}
    if len(compressed) != segment["bytes"] or sha256(compressed).hexdigest() != digest:
        return {"result": "failed", "reason": "checksum_mismatch"}

    cutoff = (
        (now - timedelta(days=_RETENTION_DAYS))
        .astimezone(UTC)
        .isoformat(timespec="microseconds")
    )
    try:
        with gzip.GzipFile(fileobj=BytesIO(compressed)) as stream:
            decoded = stream.read(_MAX_DECODED_BYTES + 1)
        if len(decoded) > _MAX_DECODED_BYTES or not decoded.endswith(b"\n"):
            raise ValueError("Archive content exceeds bounds or is incomplete")
        lines = decoded.splitlines()
        if len(lines) != segment["events"]:
            raise ValueError("Archive row count differs from manifest")
        last_observed = first - 1
        gaps = 0
        for index, line in enumerate(lines):
            event = json.loads(line)
            seq = event.get("seq") if isinstance(event, dict) else None
            if (
                type(seq) is not int
                or not last_observed < seq <= last
                or (index == 0 and seq != first)
            ):
                raise ValueError("Archive row sequence differs from manifest")
            at = _time(event.get("at"))
            if at is None or at >= cutoff:
                raise ValueError("Archive row is outside active retention policy")
            last_observed = seq
            gaps += "gap" in event
        if last_observed != last:
            raise ValueError("Archive final row differs from manifest")
    except (EOFError, OSError, RecursionError, ValueError, zlib.error):
        return {"result": "failed", "reason": "invalid_sealed_content"}
    return {
        "result": "verified",
        "sha256": digest,
        "first": first,
        "last": last,
        "events": segment["events"],
        "gap_markers": gaps,
        "retention_days": _RETENTION_DAYS,
        "administrative_receipt_store": "present" if receipts_present else "empty",
    }


class ArchiveRequests:
    """One explicitly approved, listener-independent archive observation."""

    def __init__(
        self, inbox: "Inbox", history: Path, project: str, revision: str, *, clock=time
    ):
        if type(project) is not str or str(UUID(project)) != project:
            raise ValueError("Expected the custodian-verified Linear project UUID")
        if type(revision) is not str or not re.fullmatch(r"[0-9a-f]{40}", revision):
            raise ValueError("Expected the custodian-verified release revision")
        self.inbox = inbox
        self.history = history
        self.project = project
        self.revision = revision
        self.clock = clock

    def _request(self, db, reference):
        row = db.execute(
            "SELECT action,project,revision,state,payload FROM owner_requests WHERE id=?",
            (identifier(reference),),
        ).fetchone()
        if (
            row is None
            or row["action"] != Capability.ARCHIVE_VERIFY
            or row["project"] != self.project
            or row["revision"] != self.revision
            or row["state"] == "qualification"
        ):
            raise PermissionError(
                "Archive reference is outside the verified owner scope"
            )
        arguments = dict(
            DEFINITIONS[Capability.ARCHIVE_VERIFY].validate(json.loads(row["payload"]))
        )
        _segment_range(arguments["segment"], arguments["archive_sha256"])
        return row["state"], arguments

    def _preview(self, db, reference):
        state, arguments = self._request(db, reference)
        approval = db.execute(
            "SELECT state,owner,receipt,reported FROM owner_reports WHERE id=? ORDER BY seq DESC LIMIT 1",
            (reference,),
        ).fetchone()
        if (
            state != "reviewing"
            or approval is None
            or approval["state"] != "reviewing"
            or approval["owner"] != Owner.HISTORY
            or not approval["reported"]
            <= self.clock()
            < approval["reported"] + CONFIRMATION_SECONDS
        ):
            raise PermissionError(
                "Original request requires fresh private custodian review"
            )
        preview = {
            "reference": reference,
            "capability": Capability.ARCHIVE_VERIFY.value,
            "project": self.project,
            "release": self.revision,
            "arguments": arguments,
            "retention_days": _RETENTION_DAYS,
            "review_receipt": approval["receipt"],
            "expires_at": approval["reported"] + CONFIRMATION_SECONDS,
        }
        return preview | {
            "confirmation": sha256(canonical(preview).encode()).hexdigest()
        }

    def preview(self, reference):
        with self.inbox.controls._db() as db:
            db.execute("begin")
            return self._preview(db, reference)

    def verify(self, reference, confirmation):
        with CoordinatorControls(self.inbox.controls)._writer():
            with self.inbox.controls._db(write=True) as db:
                preview = self._preview(db, reference)
                if confirmation != preview["confirmation"]:
                    raise PermissionError(
                        "Confirmation does not match the current archive preview"
                    )
                self._record(
                    db,
                    reference,
                    "reviewing",
                    "submitted",
                    {
                        "confirmation": confirmation,
                        "retention_days": preview["retention_days"],
                    },
                )
            return self._observe(reference, "submitted", preview["arguments"])

    def reconcile(self, reference):
        with CoordinatorControls(self.inbox.controls)._writer():
            with self.inbox.controls._db() as db:
                db.execute("begin")
                state, arguments = self._request(db, reference)
                original = db.execute(
                    """SELECT a.evidence FROM owner_reports p
                    JOIN owner_archive_observations a USING(receipt)
                    WHERE p.id=? AND p.state='submitted' ORDER BY seq DESC LIMIT 1""",
                    (reference,),
                ).fetchone()
                if original is None:
                    raise PermissionError(
                        "No original owner archive submission to reconcile"
                    )
                if state not in {"submitted", "uncertain"}:
                    return {"reference": reference, "state": state}
                retention = json.loads(original["evidence"])["retention_days"]
                if retention != _RETENTION_DAYS:
                    raise PermissionError(
                        "Original archive retention policy is unavailable"
                    )
            return self._observe(reference, state, arguments)

    def _observe(self, reference, prior, arguments):
        try:
            evidence = verify_segment(
                self.history,
                arguments["segment"],
                arguments["archive_sha256"],
                now=datetime.fromtimestamp(self.clock(), UTC),
            )
        except (OSError, sqlite3.Error):
            evidence = {
                "result": "unavailable",
                "reason": "archive_observation_unavailable",
            }
        state = (
            evidence["result"] if evidence["result"] != "unavailable" else "uncertain"
        )
        if state != prior:
            with self.inbox.controls._db(write=True) as db:
                self._record(db, reference, prior, state, evidence)
        return {"reference": reference, "state": state, "evidence": evidence}

    def _record(self, db, reference, prior, state, evidence):
        self.inbox._record(
            db,
            reference,
            prior,
            state,
            Owner.HISTORY.value,
            "archive-" + str(uuid4()),
            archive_evidence=evidence,
        )
