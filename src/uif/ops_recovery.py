"""Lifecycle guards and an explicit, local-only recovery command for uif.service."""

import argparse
import fcntl
import json
import os
import re
import socket
import sqlite3
import subprocess
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
from time import monotonic, sleep

from .deployment import _release
from .engine import private
from .ops_controls import (
    EffectReceipt,
    Intent,
    _encoded,
    _identifier,
    private_directory,
    private_file,
)


@dataclass(frozen=True)
class DeliveryState:
    revision: str
    generation: str
    identity: str
    mode: str
    active: int
    unsettled: int
    exclusive: bool


@dataclass(frozen=True)
class LifecycleProof:
    intent: str
    predecessor: DeliveryState
    successor: DeliveryState | None
    predecessor_exited: bool
    successor_ready: bool


_MODES = {
    "drain_delivery": "drain",
    "pause_delivery": "pause",
    "resume_authorized_delivery": "admit",
}


class Lifecycle:
    """The existing owner supplies the state, write guard and original destination readback."""

    def __init__(self, observe, authorize_resume, change_mode, handoff, readback):
        self._observe = observe
        self._authorize_resume = authorize_resume
        self._change_mode = change_mode
        self._handoff = handoff
        self._readback = readback

    def preview(self, actor, action, args, revision):
        original = self._observe()
        if (
            not isinstance(original, DeliveryState)
            or not original.exclusive
            or original.revision != revision
        ):
            raise PermissionError("Lifecycle requires the verified current coordinator")
        return asdict(original)

    def execute(self, intent: Intent, before_effect) -> EffectReceipt | None:
        original = self._observe()
        if (
            not isinstance(original, DeliveryState)
            or not original.exclusive
            or original.revision != intent.revision
            or intent.target != asdict(original)
        ):
            raise PermissionError("Lifecycle requires the verified current coordinator")
        action = intent.action
        if action in {"restart_uif", "shutdown_uif"}:
            if (
                original.mode != "drain"
                or original.active != 0
                or original.unsettled != 0
            ):
                raise RuntimeError(
                    "Lifecycle transition requires a completed drain and effect readback"
                )
            before_effect()
            # This owner path hands off an exact predecessor receipt. The operation
            # remains uncertain until the authorized external observer proves the result.
            self._handoff(intent, original)
            return None

        if action not in _MODES:
            raise ValueError("Unknown lifecycle intent")
        mode = _MODES[action]
        relaxes_hold = mode == "admit" or (original.mode == "pause" and mode == "drain")
        if relaxes_hold and (
            original.mode not in {"drain", "pause"}
            or original.unsettled != 0
            or self._authorize_resume(intent, original) is not True
        ):
            raise PermissionError(
                "Relaxing the delivery hold requires fresh authorization"
            )
        before_effect()
        self._change_mode(mode, original)
        return self.readback(intent)

    def readback(self, intent):
        original = DeliveryState(**intent.target)
        if intent.action in {"restart_uif", "shutdown_uif"}:
            return self._verify_handoff(intent, original)
        current = self._observe()
        if (
            current.exclusive
            and current.mode == _MODES.get(intent.action)
            and (current.identity, current.revision, current.generation)
            == (original.identity, original.revision, original.generation)
        ):
            return EffectReceipt(intent.id, current.identity)
        return None

    def _verify_handoff(self, intent, original):
        # The trusted observer reads the durable handoff and current installed unit.
        proof = self._readback(intent)
        if (
            not isinstance(proof, LifecycleProof)
            or proof.intent != intent.id
            or proof.predecessor != original
            or proof.predecessor_exited is not True
        ):
            return None
        successor = proof.successor
        if intent.action == "shutdown_uif" and successor is None:
            return EffectReceipt(intent.id, original.identity)
        if (
            intent.action == "restart_uif"
            and isinstance(successor, DeliveryState)
            and proof.successor_ready is True
            and successor.exclusive
            and successor.identity != original.identity
            and successor.revision == original.revision
            and successor.generation == original.generation
            and successor.mode in {"drain", "pause"}
        ):
            return EffectReceipt(intent.id, successor.identity)
        return None


