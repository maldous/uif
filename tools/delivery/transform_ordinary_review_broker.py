"""Render the ordinary reviewer extension from the effective Foo broker preimage."""

from hashlib import sha256
from pathlib import PurePosixPath
import re


BROKER_SHA256 = '17eeae47bb90f64bec442401264d4d491c836b067aa219d3cedf018f693670dc'

_WORK = '''    if (set(work) != {"prompt", "timeout_seconds"} or not isinstance(work["prompt"], str)
'''
_ORDINARY_WORK = '''    work_fields = {"prompt", "timeout_seconds"}
    if "ordinary_review" in work:
        binding = work["ordinary_review"]
        fields = {"profile_sha256", "evaluation_sha256"}
        if isinstance(key, OrdinaryReviewLaunchKey) and isinstance(binding, dict) and "native_review" in binding:
            from uif.ordinary_guarded_stock_child import check_native_review_binding

            check_native_review_binding(binding["native_review"])
            fields.add("native_review")
        if (key.role != "review" or type(binding) is not dict
                or set(binding) != fields
                or not all(_sha(binding[pin]) for pin in ("profile_sha256", "evaluation_sha256"))
                or not isinstance(cfg.get("ordinary_review"), dict)
                or cfg["ordinary_review"].get("profile_sha256") != binding["profile_sha256"]):
            raise LaunchHold("ordinary_review_profile_binding")
        work_fields.add("ordinary_review")
    if (set(work) != work_fields or not isinstance(work["prompt"], str)
'''

_RETURN = '''def _return_outputs(cfg, role, directory, workspace_fd, attempt_fd):
'''
_ORDINARY_RETURN = '''def _return_outputs(cfg, role, directory, workspace_fd, attempt_fd, *, ordinary=None):
'''
_MANIFEST = '''    digest = _digest(result)
    _create(target / "manifest.json", result)
'''
_ORDINARY_MANIFEST = '''    if ordinary is not None:
        event, projection = ordinary
        if workspace_digest != projection or "final-message.txt" in result["artifacts"]:
            raise LaunchHold("ordinary_review_return_projection")
        event_path = target / "decision-event.json"
        _create(event_path, event)
        os.chown(event_path, controller_uid, controller_gid, follow_symlinks=False)
        result["artifacts"][event_path.name] = _digest(event)
    digest = _digest(result)
    _create(target / "manifest.json", result)
'''

_PREPARE = '''            slot, workspace, attempt, home = _prepare(role, cfg, directory, request)
'''
_ORDINARY_PREPARE = '''            if "ordinary_review" in work:
                review = cfg["ordinary_review"]
                if (set(review) != {"profile_sha256", "role_policy_sha256", "dropper", "guard", "auth_reference", "model", "effort",
                                    "expected_user_id", "expected_plan_type"}
                        or request.key.role != "review"):
                    raise LaunchHold("ordinary_review_policy_shape")
                role = {**role, **{name: review[name] for name in ("dropper", "guard", "auth_reference")}}
            slot, workspace, attempt, home = _prepare(role, cfg, directory, request)
'''

