"""Owner correspondence in existing private Controls custody."""

import argparse
import json
import os
import re
from hashlib import sha256
from pathlib import Path
from time import time
from uuid import UUID, uuid4

from .ops_admin import DEFINITIONS, Capability
from .ops_controls import Controls, private_file

# Pin reviewed actions. New catalog entries require a separate decision.
from .ops_drafts import DRAFTS

ACTIONS = {name.removeprefix("draft_") for name in DRAFTS} | {
    "recover_stopped_coordinator",
    "reconcile_stopped_coordinator",
    "break_glass_release_rollback",
    "restore_operations_service",
}
TOOLS = {"request_" + action: DEFINITIONS[action] for action in ACTIONS}
STATUS = "get_request_status"
NEXT = {
    "requested": {"declined", "held", "reviewing"},
    "reviewing": {"held", "declined", "submitted", "uncertain", "verified"},
    "held": {"reviewing", "declined"},
    "submitted": {"verified", "uncertain", "known_unsent"},
    "uncertain": {"verified", "known_unsent"},
}
_ARCHIVE_NEXT = {
    "reviewing": {"submitted"},
    "submitted": {"verified", "uncertain", "failed"},
    "uncertain": {"verified", "failed"},
}
REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")


def canonical(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))


def identifier(value):
    if type(value) is not str or str(UUID(value)) != value or UUID(value).version != 4:
        raise ValueError("Expected a fresh canonical UUID4")
    return value


