"""Concrete protected data, checkpoint and live readback for the Foo owner."""
import os
from pathlib import Path, PurePosixPath
import re
from tempfile import mkdtemp, mkstemp
import shutil
from time import monotonic, sleep
import sqlite3
import stat
import subprocess
import urllib.request

if __package__:
    from . import guarded_service_upgrade as guard
    from . import stage_commissioned_normal_runtime as staging
    from .install_guarded_idle_bootstrap import _publish_once, _rename_noreplace, _sync_parent
    from .plan_retained_unit_configuration import NORMAL, FINAL, plan_unit_configuration, plan_retained_rollback_configuration
    from .verify_retained_cutover_checkpoint import retained_rows
    from .retarget_retained_authority import validate_runtime_authority
    from .verify_retained_workflow import validate_staged_workflow
else:
    import guarded_service_upgrade as guard
    import stage_commissioned_normal_runtime as staging
    from install_guarded_idle_bootstrap import _publish_once, _rename_noreplace, _sync_parent
    from plan_retained_unit_configuration import NORMAL, FINAL, plan_unit_configuration, plan_retained_rollback_configuration
    from verify_retained_cutover_checkpoint import retained_rows
    from retarget_retained_authority import validate_runtime_authority
    from verify_retained_workflow import validate_staged_workflow


ROOT = Path("/var/lib/uif-stokowski/idle-upgrade/retained-cutovers-v1")
WORKSPACES = Path("/var/lib/uif-stokowski/native-core-workspaces/uif")
GUARD_DATABASE = "file:/var/lib/uif-stokowski/runtime/pool/state.sqlite?mode=ro"
SELECTOR = Path("/var/lib/uif-stokowski/commissioned-normal/selection.json")
NATIVE = Path("/run/uif-1348-7cf1f8ae/native")
DASHBOARD = "http://127.0.0.1:4213/api/v1/state"
CONTROL_ROOT = Path("/var/lib/uif-stokowski/ordinary-uif1348/control")
CONTROL_SECRET = Path("/var/lib/uif-stokowski/idle-upgrade/commissioned-control-v1/authority-access.json")
SHA = re.compile(r"[0-9a-f]{64}")
SCHEMA = "uif.foo-retained-owner-packet/1"
FILES = {"selection.json", "checkpoint.zip", "startup.json", "rollback-preimage.json",
         "runtime.tar", "forward.conf", "rollback.conf", "rollback-launch.py",
         "probe-request.json", "probe.py", "prior-selector.json", "target-selector.json", "prior-normal.conf"}
LEAF = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9.-]{1,85}")


def _read(p, maximum, pin):
    with guard.protected_open(p, maximum) as f:
        raw = f.read(maximum + 1)
    guard.require(len(raw) <= maximum and guard.digest(raw) == pin, "protected retained member differs")
    return raw


def _record(raw):
    # guard.record's per-schema callers validate exact key sets. Reject
    # duplicate or noncanonical fields before using any packet locator.
    import json
    value = json.loads(raw)
    guard.require(type(value) is dict and guard.encode(value) == raw, "noncanonical retained owner record")
    return value