_CHILD = '''                child, started = _spawn_isolated(cg, cg_id, root, entries, command, (out, err),
                                                  witness, request, start_by, check_fence, startup=startup)
                _monitor(child, cg, (out, err), work)
'''
_ORDINARY_CHILD = '''                if "ordinary_review" not in work:
                    child, started = _spawn_isolated(cg, cg_id, root, entries, command, (out, err),
                                                      witness, request, start_by, check_fence, startup=startup)
                    _monitor(child, cg, (out, err), work)
                else:
                    from uif.ordinary_guarded_stock_child import NATIVE_REVIEW_EVENT, NATIVE_REVIEW_TURN, run_stream

                    native_review = work["ordinary_review"].get("native_review")
                    turn_schema = NATIVE_REVIEW_TURN if native_review is not None else "uif.ordinary-guarded-stock-turn/2"
                    event_schema = NATIVE_REVIEW_EVENT if native_review is not None else "uif.ordinary-guarded-stock-decision/2"

                    read_fd, write_fd = os.pipe2(os.O_CLOEXEC)
                    with os.fdopen(read_fd, "rb", buffering=0) as reader, \\
                            os.fdopen(write_fd, "wb", buffering=0) as writer:
                        child, started = _spawn_isolated(
                            cg, cg_id, root, entries, command, (writer, err), witness, request,
                            start_by, check_fence, startup=startup)
                        writer.close()
                        path = witness / "decision-event.json"
                        next_fence_check = time.monotonic()

                        def check_review_liveness():
                            nonlocal next_fence_check
                            if (witness / "cancel.json").exists() or os.fstat(err.fileno()).st_size > LOG_LIMIT:
                                return False
                            now = time.monotonic()
                            if now >= next_fence_check:
                                check_fence()
                                next_fence_check = time.monotonic() + 1
                            return True

                        event = run_stream(reader=reader, writer=child.stdin, raw=_wire({
                            "schema": turn_schema,
                            "request_sha256": request.digest, "prompt": work["prompt"],
                            "evaluation_sha256": work["ordinary_review"]["evaluation_sha256"],
                            "workspace": str(workspace), "codex_home": str(home),
                            "callback_path": str(path), "timeout_seconds": work["timeout_seconds"],
                            **({"native_review": native_review} if native_review is not None else {}),
                            **{key: review[key] for key in ("model", "effort", "expected_user_id", "expected_plan_type")},
                        }), callback_root=witness, check_live=check_review_liveness)
                        if child.wait(timeout=4) != 0 or os.fstat(err.fileno()).st_size > LOG_LIMIT:
                            raise LaunchHold("ordinary_review_child_shutdown")
                        check_fence()
                        if (witness / "cancel.json").exists():
                            raise LaunchHold("ordinary_review_cancelled_before_settlement")
                        ordinary = (_record(path, 0), request.projection_sha256)
                        if ordinary[0] != {"schema": event_schema,
                                           "request_sha256": request.digest,
                                           "evaluation_sha256": work["ordinary_review"]["evaluation_sha256"], **event}:
                            raise LaunchHold("ordinary_review_decision_event")
'''

_OBSERVE = '''    return result


def _policy(*, typed_only=False):
'''
_ORDINARY_OBSERVE = '''    if (action == "observe" and request.key.role == "review" and result.state == "exited-clean"
            and result.exit_code == 0 and result.output_sha256 is not None):
        terminal = _record(directory / ".role-helper" / "terminal.json", 0, result.receipt_sha256)
        owner = cfg["controller_uid"]
        manifest = _record(directory / "returned" / "manifest.json", owner, result.output_sha256)
        decision_pin = manifest.get("artifacts", {}).get("decision-event.json")
        if decision_pin is not None:
            event = _record(directory / ".role-helper" / "decision-event.json", 0, decision_pin)
            work = _record(directory / "request.json", owner, request.request_sha256)
            from uif.ordinary_guarded_stock_child import NATIVE_REVIEW_EVENT

            native_review = work.get("ordinary_review", {}).get("native_review")
            event_schema = NATIVE_REVIEW_EVENT if native_review is not None else "uif.ordinary-guarded-stock-decision/2"
            if (manifest.get("workspace_sha256") != request.projection_sha256
                    or event.get("request_sha256") != request.digest
                    or event.get("schema") != event_schema or event.get("native_review") != native_review
                    or event.get("evaluation_sha256") != work.get("ordinary_review", {}).get("evaluation_sha256")):
                raise LaunchHold("ordinary_review_observation_binding")
            return {**asdict(result), "ordinary_proof": {
                "launch": request.to_record(), "terminal": terminal, "manifest": manifest, "event": event},
                **({"terminal": terminal} if isinstance(request.key, OrdinaryReviewLaunchKey) else {})}
    if action == "observe" and isinstance(request.key, OrdinaryReviewLaunchKey) and result.release_safe:
        terminal = _record(directory / ".role-helper" / "terminal.json", 0, result.receipt_sha256)
        return {**asdict(result), "terminal": terminal}
    return result


def _policy(*, typed_only=False):
'''

_TYPED_CONFIG = '''    if typed_only:
        from uif.supervisor import TYPED_POLICY as supervisor_policy

        for parent in supervisor_policy.parents:
            _dir(parent, 0, 0o022)
        registration = _record(supervisor_policy, 0, forbidden=0o022)["role_policy"]
        expected = registration["sha256"]
        if registration["path"] != str(policy) or not _sha(expected):
            raise LaunchHold("role_launch_typed_policy")
'''

