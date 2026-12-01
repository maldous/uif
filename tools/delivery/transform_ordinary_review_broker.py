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
        if (key.role != "review" or type(binding) is not dict
                or set(binding) != {"profile_sha256", "evaluation_sha256"}
                or not all(_sha(pin) for pin in binding.values())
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
                if (set(review) != {"profile_sha256", "dropper", "guard", "auth_reference", "model", "effort",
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
                    from uif.ordinary_guarded_stock_child import run_stream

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
                            "schema": "uif.ordinary-guarded-stock-turn/2",
                            "request_sha256": request.digest, "prompt": work["prompt"],
                            "evaluation_sha256": work["ordinary_review"]["evaluation_sha256"],
                            "workspace": str(workspace), "codex_home": str(home),
                            "callback_path": str(path), "timeout_seconds": work["timeout_seconds"],
                            **{key: review[key] for key in ("model", "effort", "expected_user_id", "expected_plan_type")},
                        }), callback_root=witness, check_live=check_review_liveness)
                        if child.wait(timeout=4) != 0 or os.fstat(err.fileno()).st_size > LOG_LIMIT:
                            raise LaunchHold("ordinary_review_child_shutdown")
                        check_fence()
                        if (witness / "cancel.json").exists():
                            raise LaunchHold("ordinary_review_cancelled_before_settlement")
                        ordinary = (_record(path, 0), request.projection_sha256)
                        if ordinary[0] != {"schema": "uif.ordinary-guarded-stock-decision/2",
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
            if (manifest.get("workspace_sha256") != request.projection_sha256
                    or event.get("request_sha256") != request.digest
                    or event.get("schema") != "uif.ordinary-guarded-stock-decision/2"
                    or event.get("evaluation_sha256") != work.get("ordinary_review", {}).get("evaluation_sha256")):
                raise LaunchHold("ordinary_review_observation_binding")
            return {**asdict(result), "ordinary_proof": {
                "launch": request.to_record(), "terminal": terminal, "manifest": manifest, "event": event}}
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

_CHECK_ORIGINAL = 'def _check_original(cfg, directory, request):\n'
_ORDINARY_CHECK_ORIGINAL = '''def _ordinary_native_pool(cfg, database):
    return (cfg["controller_uid"] == 879 and type(cfg.get("ordinary_review")) is dict
            and database == Path("/var/lib/uif-stokowski/runtime/pool/state.sqlite"))


def _check_original(cfg, directory, request):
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
        (_CHECK_ORIGINAL, _ORDINARY_CHECK_ORIGINAL), (_OLD_WORK_READ, '    if isinstance(key, LedgerLaunchKey):\n'),
        (_POOL_CUSTODY, _ORDINARY_POOL_CUSTODY), (_POOL_POLICY, _ORDINARY_POOL_POLICY),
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