@dataclass(frozen=True)
class OperationKey:
    operation: str
    issue: str
    generation: str
    attempt: int
    stage: str
    revision: str


class OperationRecovery:
    """Resume only an unchanged, authorized operation with a known unsent step."""

    def __init__(self, observe, authorize_repair, read_original, resume_original):
        self._observe = observe
        self._authorize_repair = authorize_repair
        self._read_original = read_original
        self._resume_original = resume_original

    def preview(self, actor, action, args, revision):
        if action not in {"prepare_repair", "request_reconciliation"}:
            return None
        key = self._observe(actor, args["operation"])
        if (
            not isinstance(key, OperationKey)
            or key.operation != args["operation"]
            or key.revision != revision
        ):
            raise PermissionError(
                "Original operation could not be bound to this proposal"
            )
        return asdict(key)

    def execute(self, intent, before_effect):
        key = OperationKey(**intent.target)
        if (
            key.revision != intent.revision
            or key.operation != intent.payload["operation"]
        ):
            raise PermissionError("Original operation target differs from confirmation")
        readback = self._read_original(intent.actor, key)
        if intent.action == "request_reconciliation":
            if readback == "verified":
                return EffectReceipt(intent.id, key.operation)
            return None
        if intent.action != "prepare_repair":
            raise ValueError("Unknown operation repair intent")
        if (
            readback != "unsent"
            or self._observe(intent.actor, key.operation) != key
            or self._authorize_repair(intent.actor, key) is not True
        ):
            raise PermissionError("Original operation is not eligible for repair")
        # The established owner submits the original step and records its original receipt.
        return self._resume_original(intent, key, before_effect)

    def readback(self, intent):
        key = OperationKey(**intent.target)
        if self._read_original(intent.actor, key) == "verified":
            return EffectReceipt(intent.id, key.operation)
        return None


class DiagnosticWindow:
    """An owner-thread diagnostic overlay whose effective value expires by monotonic time."""

    def __init__(self, clock=monotonic):
        self._clock = clock
        self._expires = None

    def enabled(self):
        return self._expires is not None and self._clock() < self._expires

    def preview(self, actor, action, args, revision):
        if action != "prepare_configuration_change":
            return None
        return {
            "effect": "debug",
            "revision": revision,
            "minutes": args["debug_minutes"],
        }

    def execute(self, intent, before_effect):
        if intent.action != "prepare_configuration_change":
            raise ValueError("Unknown diagnostic intent")
        minutes = intent.payload.get("debug_minutes")
        if intent.target != self.preview(
            intent.actor, intent.action, intent.payload, intent.revision
        ):
            raise PermissionError(
                "Confirmed diagnostic target differs from the requested window"
            )
        if type(minutes) is not int or not 0 <= minutes <= 60:
            raise ValueError("Invalid diagnostic duration")
        before_effect()
        self._expires = self._clock() + minutes * 60 if minutes else None
        return EffectReceipt(intent.id, intent.id)


_UNIT = "uif.service"
_MANAGER = "org.freedesktop.systemd1"
_MANAGER_PATH = "/org/freedesktop/systemd1"
_DBUS = "org.freedesktop.DBus"
_DBUS_PATH = "/org/freedesktop/DBus"
_UNIT_INTERFACE = _MANAGER + ".Unit"
_JOB_PATH = re.compile(_MANAGER_PATH + r"/job/([1-9][0-9]*)")
_INVOCATION = re.compile("[0-9a-f]{32}")
_UNAVAILABLE = (
    LookupError,
    OSError,
    RuntimeError,
    ValueError,
    sqlite3.Error,
    subprocess.SubprocessError,
)
_PROPS = {
    "Id",
    "LoadState",
    "ActiveState",
    "SubState",
    "MainPID",
    "InvocationID",
    "FragmentPath",
    "NeedDaemonReload",
    "DropInPaths",
}
_BASE = ("host", "uid", "boot", "revision", "manifest", "generation", "configuration")


def _user_manager_command(binary, *args):
    # The calling user reaches only their local user bus or manager.
    return subprocess.check_output(
        [binary, "--user", *args],
        text=True,
        timeout=15,
        stderr=subprocess.DEVNULL,
        env={
            "PATH": "/usr/bin:/bin",
            "LANG": "C.UTF-8",
            "XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}",
        },
    )