_POOL_CUSTODY = '''    database = _path(cfg["pool_database"])
    _dir(database.parent, uid, 0o077)
    fd = os.open(database, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        _regular(fd, uid, 0o077)
    finally:
        os.close(fd)
    db = sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=1)
    try:
        row = db.execute("SELECT fingerprint, status FROM leases WHERE id=?", (key.lease_id,)).fetchone()
'''
_ORDINARY_POOL_CUSTODY = '''    work = _record(directory / "request.json", uid, request.request_sha256)
    database = _path(cfg["pool_database"])
    pool_uid = uid
    if not database.is_relative_to(_path(cfg["controller_root"])):
        if key.role != "review" or "ordinary_review" not in work or not _ordinary_native_pool(cfg, database):
            raise LaunchHold("ordinary_review_pool_boundary")
        pool_uid = 1000
    _dir(database.parent, pool_uid, 0o077)
    fd = os.open(database, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        _regular(fd, pool_uid, 0o077)
    finally:
        os.close(fd)
    db = sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=1)
    try:
        row = db.execute("SELECT fingerprint, status FROM leases WHERE id=?", (key.lease_id,)).fetchone()
'''

_POOL_POLICY = '''    if not all(_path(cfg[field]).is_relative_to(control) for field in ("pool_database", "operation_locks")):
        raise LaunchHold("role_launch_pool_boundary")
'''
_ORDINARY_POOL_POLICY = '''    database = _path(cfg["pool_database"])
    if (not _path(cfg["operation_locks"]).is_relative_to(control)
            or (not database.is_relative_to(control) and not (typed_only and _ordinary_native_pool(cfg, database)))):
        raise LaunchHold("role_launch_pool_boundary")
'''

_CONTROLLER_POLICY = '''    control = _dir(_path(cfg["controller_root"]), cfg["controller_uid"], 0o077)
    if control.stat().st_gid != cfg["controller_gid"]:
'''
_ORDINARY_CONTROLLER_POLICY = '''    ordinary = typed_only and _ordinary_native_pool(cfg, _path(cfg["pool_database"]))
    control_identity = 1000 if ordinary else cfg["controller_uid"]
    control_group = 1000 if ordinary else cfg["controller_gid"]
    control = _dir(_path(cfg["controller_root"]), control_identity, 0o077)
    if ordinary and control != Path("/var/lib/uif-stokowski/runtime"):
        raise LaunchHold("ordinary_review_stage_boundary")
    if control.stat().st_gid != control_group:
'''

_CHECK_ORIGINAL = 'def _check_original(cfg, directory, request):\n'
_ORDINARY_CHECK_ORIGINAL = '''def _ordinary_native_pool(cfg, database):
    return (cfg["controller_uid"] == 879 and type(cfg.get("ordinary_review")) is dict
            and database == Path("/var/lib/uif-stokowski/runtime/pool/state.sqlite"))


def _check_original(cfg, directory, request):
'''

_ORDINARY_KEY = '''@dataclass(frozen=True)
class OrdinaryReviewLaunchKey:
    original_id: str
    issue_id: str
    intent_sha256: str
    lease_id: str
    role = "review"

    def __post_init__(self):
        if (not _sha(self.original_id) or not _sha(self.intent_sha256)
                or str(UUID(self.issue_id)) != self.issue_id or not _token(self.lease_id)):
            raise LaunchHold("ordinary_review_launch_key")

    @property
    def workspace_key(self):
        return "ledger-" + _digest({"original_id": self.original_id})


@dataclass(frozen=True)
class LaunchRequest:
'''