class Inbox:
    def __init__(self, controls, *, authorize=None):
        self.controls = controls
        self.authorize = authorize
        with controls._db(write=True) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS owner_requests(
                id TEXT PRIMARY KEY, principal TEXT NOT NULL, project TEXT NOT NULL,
                nonce TEXT NOT NULL, revision TEXT NOT NULL, action TEXT NOT NULL,
                payload TEXT NOT NULL, created REAL NOT NULL, state TEXT NOT NULL,
                UNIQUE(principal,project,nonce))""")
            db.execute("""CREATE TABLE IF NOT EXISTS owner_reports(
                seq INTEGER PRIMARY KEY, id TEXT NOT NULL, state TEXT NOT NULL,
                owner TEXT NOT NULL, receipt TEXT UNIQUE NOT NULL, reported REAL NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS owner_archive_observations(
                receipt TEXT PRIMARY KEY REFERENCES owner_reports(receipt),
                evidence TEXT NOT NULL)""")

    def submit(self, principal, project, revision, definition, arguments):
        values = dict(arguments)
        nonce = identifier(values.pop("request_id"))
        exercise = values.pop("qualification_only", False)
        if self.authorize is not None and exercise is not True:
            raise ValueError("Inert qualification required")
        if type(exercise) is not bool or values.get("project", "UIF") != "UIF":
            raise ValueError("Invalid scope")
        definition.validate(values)
        payload = canonical(values)
        if len(payload) > 30000:
            raise ValueError("Request too large")
        action = definition.capability.value
        with self.controls._db(write=True) as db:
            if self.authorize is not None:
                self.authorize(action, nonce)
            row = db.execute(
                "SELECT * FROM owner_requests WHERE principal=? AND project=? AND nonce=?",
                (principal, project, nonce),
            ).fetchone()
            if row:
                if (
                    row["action"],
                    row["payload"],
                    row["revision"],
                    row["state"] == "qualification",
                ) != (action, payload, revision, exercise):
                    raise ValueError("Conflicting request")
                return row["id"]
            now = time()
            if (
                db.execute(
                    "SELECT count(*) FROM owner_requests WHERE created>?", (now - 3600,)
                ).fetchone()[0]
                >= 120
            ):
                raise ValueError("Request limit reached")
            if (
                not exercise
                and db.execute(
                    """SELECT 1 FROM owner_requests WHERE project=? AND action=? AND payload=?
                AND state NOT IN ('qualification','declined','verified','known_unsent','failed')""",
                    (project, action, payload),
                ).fetchone()
            ):
                raise ValueError("Reconcile the original request")
            ref = str(uuid4())
            db.execute(
                "INSERT INTO owner_requests VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    ref,
                    principal,
                    project,
                    nonce,
                    revision,
                    action,
                    payload,
                    now,
                    "qualification" if exercise else "requested",
                ),
            )
            if self.authorize is not None:
                self.authorize(action, nonce)
            return ref

    def status(self, principal, project, ref):
        with self.controls._db() as db:
            row = db.execute(
                """SELECT r.id,r.action,r.state,r.revision,r.nonce,EXISTS(
                    SELECT 1 FROM owner_reports p JOIN owner_archive_observations a USING(receipt)
                    WHERE p.id=r.id AND p.state=r.state AND p.state<>'submitted') AS archive_observed
                FROM owner_requests r WHERE r.id=? AND r.principal=? AND r.project=?""",
                (identifier(ref), principal, project),
            ).fetchone()
            if not row or (self.authorize is not None and row["state"] != "qualification"):
                raise ValueError("Unknown reference")
            if self.authorize is not None:
                self.authorize(row["action"], row["nonce"])
            return {
                "reference": row["id"],
                "capability": row["action"],
                "state": row["state"],
                "release": row["revision"],
                "source": "owner_archive_readback"
                if row["archive_observed"]
                else "manual_owner_review",
                "execution_authority": False,
            }

    def inspect(self, ref=None):
        with self.controls._db() as db:
            if ref is None:
                return [
                    dict(row)
                    for row in db.execute("""SELECT id,action,state,created FROM owner_requests
                    WHERE state NOT IN ('qualification','declined','verified','known_unsent','failed') ORDER BY created LIMIT 100""")
                ]
            row = db.execute(
                "SELECT * FROM owner_requests WHERE id=?", (identifier(ref),)
            ).fetchone()
            if not row:
                raise ValueError("Unknown reference")
            d = DEFINITIONS[row["action"]]
            reports = []
            for item in db.execute(
                """SELECT p.*,a.evidence FROM owner_reports p
                LEFT JOIN owner_archive_observations a USING(receipt)
                WHERE p.id=? ORDER BY p.seq""",
                (ref,),
            ):
                report = dict(item)
                evidence = report.pop("evidence")
                if evidence is not None:
                    report["evidence"] = json.loads(evidence)
                reports.append(report)
            return dict(
                dict(row),
                owner=d.owner.value,
                permission=d.required_permission,
                target=d.target,
                readback=d.readback,
                rollback=d.rollback,
                independent=d.local_only,
                reports=reports,
            )

    def report(self, ref, expected, state, owner, receipt):
        with self.controls._db(write=True) as db:
            self._record(db, ref, expected, state, owner, receipt)

    @staticmethod
    def _record(db, ref, expected, state, owner, receipt, *, archive_evidence=None):
        next_states = NEXT if archive_evidence is None else _ARCHIVE_NEXT
        if state not in next_states.get(expected, ()) or not REF.fullmatch(receipt):
            raise ValueError("Invalid report")
        row = db.execute(
            "SELECT action,state FROM owner_requests WHERE id=?", (identifier(ref),)
        ).fetchone()
        if (
            not row
            or row["state"] != expected
            or owner != DEFINITIONS[row["action"]].owner.value
            or (
                archive_evidence is not None
                and row["action"] != Capability.ARCHIVE_VERIFY
            )
        ):
            raise ValueError("Stale or mismatched report")
        db.execute(
            "INSERT INTO owner_reports(id,state,owner,receipt,reported) VALUES(?,?,?,?,?)",
            (ref, state, owner, receipt, time()),
        )
        db.execute("UPDATE owner_requests SET state=? WHERE id=?", (state, ref))
        if archive_evidence is not None:
            db.execute(
                "INSERT INTO owner_archive_observations(receipt,evidence) VALUES(?,?)",
                (receipt, canonical(archive_evidence)),
            )


class Requests:
    def __init__(self, core, config, names, *, qualification=None):
        if (
            type(names) is not list
            or not names
            or any(type(n) is not str or n not in TOOLS for n in names)
            or len(set(names)) != len(names)
            or core.project.get("repository") != "maldous/uif"
            or core.project.get("enrolled") is not True
            or not re.fullmatch("[a-f0-9]{40}", core.revision)
        ):
            raise ValueError("Invalid owner request binding")
        self.names = tuple(names) + (STATUS,)
        controls = core.controls
        authorize = None
        if qualification is not None:
            deployment, authorize = qualification
            if controls is not None or core.standby or not callable(authorize):
                raise ValueError("Invalid qualification scope")
            # Keep the existing database private to this inbox. Never attach
            # controls to the monitor or reuse another invocation's records.
            directory = core.history.root.parent / "receipts"
            os.close(private_file(directory / "controls.db", os.O_RDONLY))
            controls = Controls(directory)
            config = dict(config, deployment=deployment)
        self.principal = sha256(canonical(config).encode()).hexdigest()
        self.project = str(UUID(core.project["id"]))
        self.revision = core.revision
        self.inbox = Inbox(controls, authorize=authorize)

    def tools(self):
        from mcp import types

        for name in self.names:
            read = name == STATUS
            if read:
                fields = {"reference": {"type": "string", "format": "uuid"}}
                required = ["reference"]
                description = "Read Morgan's request status from the private owner's recorded outcomes."
            else:
                d = TOOLS[name]
                fields = {k: v.schema() for k, v in d.fields}
                if "project" in fields:
                    fields["project"]["const"] = "UIF"
                fields.update(
                    request_id={
                        "type": "string",
                        "format": "uuid",
                        "description": "Fresh UUID4. Reuse for retries of the identical request.",
                    },
                    qualification_only={
                        "type": "boolean",
                        "description": "Record an inert test excluded from owner work.",
                    },
                )
                required = ["request_id"] + [k for k, v in d.fields if not v.optional]
                description = f"Request private owner review of {d.capability.value} for UIF. Never include secrets. No approval or execution."
                if self.inbox.authorize is not None:
                    fields["qualification_only"]["const"] = True
                    required.append("qualification_only")
                    description = f"Record the authorized inert qualification of {d.capability.value}. No owner work or execution."
            yield types.Tool(
                name=name,
                description=description,
                inputSchema={
                    "type": "object",
                    "properties": fields,
                    "required": required,
                    "additionalProperties": False,
                },
                annotations=types.ToolAnnotations(
                    readOnlyHint=read,
                    destructiveHint=False,
                    idempotentHint=True,
                    openWorldHint=False,
                ),
            )

    def call(self, name, args):
        if name not in self.names or type(args) is not dict:
            raise ValueError("Invalid tool")
        if name == STATUS:
            if set(args) != {"reference"}:
                raise ValueError("Invalid reference")
            ref = args["reference"]
        else:
            ref = self.inbox.submit(
                self.principal, self.project, self.revision, TOOLS[name], args
            )
        result = self.inbox.status(self.principal, self.project, ref)
        if self.inbox.authorize is not None and result["release"] != self.revision:
            raise ValueError("Unknown reference")
        return result


def main():
    from .ops_archive import ArchiveRequests

    os.umask(0o077)
    parser = argparse.ArgumentParser(
        description="Private Foo owner receipt log and explicit archive verification."
    )
    cmd = parser.add_subparsers(dest="command", required=True)
    cmd.add_parser("list")
    cmd.add_parser("show").add_argument("reference")
    record = cmd.add_parser("record")
    for name in ("reference", "expected", "state", "owner", "receipt"):
        record.add_argument(name)
    for name in ("preview-archive", "verify-archive", "reconcile-archive"):
        archive = cmd.add_parser(name)
        archive.add_argument("reference")
        archive.add_argument("--project-id", required=True)
        archive.add_argument("--release", required=True)
        if name == "verify-archive":
            archive.add_argument("--confirmation", required=True)
    args = parser.parse_args()
    directory = Path.home() / ".local/state/uif-operations/receipts"
    if os.getuid() == 0 or not (directory / "controls.db").is_file():
        raise PermissionError("Existing nonprivileged owner custody required")
    if args.command.endswith("-archive"):
        from .ops_runtime import options
        from .revision import SOURCE
        from .service import CONFIG, read

        options(CONFIG / "operations.json", SOURCE["commit"])
        binding = json.loads(read(CONFIG / "binding.json"))
        if binding["project_id"] != args.project_id or (
            args.command != "reconcile-archive" and args.release != SOURCE["commit"]
        ):
            raise PermissionError(
                "Archive request outside the current installed owner binding"
            )
        inbox = Inbox(Controls(directory))
        verifier = ArchiveRequests(
            inbox, directory.parent / "history", args.project_id, args.release
        )
        if args.command == "preview-archive":
            result = verifier.preview(args.reference)
        elif args.command == "verify-archive":
            result = verifier.verify(args.reference, args.confirmation)
        else:
            result = verifier.reconcile(args.reference)
        print(json.dumps(result, indent=2))
        return
    inbox = Inbox(Controls(directory))
    if args.command == "record":
        inbox.report(
            args.reference, args.expected, args.state, args.owner, args.receipt
        )
    print(json.dumps(inbox.inspect(getattr(args, "reference", None)), indent=2))


if __name__ == "__main__":
    main()