class ProtectedRetainedInputs:
    def __init__(self, *, root, packet, packet_sha256, selection_sha256):
        guard.require(type(packet) is bytes and guard.hash_pin(packet_sha256)
                      and guard.digest(packet) == packet_sha256 and guard.hash_pin(selection_sha256)
                      and root == ROOT / selection_sha256, "independent retained owner pin differs")
        self.root, self.operation = root, selection_sha256
        self.pins = p = _record(packet)
        guard.require(set(p) == {"schema", "files", "stage", "rollback_stage", "existing_argv",
                                  "candidate_argv", "rollback_argv", "retained_startup_sha256",
                                  "guard_release_sha256", "native_role_sha256", "activation"}
                      and p["schema"] == SCHEMA and isinstance(p["files"], dict)
                      and set(p["files"]) in (FILES | {"control-activate.py", "control-observe.py"},
                          FILES | {"prior-final.conf", "control-activate.py", "control-observe.py"})
                      and all(guard.hash_pin(v) for v in p["files"].values())
                      and p["files"]["selection.json"] == selection_sha256
                      and all(guard.hash_pin(p[k]) for k in ("retained_startup_sha256",
                                                           "guard_release_sha256", "native_role_sha256"))
                      and isinstance(p["rollback_stage"], str) and LEAF.fullmatch(p["rollback_stage"])
                      and p["rollback_stage"].startswith("uif1313-normal-"),
                      "retained owner packet shape differs")
        self.approval = staging.NormalRuntimeStageApproval(**p["stage"])
        self.stage = guard.STAGES / self.approval.stage_leaf
        self.rollback_stage = guard.STAGES / p["rollback_stage"]
        a = p["activation"]
        guard.require(type(a) is dict and set(a) == {"config_sha256", "manifest_sha256", "unit", "observe_unit"}
                      and all(guard.hash_pin(a[k]) for k in ("config_sha256", "manifest_sha256"))
                      and a["unit"] == "uif1359-retained-control-" + selection_sha256[:16] + ".service"
                      and a["observe_unit"] == "uif1359-retained-observe-" + selection_sha256[:16] + ".service",
                      "retained activation owner package differs")
        guard.require(LEAF.fullmatch(self.approval.stage_leaf)
                      and self.approval.stage_leaf.startswith("uif1313-normal-")
                      and self.stage != self.rollback_stage
                      and self.approval.operation_id == self.operation
                      and self.approval.archive_sha256 == p["files"]["runtime.tar"],
                      "retained owner stage scope differs")

    def file(self, name, limit=guard.MAX_RECORD):
        guard.require(name in self.pins["files"], "no such retained owner operand")
        return _read(self.root / name, limit, self.pins["files"][name])

    def verify_independent_selection(self, selection, pin):
        return pin == self.operation and selection == self.file("selection.json")

    def read_intent(self, original):
        guard.require(original == self.operation, "retained intent scope differs")
        path = self.root / "intent.json"
        try:
            return _record(guard.read_record(self.root, path.name))
        except FileNotFoundError:
            return None

    def create_intent_once(self, original, intent):
        guard.require(original == self.operation and self.read_intent(original) is None,
                      "retained intent already exists")
        path = self.root / "intent.json"
        raw = guard.encode(intent)
        _publish_once(path, 0o400, lambda stream: stream.write(raw))
        _sync_parent(path)
        guard.require(self.read_intent(original) == intent, "retained intent readback differs")

    def record_terminal_once(self, original, disposition):
        guard.require(original == self.operation and self.read_intent(original) is not None
                      and disposition in ("installed_paused", "rolled_back", "incumbent_preserved",
                                         "local_parked_control_retained"), "retained terminal scope differs")
        path = self.root / "terminal.json"
        raw = guard.encode({"schema": "uif.foo-retained-cutover-terminal/1",
                            "selection_sha256": original, "disposition": disposition})
        _publish_once(path, 0o400, lambda stream: stream.write(raw))
        _sync_parent(path)
        guard.require(guard.read_record(self.root, path.name) == raw, "retained terminal readback differs")

    def terminal(self):
        try:
            return _record(guard.read_record(self.root, "terminal.json"))
        except FileNotFoundError:
            return None

    def phase_record(self, phase):
        guard.require(phase in ("candidate-start", "rollback-start", "rollback-resume"),
                      "unknown retained phase")
        try:
            raw = guard.read_record(self.root, phase + ".json")
            receipt = _record(raw)
        except FileNotFoundError:
            return None
        guard.require(set(receipt) == {"selection_sha256", "phase", "witness"}
                      and receipt["selection_sha256"] == self.operation and receipt["phase"] == phase
                      and (phase == "candidate-start" and receipt["witness"] is None
                           or phase != "candidate-start" and type(receipt["witness"]) is dict),
                      "retained phase differs")
        return receipt

    def phase(self, phase):
        return self.phase_record(phase) is not None

    def record_phase_once(self, phase, *, witness=None):
        guard.require(not self.phase(phase), "retained phase already requested")
        path = self.root / (phase + ".json")
        raw = guard.encode({"selection_sha256": self.operation, "phase": phase, "witness": witness})
        _publish_once(path, 0o400, lambda stream: stream.write(raw))
        _sync_parent(path)
        guard.require(self.phase_record(phase) == _record(raw), "retained phase readback differs")

    def read_checkpoint(self, pin):
        guard.require(pin == self.pins["files"]["checkpoint.zip"], "retained checkpoint pin differs")
        return self.file("checkpoint.zip", 8 << 20)

    def read_held_original(self, leaf):
        path = PurePosixPath(leaf)
        guard.require(str(path) == leaf and not path.is_absolute() and
                      all(x not in ("..", ".") for x in path.parts), "invalid retained original leaf")
        p = WORKSPACES / path
        guard.require(p.resolve(strict=True) == p, "retained original path is not literal")
        fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as f:
            s = os.fstat(f.fileno())
            guard.require(stat.S_ISREG(s.st_mode) and s.st_uid in (0, 1000)
                          and 0 < s.st_size <= 1 << 20, "retained original custody differs")
            data = f.read((1 << 20) + 1)
        guard.require(len(data) == s.st_size, "retained original changed")
        return data

    def read_independent_guard_pool(self):
        db = sqlite3.connect(GUARD_DATABASE, uri=True, timeout=2)
        try:
            count, = db.execute("select count(*) from leases where status not in ('failed','finished')").fetchone()
        finally:
            db.close()
        # This installed Guard store has only leases/events; anything
        # nonterminal counts as occupied, not as an empty queue.
        return {"occupied": count, "queued": 0}

    def read_scheduler(self):
        with urllib.request.urlopen(DASHBOARD, timeout=4) as reply:
            guard.require(reply.geturl() == DASHBOARD, "scheduler redirected")
            raw = reply.read(4 << 20)
        import json
        return json.loads(raw)

    def _startup(self, chosen):
        raw = self.file("startup.json")
        startup = _record(raw)
        guard.require(guard.digest(raw) == chosen["startup_sha256"]
                      and startup["checkpoint_sha256"] == chosen["checkpoint_sha256"],
                      "retained startup projection differs")
        return startup

    def _paused_state(self, snapshot, wanted, *, allow_cold=False):
        projects = {p["name"] for p in snapshot["pool"]["projects"]}
        guard.require(projects <= set(wanted["paused_projects"])
                      and snapshot["pool"]["global_running"] == 0 and snapshot["counts"]["queued"] == 0,
                      "unexpected dormant scheduler scope or activity")
        # HTTP and socket nodes can both exist before the Native owner has
        # registered. Only this explicitly empty, zero-occupancy state is a
        # startup observation; an incompatible hold is never retried as cold.
        if allow_cold and not snapshot["retrying"] and not snapshot["running"]:
            return False
        rows = retained_rows(snapshot)
        guard.require(rows["retrying"] == sorted(wanted["retrying"], key=lambda row: row["issue_identifier"])
                      and projects == set(wanted["paused_projects"]),
                      "paused retry or project readback differs")
        return True

    def verify_paused_scheduler(self, chosen):
        return self._paused_state(self.read_scheduler(), self._startup(chosen))

    def stage_selected_inputs(self):
        """Create exact unselected stages through the normal owner and lock."""
        selected = _record(self.file("selection.json"))
        guard.require(selected["schema"] == "uif.retained-cutover-selection/4"
                      and selected["runtime_sha256"] == self.approval.archive_sha256
                      and selected["rollback_launcher_sha256"] == self.pins["files"]["rollback-launch.py"],
                      "retained package not selected for staging")
        archive = self.file("runtime.tar", staging.MAX_ARCHIVE)
        members = staging._members(archive, self.approval)
        runtime_authority = members["selector-v1/remote-authority.json"][0]
        selector = _record(self.file("target-selector.json"))
        validate_runtime_authority(runtime_authority, self.approval.stage_leaf)
        guard.require(guard.digest(runtime_authority) == selector["authority_config_sha256"],
                      "candidate authority selector pin differs")
        staging.stage_normal_runtime(self.approval, archive)
        validate_staged_workflow(self.stage)
        expected = {"launch.py": (self.file("rollback-launch.py"), 0o444),
                    "native-read-probe.py": (self.file("probe.py", 512_000), 0o444),
                    "control-activate.py": (self.file("control-activate.py"), 0o444),
                    "control-observe.py": (self.file("control-observe.py"), 0o444)}
        with guard.selector_lock(shared=False):
            if self.rollback_stage.exists() or self.rollback_stage.is_symlink():
                staging._verify_directory(self.rollback_stage, expected)
                return
            guard.protected_parents(self.rollback_stage)
            temporary = Path(mkdtemp(prefix=".retained-rollback-", dir=self.rollback_stage.parent))
            try:
                for name, (raw, mode) in expected.items():
                    _publish_once(temporary / name, mode, lambda f, raw=raw: f.write(raw))
                temporary.chmod(0o755)
                staging._verify_directory(temporary, expected)
                _sync_parent(temporary / "contents")
                _rename_noreplace(temporary, self.rollback_stage)
                _sync_parent(self.rollback_stage)
            finally:
                if temporary.exists():
                    shutil.rmtree(temporary)
            staging._verify_directory(self.rollback_stage, expected)

    def verify_commissioned_selector(self, *, rollback):
        name = "prior-selector.json" if rollback else "target-selector.json"
        _read(SELECTOR, guard.MAX_RECORD, self.pins["files"][name])

    def select_commissioned_selector(self, *, rollback):
        old_name, new_name = ("target-selector.json", "prior-selector.json") if rollback else (
            "prior-selector.json", "target-selector.json")
        old, new = self.file(old_name), self.file(new_name)
        if rollback and guard.bytes_pin(SELECTOR) == guard.digest(new):
            return
        _read(SELECTOR, guard.MAX_RECORD, guard.digest(old))
        fd, temporary = mkstemp(prefix=".retained-selector-", dir=SELECTOR.parent)
        try:
            with os.fdopen(fd, "wb") as stream:
                os.fchmod(stream.fileno(), 0o444)
                stream.write(new)
                stream.flush()
                os.fsync(stream.fileno())
            _read(SELECTOR, guard.MAX_RECORD, guard.digest(old))
            os.replace(temporary, SELECTOR)
            _sync_parent(SELECTOR)
            _read(SELECTOR, guard.MAX_RECORD, guard.digest(new))
        finally:
            Path(temporary).unlink(missing_ok=True)

    def wait_for_application(self, still_selected, chosen, *, require_listeners):
        """Bounded readiness for this transaction, never replay a manager effect."""
        wanted = self._startup(chosen)
        deadline = monotonic() + 30
        while monotonic() < deadline:
            guard.require(still_selected(), "manager changed while application was starting")
            try:
                observed = self.read_scheduler()
            except OSError:
                pass
            else:
                if self._paused_state(observed, wanted, allow_cold=True) and (
                        not require_listeners or all((NATIVE / name).is_socket() for name in (
                            "guard-source.sock", "review-pool.sock"))):
                    return
            sleep(0.25)
        raise ValueError("retained application readiness deadline")

    def verify_release_closure(self, chosen, live_unit_inputs, *, recovering=False):
        p, pin = self.pins, self.pins["files"]
        guard.require(all(chosen[k] == pin[n] for k, n in (
            ("checkpoint_sha256", "checkpoint.zip"), ("runtime_sha256", "runtime.tar"),
            ("startup_sha256", "startup.json"), ("rollback_sha256", "rollback-preimage.json"),
            ("prior_selector_sha256", "prior-selector.json"), ("target_selector_sha256", "target-selector.json"),
            ("rollback_launcher_sha256", "rollback-launch.py"), ("native_read_request_sha256", "probe-request.json"))),
            "retained release closure input pin differs")
        baseline = guard.record(self.file("rollback-preimage.json"),
                                ("authorizes_apply", "checkpoint_sha256", "incumbent",
                                 "kind", "launcher_sha256", "unit_inputs"))
        old_leaf = baseline["unit_inputs"][NORMAL]
        original = self.file("prior-normal.conf")
        guard.require(guard.digest(original) == old_leaf["sha256"], "sealed normal drop-in differs")
        old_final = baseline["unit_inputs"].get(FINAL)
        guard.require((old_final is not None) == ("prior-final.conf" in pin),
                      "retained predecessor override custody differs")
        if old_final is not None:
            final_raw = self.file("prior-final.conf")
            guard.require(guard.digest(final_raw) == old_final["sha256"], "retained override preimage differs")
        if recovering:
            live_unit_inputs = dict(live_unit_inputs)
            live_unit_inputs.pop(FINAL, None)
            if old_final is not None:
                live_unit_inputs[FINAL] = (old_final["mode"], final_raw)
            live_unit_inputs[NORMAL] = (old_leaf["mode"], original)
        projection = {name: {"mode": mode, "sha256": guard.digest(raw)}
                      for name, (mode, raw) in live_unit_inputs.items()}
        guard.require(projection == baseline["unit_inputs"], "sealed incumbent config differs")
        observed_selection = guard.bytes_pin(SELECTOR)
        guard.require(observed_selection == pin["prior-selector.json"] or
                      recovering and observed_selection == pin["target-selector.json"],
                      "foreign commissioned selector; do not overwrite")
        target_selector = _record(self.file("target-selector.json"))
        guard.require(target_selector["stage"] == str(self.stage)
                      and target_selector["release_sha256"] == self.approval.members_sha256
                      and target_selector["launcher_sha256"] == chosen["launcher_sha256"],
                      "retained commissioned selector differs from runtime")
        archive = self.file("runtime.tar", staging.MAX_ARCHIVE)
        members = staging._members(archive, self.approval)
        runtime_authority = members["selector-v1/remote-authority.json"][0]
        validate_runtime_authority(runtime_authority, self.approval.stage_leaf)
        guard.require(guard.digest(runtime_authority) == target_selector["authority_config_sha256"]
                      and guard.digest(members["launch.py"][0]) == chosen["launcher_sha256"]
                      and members["retained-startup.json"][0] == self.file("startup.json"),
                      "effective Native runtime launch inputs differ")
        receipt = guard.encode({"schema": "uif.foo-normal-runtime-staged/1", **vars(self.approval)})
        staging._verify_directory(self.stage, {**members, staging.RECEIPT: (receipt, 0o400)})
        validate_staged_workflow(self.stage)
        rollback_script = self.file("rollback-launch.py")
        probe = self.file("probe.py", 512_000)
        staging._verify_directory(self.rollback_stage, {
            "launch.py": (rollback_script, 0o444), "native-read-probe.py": (probe, 0o444),
            "control-activate.py": (self.file("control-activate.py"), 0o444),
                    "control-observe.py": (self.file("control-observe.py"), 0o444)})
        forward = plan_unit_configuration(live_unit_inputs, approved_dropin=self.file("forward.conf"),
                                          stage=str(self.stage),
                                          owned_final_sha256=old_final["sha256"] if old_final else None)
        old, new, rollback = (tuple(p[k]) for k in ("existing_argv", "candidate_argv", "rollback_argv"))
        guard.require(len(old) >= 5 and new == (str(self.stage / "venv/bin/python3.12"), "-I", "-S", "-B",
                                                str(self.stage / "launch.py"))
                      and rollback == (*old[:4], str(self.rollback_stage / "launch.py"), *old[5:]),
                      "retained owner fixed command differs")
        reverse = plan_retained_rollback_configuration(live_unit_inputs, approved_dropin=self.file("rollback.conf"),
                                                       argv=rollback,
                                                       owned_final_sha256=old_final["sha256"] if old_final else None)
        return forward, reverse, old, new, rollback

    def verify_control_mount(self, chosen):
        activation = self.pins["activation"]
        _read(Path("/etc/uif/ordinary-uif1348/control.json"), guard.MAX_RECORD, activation["config_sha256"])
        _read(Path("/etc/uif/ordinary-uif1348/control-role.json"), guard.MAX_RECORD, activation["manifest_sha256"])
        _read(self.rollback_stage / "control-activate.py", guard.MAX_RECORD,
              self.pins["files"]["control-activate.py"])
        _read(self.rollback_stage / "control-observe.py", guard.MAX_RECORD,
              self.pins["files"]["control-observe.py"])
        guard.protected_parents(CONTROL_SECRET)
        info = CONTROL_SECRET.lstat()
        guard.require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_nlink == 1
                      and not info.st_mode & 0o022, "enrolled Control credential custody differs")
        guard.protected_parents(CONTROL_ROOT)
        handle = os.open(CONTROL_ROOT, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            parent = os.fstat(handle)
            guard.require((parent.st_uid, parent.st_gid, stat.S_IMODE(parent.st_mode)) == (983, 975, 0o700),
                          "enrolled Control parent directory differs")
            leaf = "retained-" + self.operation
            try:
                os.mkdir(leaf, mode=0o700, dir_fd=handle)
            except FileExistsError:
                pass
            else:
                os.chown(leaf, 983, 975, dir_fd=handle, follow_symlinks=False)
                os.fsync(handle)
            metadata = os.stat(leaf, dir_fd=handle, follow_symlinks=False)
            guard.require(stat.S_ISDIR(metadata.st_mode) and metadata.st_uid == 983
                          and metadata.st_gid == 975 and stat.S_IMODE(metadata.st_mode) == 0o700,
                          "Control activation original custody differs")
        finally:
            os.close(handle)

    def activate_selected(self, original, stopped, chosen):
        guard.require(original == self.operation and self.read_intent(original) is not None
                      and (stopped["MainPID"], stopped["ControlPID"], stopped["Job"]) == (0, 0, [0, "/"]),
                      "retained Control handoff requires verified stopped manager")
        guard.require(self.verify_independent_selection(self.file("selection.json"), original),
                      "selected original lost protected authority")
        self.verify_commissioned_selector(rollback=False)
        staging_receipt = guard.bytes_pin(self.stage / staging.RECEIPT)
        target = _record(self.file("target-selector.json"))
        record = guard.encode({"schema": "uif.foo-retained-disk-selection/1", "operation_id": original,
                   "selection_sha256": original, "effective_configuration_sha256":
                   chosen["target_configuration_sha256"], "commissioned_selector_sha256":
                   chosen["target_selector_sha256"]})
        disk = self.root / "selected-disk.json"
        _publish_once(disk, 0o400, lambda f: f.write(record)); _sync_parent(disk)
        guard.require(_read(disk, guard.MAX_RECORD, guard.digest(record)) == record,
                      "retained disk selection receipt differs")
        manager_status = "effective_normal_stopped_same_original_observation"
        evidence = guard.encode({
            "installation": {"status": "normal_pair_committed_on_disk", "operation_id": original,
                "release_sha256": target["release_sha256"], "staging_receipt_sha256": staging_receipt,
                "selection_receipt_sha256": guard.digest(record), "manager_status": manager_status,
                "installation_accepted": False, "native_startup_verified": False},
            "manager": {"status": manager_status, "unit": "stokowski-foo.service",
                        "installation_accepted": False, "native_startup_verified": False}})
        path = self.root / "control-evidence.json"
        _publish_once(path, 0o400, lambda f: f.write(evidence)); _sync_parent(path)
        guard.require(_read(path, guard.MAX_RECORD, guard.digest(evidence)) == evidence,
                      "retained Control evidence differs")
        try:
            reply = self._control_call(path, observe=False)
        except (subprocess.SubprocessError, ValueError, OSError):
            result = self.control_disposition()
            guard.require(result.get("outcome") == "replacement_bound",
                          "Control activation outcome unresolved; do not replay")
            reply = result["ack"]
        guard.require(reply.get("status") == "original_acknowledged"
                      and reply.get("request_id") == "retained-" + original
                      and reply.get("startup", {}).get("stage") == self.approval.stage_leaf,
                      "retained activation acknowledgement differs")
        raw = guard.encode(reply)
        ack = self.root / "control-activation-ack.json"
        _publish_once(ack, 0o400, lambda f: f.write(raw)); _sync_parent(ack)
        guard.require(_read(ack, guard.MAX_RECORD, guard.digest(raw)) == raw,
                      "retained activation acknowledgement not retained")

    def _control_call(self, evidence, *, observe):
        activation = self.pins["activation"]
        unit = activation["observe_unit"] if observe else activation["unit"]
        helper = "control-observe.py" if observe else "control-activate.py"
        _read(self.rollback_stage / helper, guard.MAX_RECORD, self.pins["files"][helper])
        launch_args = ["/usr/bin/systemd-run", "--quiet", "--wait", "--pipe", "--collect",
            "--unit=" + unit, "--property=User=983", "--property=Group=975",
            "--property=NoNewPrivileges=yes",
            "--property=Environment=UIF_FOO_CONTROL_CONFIG_SHA256=" + activation["config_sha256"],
            "--property=LoadCredential=authority-access.json:" + str(CONTROL_SECRET),
            "--property=LoadCredential=installer-evidence.json:" + str(evidence), "/usr/bin/python3.12",
            "-I", "-S", "-B", str(self.rollback_stage / helper)]
        result = subprocess.run(launch_args, check=True, capture_output=True, timeout=45)
        return _record(result.stdout.rstrip(b"\n"))

    def control_disposition(self):
        path = self.root / "control-evidence.json"
        try:
            guard.read_record(self.root, path.name)
        except FileNotFoundError:
            return {"outcome": "not_attempted"}
        reply = self._control_call(path, observe=True)
        if reply.get("outcome") == "prior_without_submission_record":
            # Protect against a Control process about to persist and submit.
            unit = self.pins["activation"]["unit"]
            state = subprocess.check_output(
                ["/usr/bin/systemctl", "show", unit, "-p", "ActiveState", "-p", "MainPID", "-p", "Job"],
                text=True, timeout=6)
            fields = dict(x.split("=", 1) for x in state.splitlines())
            guard.require(fields.get("ActiveState") in ("inactive", "failed")
                          and fields.get("MainPID") == "0" and not fields.get("Job"),
                          "Control activation might still be in flight")
            winner = CONTROL_ROOT / ("retained-" + self.operation) / "normal-activation.original"
            guard.require(not winner.exists() and not winner.is_symlink(),
                          "Control activation original appeared during reconciliation")
        raw = guard.encode(reply)
        observation = self.root / ("control-readback-" + guard.digest(raw) + ".json")
        if not observation.exists():
            _publish_once(observation, 0o400, lambda f: f.write(raw))
            _sync_parent(observation)
        guard.require(_read(observation, guard.MAX_RECORD, guard.digest(raw)) == raw,
                      "retained Control disposition readback differs")
        return reply

    def read_enrolled_native_listeners(self, pid, chosen):
        # Only the fixed, package-pinned read-only entrypoint, as the enrolled
        # controller. No role key or reviewer write capability is delegated.
        guard.require(type(pid) is int and pid > 0, "retained Native peer pid absent")
        role = _read(Path("/etc/uif/ordinary-uif1348/native-role.json"), 4096, self.pins["native_role_sha256"])
        guard.require(_record(role)["release_sha256"] == self.pins["guard_release_sha256"],
                      "retained Native release binding differs")
        probe = self.rollback_stage / "native-read-probe.py"
        _read(probe, 512_000, self.pins["files"]["probe.py"])
        request = self.file("probe-request.json")
        result = subprocess.run(
            ["/usr/sbin/runuser", "-u", "uif-stokowski", "--", "/usr/bin/python3.12",
             "-I", "-S", "-B", str(probe), str(pid), guard.digest(request),
             self.pins["guard_release_sha256"]], input=request, capture_output=True,
            check=True, timeout=20)
        reply = _record(result.stdout.rstrip(b"\n"))
        guard.require(reply["request_sha256"] == guard.digest(request),
                      "retained Native read scopes differ")
        return reply