_ORDINARY_VALIDATION = '''def _check_ordinary_original(cfg, directory, request):
    uid = cfg["controller_uid"]
    key = request.key
    typed = cfg["ordinary_review"]
    admission = _record(directory / "admission.json", uid, request.admission_sha256)
    intent = _record(directory / "intent.json", uid, key.intent_sha256)
    work = _record(directory / "request.json", uid, request.request_sha256)
    ordinary = work.get("ordinary_review")
    review_fields = {"profile_sha256", "evaluation_sha256"}
    if type(ordinary) is dict and "native_review" in ordinary:
        from uif.ordinary_guarded_stock_child import check_native_review_binding

        check_native_review_binding(ordinary["native_review"])
        review_fields.add("native_review")
    if (set(work) != {"prompt", "timeout_seconds", "ordinary_review"}
            or not isinstance(work["prompt"], str) or not work["prompt"].strip()
            or type(work["timeout_seconds"]) is not int or not 1 <= work["timeout_seconds"] <= 600
            or type(ordinary) is not dict or set(ordinary) != review_fields
            or ordinary["profile_sha256"] != typed["profile_sha256"]
            or not _sha(ordinary["evaluation_sha256"])):
        raise LaunchHold("ordinary_review_work")
    evaluation = ordinary["evaluation_sha256"]
    if (set(intent) != {"schema", "original_id", "evaluation_sha256", "binding"}
            or intent["schema"] != "uif.ordinary-review-guard-intent/1"
            or intent["original_id"] != key.original_id or intent["evaluation_sha256"] != evaluation):
        raise LaunchHold("ordinary_review_intent")
    binding = intent["binding"]
    fingerprint = _digest(binding)
    if (type(binding) is not dict or binding.get("mode") != "native-review-read-only"
            or binding.get("write_roots") != [] or type(binding.get("read_roots")) is not list
            or len(binding["read_roots"]) != 1 or not _sha(binding.get("source_sha256"))
            or request.policy_sha256 != typed["role_policy_sha256"]
            or admission != {"schema": "uif.ordinary-review-admission/1", "evaluation_sha256": evaluation,
                    "profile_sha256": typed["profile_sha256"], "role_policy_sha256": request.policy_sha256,
                    "lease_id": key.lease_id, "binding_sha256": fingerprint,
                    "source_sha256": binding["source_sha256"]}):
        raise LaunchHold("ordinary_review_admission")
    if _record(directory / "fence.json", uid) != {
            "schema": SCHEMA, "request_sha256": request.digest,
            "lease": key.lease_id, "binding_sha256": fingerprint}:
        raise LaunchHold("ordinary_review_original_fence")
    lock = _dir(_path(cfg["operation_locks"]), uid, 0o077) / (key.original_id + ".lock")
    with os.fdopen(os.open(lock, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        _regular(stream.fileno(), uid, 0o077)
        try:
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            pass
        else:
            raise LaunchHold("ordinary_review_original_fence_not_held")
    database = _path(cfg["pool_database"])
    _dir(database.parent, uid, 0o077)
    with os.fdopen(os.open(database, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        _regular(stream.fileno(), uid, 0o077)
    db = sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=1)
    try:
        lease = db.execute("SELECT fingerprint, status FROM leases WHERE id=?", (key.lease_id,)).fetchone()
    finally:
        db.close()
    if lease != (fingerprint, "running"):
        raise LaunchHold("ordinary_review_running_lease")
    resources = binding["resources"]
    limits = {name: resources[name] for name in ("cpu_millis", "memory_bytes")}
    if any(type(limit) is not int or limit <= 0 for limit in limits.values()):
        raise LaunchHold("ordinary_review_resource_binding")
    return work, limits


def _check_original(cfg, directory, request):
    if isinstance(request.key, OrdinaryReviewLaunchKey):
        return _check_ordinary_original(cfg, directory, request)
'''

_ORDINARY_HANDLE = '''    if typed_only and type(cfg.get("ordinary_review")) is dict:
        database = _path(cfg["pool_database"])
        if not _ordinary_native_pool(cfg, database):
            raise LaunchHold("ordinary_review_pool_boundary")
        runtime = _dir(database.parent.parent, 1000, 0o077)
        stage = _dir(runtime / "ordinary-review", 1000, 0o077)
        if stage.stat().st_gid != 1000:
            raise LaunchHold("ordinary_review_stage_group")
        cfg = {**cfg, "controller_root": str(stage), "controller_uid": 1000, "controller_gid": 1000,
               "operation_locks": str(stage / "operations")}
    directory = _dir(_path(cfg["controller_root"]) / slot, cfg["controller_uid"], 0o077)
    request = _request(directory, cfg["controller_uid"])
    if isinstance(request.key, OrdinaryReviewLaunchKey) != (cfg["controller_uid"] == 1000
            and typed_only and type(cfg.get("ordinary_review")) is dict):
        raise LaunchHold("ordinary_review_launch_boundary")
'''

_AUTH = '''    for parent in auth.parents:
        _dir(parent, 0, 0o022)
    meta = auth.lstat()
'''
_ORDINARY_AUTH = '''    enrolled_auth = Path("/var/lib/uif-stokowski/reviewer-auth-uif1348/home/auth.json")
    for parent in auth.parents:
        if isinstance(request.key, OrdinaryReviewLaunchKey) and auth == enrolled_auth and parent == auth.parent:
            _dir(parent, uid, 0o077)
        else:
            _dir(parent, 0, 0o022)
    meta = auth.lstat()
'''

_OLD_WORK_READ = '''    work = _record(directory / "request.json", uid, request.request_sha256)
    if isinstance(key, LedgerLaunchKey):
'''