def _systemctl(*args):
    return _user_manager_command("/usr/bin/systemctl", *args)


def _bus_value(signature, *args):
    raw = _user_manager_command("/usr/bin/busctl", "--json=short", "call", *args)
    value = json.loads(raw)
    if (
        value["type"] != signature
        or not isinstance(value["data"], list)
        or len(value["data"]) != 1
    ):
        raise RuntimeError("Unexpected recovery bus response")
    return value["data"][0]


def _bus_identity():
    bus = _bus_value("s", _DBUS, _DBUS_PATH, _DBUS, "GetId")
    owner = _bus_value("s", _DBUS, _DBUS_PATH, _DBUS, "GetNameOwner", "s", _MANAGER)
    if not _INVOCATION.fullmatch(bus) or not re.fullmatch(r":[0-9]+\.[0-9]+", owner):
        raise RuntimeError("Local user manager identity could not be verified")
    return bus, owner


@dataclass(frozen=True)
class StartRequest:
    bus: str
    manager: str
    unit: str
    job: str


@dataclass(frozen=True)
class RecoveryState:
    host: str
    uid: int
    boot: str
    revision: str
    manifest: str
    generation: str
    configuration: str
    sequence: int
    active: str
    substate: str
    invocation: str
    pid: int


class RecoveryHost:
    """Read the original journal and exact installed local unit without loading credentials."""

    def __init__(self, home: Path):
        self._home = home
        self.root = home / ".local/state/uif"

    def _unit(self, release, unit_digest):
        raw = _systemctl(
            "show", "--all", "--property=" + ",".join(sorted(_PROPS)), _UNIT
        )
        props = dict(line.split("=", 1) for line in raw.splitlines())
        if (
            props.keys() != _PROPS
            or len(raw.splitlines()) != len(_PROPS)
            or props["Id"] != _UNIT
            or props["LoadState"] != "loaded"
            or props["NeedDaemonReload"] != "no"
            or props["DropInPaths"]
        ):
            raise RuntimeError("Exact loaded user unit was not verified")
        installed = self._home / ".config/systemd/user" / _UNIT
        fragment = Path(props["FragmentPath"]).resolve(strict=True)
        if (
            fragment != installed.resolve(strict=True)
            or fragment not in {installed, release / _UNIT}
            or not fragment.is_file()
            or fragment.stat().st_uid != os.getuid()
            or fragment.stat().st_mode & 0o022
            or sha256(fragment.read_bytes()).hexdigest() != unit_digest
        ):
            raise RuntimeError("Loaded unit fragment differs from the verified release")
        return props

    @contextmanager
    def _db(self):
        db_path = self.root / "state.db"
        private(self.root)
        os.close(private_file(db_path, os.O_RDONLY))
        with closing(
            sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=1)
        ) as db:
            db.execute("BEGIN")
            yield db

    @contextmanager
    def original_owner_exited(self):
        private(self.root)
        fd = private_file(self.root / "owner.lock", os.O_RDONLY)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError(
                    "Original coordinator still holds its ownership lock"
                ) from None
            yield
        finally:
            os.close(fd)

    def _installation(self):
        installs = self._home / ".local/lib/uif"
        private(installs)
        release, meta = _release(installs / "current")
        if release.parent != installs:
            raise RuntimeError("Active release is outside the verified installation")
        return release, meta

    def observe(self):
        if os.getuid() == 0 or os.getuid() != os.geteuid():
            raise PermissionError(
                "Recovery requires the original nonprivileged service user"
            )
        release, meta = self._installation()
        props = self._unit(release, meta[_UNIT])
        with self._db() as db:
            (activation,) = db.execute(
                "SELECT generation,key FROM activation"
            ).fetchall()
            generation, configuration = activation
            sequence = db.execute("SELECT coalesce(max(seq),0) FROM events").fetchone()[
                0
            ]
        return RecoveryState(
            socket.gethostname(),
            os.getuid(),
            Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
            meta["commit"],
            sha256((release / "release.json").read_bytes()).hexdigest(),
            _identifier(generation),
            _identifier(configuration),
            sequence,
            props["ActiveState"],
            props["SubState"],
            props["InvocationID"],
            int(props["MainPID"]),
        )

    def exclusive(self):
        output = _systemctl(
            "list-units",
            "--no-legend",
            "--plain",
            "--state=active,activating,deactivating,reloading",
            "uif*",
            "itervox*",
        )
        return all(
            line.split()[0] == _UNIT for line in output.splitlines() if line.strip()
        )

    @staticmethod
    def _job_and_invocation(owner, unit):
        properties = _bus_value(
            "a{sv}", owner, unit, _DBUS + ".Properties", "GetAll", "s", _UNIT_INTERFACE
        )
        if (
            properties["Id"] != {"type": "s", "data": _UNIT}
            or properties["Job"]["type"] != "(uo)"
            or properties["InvocationID"]["type"] != "ay"
        ):
            raise RuntimeError("Unit job and invocation were not verified")
        job_id, job_path = properties["Job"]["data"]
        invocation = bytes(properties["InvocationID"]["data"]).hex()
        return job_id, job_path, invocation

    def start(self, before_submit):
        bus, owner = _bus_identity()
        unit = _bus_value(
            "o", owner, _MANAGER_PATH, _MANAGER + ".Manager", "GetUnit", "s", _UNIT
        )
        if unit != _MANAGER_PATH + "/unit/uif_2eservice":
            raise RuntimeError("Requested local unit could not be verified")
        job_id, _, _ = self._job_and_invocation(owner, unit)
        if job_id != 0 or _bus_identity() != (bus, owner):
            raise RuntimeError("Existing unit job or changed manager requires readback")
        before_submit()
        path = _bus_value(
            "o",
            owner,
            _MANAGER_PATH,
            _MANAGER + ".Manager",
            "StartUnit",
            "ss",
            _UNIT,
            "fail",
        )
        if not _JOB_PATH.fullmatch(path):
            raise RuntimeError("Local manager did not return the original start job")
        return StartRequest(bus, owner, unit, path)

    def invocation_for(self, request):
        if _bus_identity() != (request.bus, request.manager):
            return None
        match = _JOB_PATH.fullmatch(request.job)
        if not match:
            return None
        job_id, job_path, invocation = self._job_and_invocation(
            request.manager, request.unit
        )
        if (
            job_id == int(match[1])
            and job_path == request.job
            and _INVOCATION.fullmatch(invocation)
            and invocation.strip("0")
        ):
            return invocation
        return None

    def successor(self, predecessor, observed):
        if (
            not _same_target(predecessor, observed)
            or observed.active != "active"
            or observed.substate != "running"
            or observed.pid <= 0
            or not _INVOCATION.fullmatch(observed.invocation)
            or not observed.invocation.strip("0")
            or observed.invocation == predecessor.invocation
            or observed.sequence <= predecessor.sequence
            or not self.exclusive()
        ):
            return False
        release, meta = self._installation()
        if (
            sha256((release / "release.json").read_bytes()).hexdigest()
            != observed.manifest
        ):
            return False
        with self._db() as db:
            startup = self._latest_event(db, "startup", predecessor.sequence)
            if startup is None or not _matches_event(
                startup[1], observed, meta, "running"
            ):
                return False
            poll = self._latest_event(db, "poll", startup[0])
            if poll is None or not _matches_event(poll[1], observed, meta, "success"):
                return False
        # Reread the unit identity after the journal observation.
        props = self._unit(release, meta[_UNIT])
        return (
            props["InvocationID"] == observed.invocation
            and props["MainPID"] == str(observed.pid)
            and props["ActiveState"] == "active"
            and props["SubState"] == "running"
        )

    @staticmethod
    def _latest_event(db, stage, after):
        row = db.execute(
            """
            SELECT seq, data FROM events
            WHERE op IS NULL AND seq > ? AND json_extract(data, '$.stage') = ?
            ORDER BY seq DESC LIMIT 1
            """,
            (after, stage),
        ).fetchone()
        return (row[0], json.loads(row[1])) if row else None


