"""Read a completed Native stop for the bootstrap-projects inactive fallback.

This is an observation adapter.  It neither stops nor starts a unit, and it
does not read project inventory.  The caller receives the same small receipt
shape consumed by ``read_foo_bootstrap_projects`` only after independently
checking the protected operation, exact stop originals, current manager/cgroup
state, and persistent exclusion.
"""
from dataclasses import asdict
from pathlib import Path
import os
import re
from hashlib import sha256

from uif.effect_authority import pinned_sha
from uif.handoff_store import decode, digest, require, wire
from uif.stokowski_cloudflare.native_composition import _handoff_directory, _retained_handoff_bytes
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_foo_held_cutover import HeldOverlayIntent
from uif.stokowski_foo_isolation_issuer import validate_isolation_entry
from uif.stokowski_foo_isolation_stop_owner import (
    NativeUnitState, _group, _manager_policy, _read_native_unit, _safe_policy,
)
from uif.stokowski_foo_writer_barrier import WriterBarrier


def _path(value):
    require(type(value) is str, "foo_bootstrap_stopped_path")
    path = Path(value)
    require(path.is_absolute() and path != Path("/") and ".." not in path.parts
            and str(path) == value, "foo_bootstrap_stopped_path")
    return path


def _read(fd, name):
    raw = _retained_handoff_bytes(fd, name, 8192)
    row = decode(raw, limit=8192)
    require(type(row) is dict and raw == wire(row), "foo_bootstrap_stopped_original")
    return row


def _profile(path, pin, intent, manifest, barrier):
    row = protected_record(path)
    require(type(row) is dict and digest(row) == pinned_sha(pin) and set(row) == {
        "schema", "role", "installation_sha256", "operation_sha256", "intent_sha256",
        "original_sha256", "manifest_sha256", "writer_barrier_sha256", "native_unit",
        "control_group", "projects", "directions"}
        and row["schema"] == "uif.foo-isolation-native-stop/1" and row["role"] == "native"
        and row["installation_sha256"] == intent.installation_sha256
        and row["operation_sha256"] == intent.operation_sha256
        and row["intent_sha256"] == digest(asdict(intent)) and row["manifest_sha256"] == manifest
        and row["writer_barrier_sha256"] == barrier.pin
        and type(row["native_unit"]) is str and row["native_unit"].endswith(".service")
        and type(row["directions"]) is dict and set(row["directions"]) in ({"forward"}, {"forward", "rollback"}),
        "foo_bootstrap_stopped_enrollment")
    pinned_sha(row["original_sha256"])
    _group(row["control_group"])
    for direction, selected in row["directions"].items():
        require(selected == ({"invocation": intent.predecessor_invocation} if direction == "forward"
                             else {"invocation_source": "forward-start-original"}),
                "foo_bootstrap_stopped_enrollment")
    return row