# This successor has a separate wrapper, package pin and entry point. The
# live start/observe/cancel helper remains a byte-identical rendering.
_RETIRE = '''
def _retirement_dir_info(fd, uid, forbidden):
    info = os.fstat(fd)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or info.st_mode & forbidden:
        raise LaunchHold("ordinary_retirement_directory")
    return info


@dataclass(frozen=True)
class _RetirementDirectory:
    path: Path
    fd: int
    parent_fd: int | None
    uid: int

    @classmethod
    def open(cls, stack, path, uid, parent=None):
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
        parent_fd = None if parent is None else parent.fd
        fd = os.open(path if parent is None else path.name, flags, dir_fd=parent_fd)
        stack.callback(os.close, fd)
        directory = cls(path, fd, parent_fd, uid)
        directory.check_name()
        return directory

    def check_name(self):
        info = _retirement_dir_info(self.fd, self.uid, 0o077)
        if (not os.path.samestat(info, self.path.lstat()) or self.parent_fd is not None
                and not os.path.samestat(info, os.stat(self.path.name, dir_fd=self.parent_fd, follow_symlinks=False))):
            raise LaunchHold("ordinary_retirement_directory_changed")

    @property
    def name(self):
        return self.path.name

    def __truediv__(self, name):
        # Only the installed observer's fixed existence/mtime probes use this path.
        return Path("/proc/self/fd") / str(self.fd) / name

    def read(self, name, uid, *, durable=False):
        with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                               dir_fd=self.fd), "rb") as stream:
            info = _regular(stream.fileno(), uid, 0o077)
            if stat.S_IMODE(info.st_mode) != 0o600:
                raise LaunchHold("ordinary_retirement_record_mode")
            raw = stream.read(MAX_RECORD + 1)
            if durable:
                os.fsync(stream.fileno())
        return raw

    def record(self, name, uid, expected=None):
        raw = self.read(name, uid)
        value = _json(raw)
        if raw != _wire(value) or expected is not None and sha256(raw).hexdigest() != expected:
            raise LaunchHold("ordinary_retirement_record_pin")
        return value


def _review_owner_identity(owner):
    if (type(owner) is not dict or set(owner) != {"unit", "uid", "boot_id", "pid_namespace", "pid", "start_ticks"}
            or owner["unit"] != "stokowski-foo.service" or type(owner["uid"]) is not int or owner["uid"] != 1000
            or owner["boot_id"] != _boot() or owner["pid_namespace"] != os.stat("/proc/self/ns/pid").st_ino
            or any(type(owner[k]) is not int or owner[k] <= 0 for k in ("pid", "start_ticks", "pid_namespace"))):
        raise LaunchHold("ordinary_retirement_owner_identity")
    return owner["pid"], owner["start_ticks"]


def _review_prior_exited(owner):
    pid, ticks = _review_owner_identity(owner)
    # pidfd_open interprets the caller's PID namespace. Refuse starttime
    # comparisons if procfs displays PIDs relative to an ancestor namespace.
    nspids = [line.split()[1:] for line in Path("/proc/self/status").read_text().splitlines()
              if line.startswith("NSpid:")]
    if nspids != [[str(os.getpid())]]:
        raise LaunchHold("ordinary_retirement_proc_namespace")
    try:
        fd = os.pidfd_open(pid)
    except ProcessLookupError:
        return True
    try:
        try:
            if _start_ticks(pid) != ticks:
                return True
        except FileNotFoundError:
            pass
        poller = select.poll()
        poller.register(fd, select.POLLIN)
        return any(events & select.POLLIN for _, events in poller.poll(0))
    finally:
        os.close(fd)


def _retirement_evidence(cfg, directory, records, request):
    uid, key = cfg["controller_uid"], request.key
    work = directory.record("request.json", uid, request.request_sha256)
    intent = directory.record("intent.json", uid, key.intent_sha256)
    native = work["ordinary_review"]["native_review"]
    binding = intent["binding"]
    directory.record("admission.json", uid, request.admission_sha256)
    if directory.record("fence.json", uid) != {
            "schema": SCHEMA, "request_sha256": request.digest,
            "lease": key.lease_id, "binding_sha256": _digest(binding)}:
        raise LaunchHold("ordinary_retirement_fence_changed")
    core = records.record(key.original_id + ".core-review", uid)
    original_intent = records.record(key.original_id + ".core-generation-intent", uid)
    generation = directory.record("core-owner-generation.json", uid)
    retired = directory.record("core-owner-retirement.json", uid)
    native_request, route = core["request"], core["route"]
    turn = native_request["turn"]
    original = _digest({"schema": "uif.native-guarded-review/1", "issue": turn["issue_id"],
                        "run": turn["run"], "attempt": turn["attempt"]})
    request_pin = _digest(native_request)
    runner = {"slot": request.slot, "lease_id": key.lease_id, "role_policy_sha256": request.policy_sha256,
              "launch_sha256": request.digest, "workspace_key": key.workspace_key}
    slot_identity = os.fstat(directory.fd)
    common = {"original_id": original, "request_sha256": request_pin, "slot": request.slot,
              "launch_sha256": request.digest, "lease_id": key.lease_id}
    if (cfg["controller_uid"] != 1000 or not isinstance(key, OrdinaryReviewLaunchKey)
            or set(core) != {"schema", "request", "route", "lease_id", "binding", "runner_request", "generation_sha256"}
            or core["schema"] != "uif.current-core-pool-review/2" or core["runner_request"] != runner
            or core["lease_id"] != key.lease_id or core["binding"] != binding
            or key.original_id != original or key.issue_id != turn["issue_id"]
            or key.lease_id != "ordinary-review-" + original or turn["stage"] != "independent-review"
            or (turn["runner"], route["provider"], route["client"], route["repository"], route["roles"])
            != ("codex", "codex", "codex", "maldous/uif", ["review"])
            or turn["model"] != route["model"] or native_request["reviewer_account_sha256"] != route["account_sha256"]
            or native != {"request_sha256": request_pin, "candidate": native_request["candidate"]}
            or request_pin != work["ordinary_review"]["evaluation_sha256"]
            or binding["mode"] != "native-review-read-only" or binding["owner"] != "ordinary-reviewer"
            or binding["write_roots"] != [] or binding["head"] != native["candidate"]
            or binding["task_sha256"] != request_pin or binding["source_sha256"] != native_request["checkpoint_sha256"]
            or native_request["reviewer_profile_sha256"] != cfg["ordinary_review"]["profile_sha256"]
            or core["generation_sha256"] != _digest(generation)
            or type(generation.get("slot_dev")) is not int or type(generation.get("slot_ino")) is not int
            or original_intent != {k: v for k, v in generation.items()
                                   if k not in ("launch_sha256", "slot_dev", "slot_ino")}
            or generation != {**common, "slot_dev": slot_identity.st_dev, "slot_ino": slot_identity.st_ino,
                              "schema": "uif.core-review-owner-generation/1",
                              "binding_sha256": _digest(binding), "route_sha256": _digest(route),
                              "owner": generation.get("owner")}
            or retired != {**common, "schema": "uif.core-review-owner-retirement/1",
                           "generation_sha256": _digest(generation), "retired_by": retired.get("retired_by"),
                           "death": retired.get("death")}
            or retired["death"] not in ("pid-absent", "pid-reused", "process-exited")):
        raise LaunchHold("ordinary_retirement_binding")
    if (_review_owner_identity(retired["retired_by"]) == _review_owner_identity(generation["owner"])
            or not _review_prior_exited(generation["owner"])):
        raise LaunchHold("ordinary_retirement_prior_alive")
    return _digest(retired)


def _publish_retirement(directory, request, revalidate):
    # Build root records outside the Native-writable slot tree. Only the
    # no-replace final rename targets the opened, exact Native directory.
    custody = _dir(directory.path.parents[2], 0, 0o022)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    with tempfile.TemporaryDirectory(prefix=".review-retire-", dir=custody) as private:
        staged = Path(private) / "witness"
        staged.mkdir(mode=0o700)
        _create(staged / "reservation.json", _reservation(request, decision=CANCEL_BEFORE_START))
        _create(staged / "terminal.json", _cancel_terminal(request))
        _sync(Path(private))
        parent = os.open(private, flags)
        try:
            revalidate()
            directory.check_name()
            if _linux().syscall(316, parent, b"witness", directory.fd, b".role-helper", 1) != 0:
                error = ctypes.get_errno()
                if error == errno.EEXIST:
                    directory.check_name()
                    return
                raise LaunchHold("ordinary_retirement_rename")
            os.fsync(directory.fd)
            os.fsync(parent)
            directory.check_name()
        finally:
            os.close(parent)


def _retire_ordinary_original(cfg, slot):
    uid = cfg["controller_uid"]
    with ExitStack() as stack:
        stage = _RetirementDirectory.open(stack, _path(cfg["controller_root"]), uid)
        directory = _RetirementDirectory.open(stack, stage.path / slot, uid, stage)
        records = _RetirementDirectory.open(stack, stage.path / "records", uid, stage)
        request = _request(directory, uid)
        if type(request.key) is not OrdinaryReviewLaunchKey or request.key.role != "review":
            raise LaunchHold("ordinary_retirement_role")

        def evidence():
            for item in (stage, directory, records):
                item.check_name()
            if directory.record("launch.json", uid, request.digest) != request.to_record():
                raise LaunchHold("ordinary_retirement_launch_changed")
            return _retirement_evidence(cfg, directory, records, request)

        pin = evidence()
        witness_path = directory.path / ".role-helper"
        if not os.path.lexists(directory / ".role-helper"):
            _check_ordinary_original(cfg, directory, request)
            if os.path.lexists(_cgroup(cfg, request.slot)):
                return LaunchObservation("uncertain", request.digest)
            def revalidate():
                _check_ordinary_original(cfg, directory, request)
                if evidence() != pin or os.path.lexists(_cgroup(cfg, request.slot)):
                    raise LaunchHold("ordinary_retirement_evidence_changed")

            _publish_retirement(directory, request, revalidate)
        witness = _RetirementDirectory.open(stack, witness_path, 0, directory)
        result = _observe(cfg, witness, request)
        if result.release_safe:
            terminal = witness.record("terminal.json", 0, result.receipt_sha256)
            if terminal == _cancel_terminal(request) and os.path.lexists(_cgroup(cfg, request.slot)):
                raise LaunchHold("ordinary_retirement_cgroup_changed")
            result = {**asdict(result), "terminal": terminal}
        if evidence() != pin:
            raise LaunchHold("ordinary_retirement_evidence_changed")
        witness.check_name()
        directory.check_name()
        return result


def _handle(cfg, action, slot, *, typed_only=False):
    if (not typed_only or action != "retire" or type(cfg.get("ordinary_review")) is not dict
            or not _ordinary_native_pool(cfg, _path(cfg["pool_database"]))):
        raise LaunchHold("ordinary_retirement_role")
''' + _ORDINARY_HANDLE.split('    directory = _dir(')[0] + '''    return _retire_ordinary_original(cfg, slot)
'''


