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


def render_broker(raw, *, typed_config_path=None, typed_config_sha256=None):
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
    compile(source, 'role_broker.py', 'exec', dont_inherit=True)
    return source.encode()