def bind_read_stop_receipt(*, intent, manifest_sha256, operation_directory, enrollment_path,
                           enrollment_sha256, barrier, verify_persistent_exclusion,
                           read_manager=_read_native_unit):
    """Return ``read_stop_receipt()`` for an intentionally inactive Native.

    The protected stop enrollment determines the unit and cgroup.  If a
    rollback entry exists, it is the only current stopped generation.  The
    earlier forward stop is historical and cannot stand in for it.
    """
    require(type(intent) is HeldOverlayIntent and isinstance(operation_directory, Path)
            and operation_directory.is_absolute() and operation_directory != Path("/")
            and '..' not in operation_directory.parts
            and sha256(operation_directory.name.encode()).hexdigest() == intent.operation_sha256
            and type(barrier) is WriterBarrier and callable(verify_persistent_exclusion)
            and callable(read_manager), "foo_bootstrap_stopped_binding")
    manifest = pinned_sha(manifest_sha256)
    operation_directory = Path(operation_directory)
    require(barrier.installation_sha256 == intent.installation_sha256
            and barrier.operation_sha256 == intent.operation_sha256,
            "foo_bootstrap_stopped_binding")
    profile = _profile(enrollment_path, enrollment_sha256, intent, manifest, barrier)
    identity = operation_directory.lstat()

    def original():
        current = operation_directory.lstat()
        require((current.st_dev, current.st_ino, current.st_uid, current.st_mode)
                == (identity.st_dev, identity.st_ino, identity.st_uid, identity.st_mode),
                "foo_bootstrap_stopped_operation")
        row = protected_record(operation_directory / "intent.json")
        require(type(row) is dict and digest(row) == profile["original_sha256"]
                and row.get("operation") == operation_directory.name and row.get("manifest") == manifest
                and row.get("held_intent_sha256") == digest(asdict(intent))
                and row.get("writer_barrier_sha256") == barrier.pin,
                "foo_bootstrap_stopped_intent")
        return row

    def direction(fd):
        # A rollback hold supersedes the historical forward stop.  Refuse an
        # ambiguous incomplete rollback rather than describing the old stop.
        try:
            _read(fd, "held-rollback.json")
        except FileNotFoundError:
            return "forward", "apply"
        return "rollback", "rollback"

    def forward_invocation(fd, original_row):
        switch = _read(fd, "held-switch-forward.json")
        started = _read(fd, "native-started-forward.json")
        require(type(switch) is dict and switch.get("schema") == "uif.foo-isolation-switch/1"
                and switch.get("direction") == "forward"
                and switch.get("operation_sha256") == intent.operation_sha256
                and switch.get("original_sha256") == digest(original_row)
                and switch.get("intent_sha256") == digest(asdict(intent))
                and switch.get("manifest_sha256") == manifest,
                "foo_bootstrap_stopped_forward")
        receipt = started.get("receipt") if type(started) is dict else None
        require(started.get("schema") == "uif.foo-isolation-native-started/1"
                and started.get("action_sha256") is not None and type(receipt) is dict
                and receipt.get("operation_sha256") == intent.operation_sha256
                and receipt.get("direction") == "forward"
                and receipt.get("entry_sha256") == digest(switch)
                and type(receipt.get("invocation")) is str
                and re.fullmatch(r"[0-9a-f]{32}", receipt["invocation"]),
                "foo_bootstrap_stopped_forward")
        return receipt["invocation"]

    def read():
        require(_profile(enrollment_path, enrollment_sha256, intent, manifest, barrier) == profile,
                "foo_bootstrap_stopped_enrollment")
        prior = original()
        with _handoff_directory(operation_directory) as fd:
            selected, phase = direction(fd)
            entry = _read(fd, "held-" + phase + ".json")
            validate_isolation_entry(entry, intent=intent, manifest=manifest, original=prior,
                                     barrier=barrier, phase=phase)
            entry_pin = digest(entry)
            invocation = intent.predecessor_invocation if selected == "forward" else forward_invocation(fd, prior)
            require(entry.get("predecessor_invocation") == invocation, "foo_bootstrap_stopped_invocation")
            action = _read(fd, "native-stop-" + selected + ".json")
            manager = action.get("manager") if type(action) is dict else None
            require(type(manager) is dict and set(manager) == {"policy", "main_pid", "processes"}
                    and type(manager["main_pid"]) is int and manager["main_pid"] > 0
                    and type(manager["processes"]) is list and manager["processes"]
                    and all(type(pid) is int and pid > 0 for pid in manager["processes"])
                    and manager["processes"] == sorted(set(manager["processes"]))
                    and manager["main_pid"] in manager["processes"],
                    "foo_bootstrap_stopped_action")
            _safe_policy(manager["policy"])
            require(manager["policy"]["kill_mode"] != "mixed"
                    or manager["processes"] == [manager["main_pid"]],
                    "foo_bootstrap_stopped_action")
            expected_action = dict(schema="uif.foo-isolation-native-stop-action/2",
                operation_sha256=intent.operation_sha256, direction=selected, entry_sha256=entry_pin,
                invocation=invocation, enrollment_sha256=pinned_sha(enrollment_sha256),
                unit=profile["native_unit"], control_group=profile["control_group"], manager=manager)
            require(action == expected_action, "foo_bootstrap_stopped_action")
            receipt = dict(operation_sha256=intent.operation_sha256, direction=selected,
                entry_sha256=entry_pin, stopped=True, custody_sha256=intent.custody_sha256,
                predecessor_invocation=invocation)
            terminal = _read(fd, "native-stopped-" + selected + ".json")
            require(terminal == dict(schema="uif.foo-isolation-native-stopped/1",
                                     action_sha256=digest(action), receipt=receipt),
                    "foo_bootstrap_stopped_terminal")
        state = read_manager(profile["native_unit"], profile["control_group"])
        require(type(state) is NativeUnitState and state.unit == profile["native_unit"]
                and state.invocation in ("", invocation) and state.active_state == "inactive"
                and state.sub_state == "dead" and state.main_pid == state.control_pid == 0
                and not state.processes and state.control_group in ("", profile["control_group"])
                and state.job in ("", "0") and _manager_policy(state) == manager["policy"],
                "foo_bootstrap_stopped_manager")
        require(barrier.sealed(intent, manifest) and not barrier.successor_entered()
                and verify_persistent_exclusion(intent, manifest, entry_pin) is True
                and original() == prior
                and _profile(enrollment_path, enrollment_sha256, intent, manifest, barrier) == profile
                and read_manager(profile["native_unit"], profile["control_group"]) == state,
                "foo_bootstrap_stopped_changed")
        return receipt

    return read