def _retirement_only(source):
    # Only the dedicated candidate bypasses the positive *launch* lock
    # probe. The Pool binding, resource limits and policy checks still run.
    start = source.index('    lock = _dir(', source.index('def _check_ordinary_original('))
    end = source.index('    database = _path(cfg["pool_database"])', start)
    source = source[:start] + source[end:]
    # Read every immutable record from the directory descriptor retained
    # before validation. The installed observation predicates stay intact.
    for start_tag, end_tag in (('def _check_ordinary_original(', 'def _check_original('),
                               ('def _request(', 'def _check_ordinary_original(')):
        start = source.index(start_tag)
        end = source.index(end_tag, start)
        body = source[start:end].replace('_record(directory / "', 'directory.record("')
        source = source[:start] + body + source[end:]
    start = source.index('def _observe(cfg, witness, request):')
    end = source.index('def _reservation(', start)
    body = source[start:end]
    for before, after in (
        ('if not os.path.lexists(witness):', 'if witness is None:'),
        ('_dir(witness, 0, 0o077)', '_retirement_dir_info(witness.fd, 0, 0o077)'),
        ('_record(witness / "', 'witness.record("'), ('_read(witness / "', 'witness.read("'),
        ('_read(terminal, 0)', 'witness.read("terminal.json", 0)'),
        ('_sync(witness)', 'os.fsync(witness.fd)'), ('_sync(witness.parent)', 'os.fsync(witness.parent_fd)'),
    ):
        if before not in body:
            raise ValueError('unexpected retirement observation anchor')
        body = body.replace(before, after)
    source = source[:start] + body + source[end:]
    start = source.index('def _handle(cfg, action, slot, *, typed_only=False):')
    end = source.index('def _policy(*, typed_only=False):', start)
    source = source[:start] + _RETIRE + '\n\n' + source[end:]
    prior = 'args[0] not in {"start", "observe", "cancel"}'
    if source.count(prior) != 1:
        raise ValueError('unexpected retirement broker action')
    source = source.replace(prior, '(not typed_only or args[0] != "retire")')
    return source