def _same_target(left, right):
    return all(getattr(left, field) == getattr(right, field) for field in _BASE)


def _matches_event(event, state, source, outcome):
    return (
        event.get("pid") == state.pid
        and event.get("outcome") == outcome
        and event.get("generation") == state.generation
        and event.get("source") == source
    )


class Recovery:
    """Retain the original start receipt before attempting a single systemd start."""

    def __init__(self, host, directory: Path):
        self._host = host
        directory = private_directory(directory)
        self._path = directory / "recovery.db"
        self._lock = directory / "recovery.lock"
        os.close(private_file(self._path))
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""
                CREATE TABLE IF NOT EXISTS recovery (
                    operation TEXT PRIMARY KEY, authority TEXT NOT NULL, predecessor TEXT NOT NULL,
                    state TEXT NOT NULL, successor TEXT, request TEXT, invocation TEXT
                )
            """)
            columns = {row[1] for row in db.execute("PRAGMA table_info(recovery)")}
            if "request" not in columns:
                db.execute("ALTER TABLE recovery ADD COLUMN request TEXT")
            if "invocation" not in columns:
                db.execute("ALTER TABLE recovery ADD COLUMN invocation TEXT")

    @contextmanager
    def _db(self):
        os.close(private_file(self._path, os.O_RDWR))
        with closing(sqlite3.connect(self._path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA synchronous=FULL")
            yield db

    @contextmanager
    def _writer(self):
        fd = private_file(self._lock)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError(
                    "An original recovery is still being processed"
                ) from None
            yield
        finally:
            os.close(fd)

    def _match_predecessor(self, predecessor):
        observed = self._host.observe()
        if (
            observed != predecessor
            or observed.active not in {"inactive", "failed"}
            or observed.pid != 0
            or not self._host.exclusive()
        ):
            raise RuntimeError(
                "Recovery proof does not match the stopped original coordinator"
            )

    def _prepare(self, operation, authority, predecessor):
        encoded = _encoded(asdict(predecessor))
        with self._host.original_owner_exited():
            self._match_predecessor(predecessor)
            with self._db() as db:
                row = db.execute(
                    "SELECT * FROM recovery WHERE operation=?", (operation,)
                ).fetchone()
                other = db.execute(
                    "SELECT 1 FROM recovery WHERE operation<>? AND state IN ('prepared','submitted') LIMIT 1",
                    (operation,),
                ).fetchone()
                if other or (
                    row is not None
                    and (
                        row["state"] not in {"prepared", "known-unsent"}
                        or row["authority"] != authority
                        or row["predecessor"] != encoded
                    )
                ):
                    raise RuntimeError(
                        "Retained recovery receipt requires original readback"
                    )
                if row is None:
                    db.execute(
                        """INSERT INTO recovery(operation,authority,predecessor,state)
                           VALUES(?,?,?,'prepared')""",
                        (operation, authority, encoded),
                    )
                else:
                    db.execute(
                        "UPDATE recovery SET state='prepared' WHERE operation=?",
                        (operation,),
                    )

    def recover(self, operation, authority, predecessor):
        operation, authority = _identifier(operation), _identifier(authority)
        with self._writer():
            self._prepare(operation, authority, predecessor)
            submitted = False

            def before_submit():
                nonlocal submitted
                if submitted:
                    raise RuntimeError(
                        "Original recovery request has already crossed its boundary"
                    )
                # The successor takes this same owner lock itself after submission.
                with self._host.original_owner_exited():
                    self._match_predecessor(predecessor)
                    with self._db() as db:
                        db.execute(
                            "UPDATE recovery SET state='submitted' WHERE operation=? AND state='prepared'",
                            (operation,),
                        )
                    submitted = True

            try:
                request = self._host.start(before_submit)
                if not isinstance(request, StartRequest) or not submitted:
                    raise RuntimeError("Original recovery request was not retained")
            except _UNAVAILABLE:
                if submitted:
                    return {"operation": operation, "state": "uncertain"}
                with self._db() as db:
                    db.execute(
                        "UPDATE recovery SET state='known-unsent' WHERE operation=? AND state='prepared'",
                        (operation,),
                    )
                return {"operation": operation, "state": "known-unsent"}
            with self._db() as db:
                db.execute(
                    "UPDATE recovery SET request=? WHERE operation=? AND state='submitted'",
                    (_encoded(asdict(request)), operation),
                )
            return {"operation": operation, "state": "submitted"}

    def reconcile(self, operation):
        operation = _identifier(operation)
        with self._writer():
            with self._db() as db:
                row = db.execute(
                    "SELECT * FROM recovery WHERE operation=?", (operation,)
                ).fetchone()
            if row is None:
                raise LookupError("Original recovery operation not found")
            if row["state"] == "verified":
                return {
                    "operation": operation,
                    "state": "verified",
                    "successor": json.loads(row["successor"]),
                }
            if row["state"] in {"prepared", "known-unsent"}:
                # Submission is durably marked before dispatch under this writer lock.
                if row["state"] == "prepared":
                    with self._db() as db:
                        db.execute(
                            "UPDATE recovery SET state='known-unsent' WHERE operation=? AND state='prepared'",
                            (operation,),
                        )
                return {"operation": operation, "state": "known-unsent"}
            return self._check_submitted(row)

    def _check_submitted(self, row):
        operation = row["operation"]
        uncertain = {"operation": operation, "state": "uncertain"}
        if row["state"] != "submitted" or not row["request"]:
            return uncertain
        predecessor = RecoveryState(**json.loads(row["predecessor"]))
        invocation = row["invocation"]
        try:
            if invocation is None:
                request = StartRequest(**json.loads(row["request"]))
                invocation = self._host.invocation_for(request)
                if (
                    not invocation
                    or invocation == predecessor.invocation
                    or not _INVOCATION.fullmatch(invocation)
                    or not invocation.strip("0")
                ):
                    return uncertain
                with self._db() as db:
                    db.execute(
                        "UPDATE recovery SET invocation=? WHERE operation=?",
                        (invocation, operation),
                    )
            observed = self._host.observe()
            if observed.invocation != invocation or not self._host.successor(
                predecessor, observed
            ):
                return uncertain
        except _UNAVAILABLE:
            return uncertain
        successor = asdict(observed)
        with self._db() as db:
            db.execute(
                "UPDATE recovery SET state='verified', successor=? WHERE operation=? AND state='submitted'",
                (_encoded(successor), operation),
            )
        return {"operation": operation, "state": "verified", "successor": successor}


def _proof(path):
    fd = private_file(path, os.O_RDONLY)
    with os.fdopen(fd, "rb") as source:
        raw = source.read(8193)
    if len(raw) > 8192:
        raise ValueError("Recovery proof exceeds the size bound")
    proof = json.loads(raw)
    if set(proof) != {"operation", "authority", "predecessor"}:
        raise ValueError("Recovery proof has unexpected fields")
    return proof["operation"], proof["authority"], RecoveryState(**proof["predecessor"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("status")
    activate = commands.add_parser("recover")
    activate.add_argument("--proof", type=Path, required=True)
    activate.add_argument("--apply", action="store_true", required=True)
    readback = commands.add_parser("reconcile")
    readback.add_argument("operation")
    args = parser.parse_args()
    try:
        host = RecoveryHost(Path.home())
        if args.action == "status":
            result = asdict(host.observe())
        else:
            if os.getuid() == 0 or os.getuid() != os.geteuid():
                raise PermissionError(
                    "Recovery requires the original nonprivileged service user"
                )
            private(host.root)
            recovery = Recovery(host, host.root / "operations" / "recovery")
            if args.action == "reconcile":
                result = recovery.reconcile(args.operation)
            else:
                operation, authority, predecessor = _proof(args.proof)
                result = recovery.recover(operation, authority, predecessor)
                if result["state"] == "submitted":
                    deadline = monotonic() + 60
                    while monotonic() < deadline:
                        result = recovery.reconcile(operation)
                        if result["state"] == "verified":
                            break
                        sleep(1)
        print(json.dumps(result))
        return 2 if result.get("state") in {"uncertain", "known-unsent"} else 0
    except (
        OSError,
        ValueError,
        RuntimeError,
        LookupError,
        TypeError,
        sqlite3.Error,
        subprocess.SubprocessError,
    ) as exc:
        print(json.dumps({"state": "unverified", "error": type(exc).__name__}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