def render_broker(raw, *, typed_config_path=None, typed_config_sha256=None, retirement_only=False):
    """Keep the production helper preimage, adding only the pinned reviewer path."""
    if sha256(raw).hexdigest() != BROKER_SHA256:
        raise ValueError('unrecognized effective role broker')
    source = raw.decode()
    for prior, updated in (
        (_WORK, _ORDINARY_WORK), (_RETURN, _ORDINARY_RETURN), (_MANIFEST, _ORDINARY_MANIFEST),
        (_PREPARE, _ORDINARY_PREPARE), (_CHILD, _ORDINARY_CHILD), (_OBSERVE, _ORDINARY_OBSERVE),
        (_CHECK_ORIGINAL, _ORDINARY_CHECK_ORIGINAL.replace(_CHECK_ORIGINAL, _ORDINARY_VALIDATION)),
        (_OLD_WORK_READ, '    if isinstance(key, LedgerLaunchKey):\n'),
        ('@dataclass(frozen=True)\nclass LaunchRequest:\n', _ORDINARY_KEY),
        ('key: LaunchKey | LedgerLaunchKey | LedgerReviewLaunchKey',
         'key: LaunchKey | LedgerLaunchKey | LedgerReviewLaunchKey | OrdinaryReviewLaunchKey'),
        ('isinstance(self.key, (LaunchKey, LedgerLaunchKey, LedgerReviewLaunchKey))',
         'isinstance(self.key, (LaunchKey, LedgerLaunchKey, LedgerReviewLaunchKey, OrdinaryReviewLaunchKey))'),
        ('            record["role"] = self.key.role\n        return record',
         '            record["role"] = self.key.role\n'
         '        elif isinstance(self.key, OrdinaryReviewLaunchKey):\n'
         '            record.update(schema="uif-role-launch/3", role="review")\n        return record'),
        ('    elif data.get("schema") == LEDGER_SCHEMA:\n',
         '    elif data.get("schema") == "uif-role-launch/3":\n'
         '        del data["schema"]\n'
         '        if data.pop("role", None) != "review":\n'
         '            raise LaunchHold("ordinary_review_launch_role")\n'
         '        data["key"] = OrdinaryReviewLaunchKey(**data["key"])\n'
         '        request = LaunchRequest(**data)\n    elif data.get("schema") == LEDGER_SCHEMA:\n'),
        ('    directory = _dir(_path(cfg["controller_root"]) / slot, cfg["controller_uid"], 0o077)\n'
         '    request = _request(directory, cfg["controller_uid"])\n', _ORDINARY_HANDLE),
        (_AUTH, _ORDINARY_AUTH),
        (_POOL_CUSTODY, _ORDINARY_POOL_CUSTODY), (_POOL_POLICY, _ORDINARY_POOL_POLICY),
        (_CONTROLLER_POLICY, _ORDINARY_CONTROLLER_POLICY),
        ('    projection_fds = []\n    cg = _cgroup(cfg, request.slot)\n',
         '    projection_fds = []\n    ordinary = None\n    cg = _cgroup(cfg, request.slot)\n'),
        ('_return_outputs(cfg, role, directory, *projection_fds)',
         '_return_outputs(cfg, role, directory, *projection_fds, ordinary=ordinary)'),
        ('        print(_wire({"schema": SCHEMA, **asdict(result)}).decode())',
         '        fields = result if type(result) is dict else asdict(result)\n'
         '        print(_wire({"schema": SCHEMA, **fields}).decode())'),
    ):
        if source.count(prior) != 1:
            raise ValueError('expected unique effective broker anchors')
        source = source.replace(prior, updated)
    if typed_config_path is not None or typed_config_sha256 is not None:
        if (type(typed_config_path) is not str or not re.fullmatch(r'/etc/uif/ordinary-uif1348/[A-Za-z0-9._-]+\.json', typed_config_path)
                or PurePosixPath(typed_config_path).as_posix() != typed_config_path
                or type(typed_config_sha256) is not str or not re.fullmatch(r'[a-f0-9]{64}', typed_config_sha256)
                or source.count(_TYPED_CONFIG) != 1
                or source.count('TYPED_POLICY = Path("/etc/uif/typed-role-launch.json")') != 1):
            raise ValueError('expected separately pinned ordinary typed policy')
        source = source.replace('TYPED_POLICY = Path("/etc/uif/typed-role-launch.json")',
                                f'TYPED_POLICY = Path({typed_config_path!r})')
        source = source.replace(_TYPED_CONFIG, f'    if typed_only:\n        expected = {typed_config_sha256!r}\n')
    if type(retirement_only) is not bool or retirement_only and typed_config_path is None:
        raise ValueError('expected fixed retirement policy')
    if retirement_only:
        source = _retirement_only(source)
    compile(source, 'role_broker.py', 'exec', dont_inherit=True)
    return source.encode()
