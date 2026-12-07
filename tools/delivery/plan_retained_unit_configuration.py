"""Build ordered unit input closures without modifying the manager or disk."""
from hashlib import sha256
import json
from pathlib import PurePosixPath
import re

UNIT_FILE = "/etc/systemd/system/stokowski-foo.service"
DROPINS = UNIT_FILE + ".d"
NORMAL = DROPINS + "/90-uif-commissioned-normal.conf"
FINAL = DROPINS + "/zz-uif-retained-checkpoint.conf"
STAGE = re.compile(r"/opt/uif-stokowski/uif1313-normal-[a-z0-9][a-z0-9.-]{1,65}")
LEAF = re.compile(r"[a-zA-Z0-9._-]+\.conf")


def _pin(values):
    projection = {path: {"mode": mode, "sha256": sha256(raw).hexdigest()}
                  for path, (mode, raw) in sorted(values.items())}
    encoded = json.dumps(projection, sort_keys=True, separators=(",", ":")).encode()
    return projection, sha256(encoded).hexdigest()


def _verify_leaf(path, mode, raw):
    p = PurePosixPath(path)
    if (str(p) != path or type(mode) is not int or mode not in (0o400, 0o444, 0o600, 0o644)
            or type(raw) is not bytes or not 0 < len(raw) <= 65536
            or not (path == UNIT_FILE or (str(p.parent) == DROPINS and LEAF.fullmatch(p.name)))):
        raise ValueError("unexpected unit input; do not omit from the closure")


def plan_unit_configuration(current, *, approved_dropin, stage, owned_final_sha256=None):
    """Keep immutable rollback bytes and explicitly override every late launcher.

    Use only when the enrolled owner has observed this exact ordered input set
    from systemd, verified its trusted custody and compared rollback evidence.
    The returned pins must be selected and the real loaded unit re-read after
    reload. This planner does not parse systemd or warrant service admission.
    """
    if (not isinstance(stage, str) or not STAGE.fullmatch(stage) or type(current) is not dict
            or not 2 <= len(current) <= 64 or not {UNIT_FILE, NORMAL}.issubset(current)):
        raise ValueError("unexpected effective systemd unit input set")
    for p, (mode, raw) in current.items():
        _verify_leaf(p, mode, raw)
    _verify_leaf(FINAL, 0o444, approved_dropin)
    if ((FINAL in current and sha256(current[FINAL][1]).hexdigest() != owned_final_sha256)
            or (FINAL not in current and owned_final_sha256 is not None)
            or any(p > FINAL for p in current if p != UNIT_FILE)):
        raise ValueError("retained selector would be shadowed or is already owned")
    exe = stage + "/venv/bin/python3.12"
    expected = f"ExecStart={exe} -I -S -B {stage}/launch.py".encode()
    assignments = [line.strip() for line in approved_dropin.splitlines()
                   if re.match(rb"^\s*ExecStart\s*=", line)]
    if assignments != [b"ExecStart=", expected]:
        raise ValueError("candidate launcher is not the approved fixed entrypoint")
    # Keep the normal selector canonical; the final paused override disables
    # automatic repeat launches during the one original cutover.
    final = approved_dropin.rstrip() + b"\n\n[Service]\nRestart=no\n"
    candidate = {**current, NORMAL: (0o444, approved_dropin), FINAL: (0o444, final)}
    preceding, prior = _pin(current)
    target, selected = _pin(candidate)
    return {"prior": preceding, "target": target, "prior_configuration_sha256": prior,
            "target_configuration_sha256": selected,
            "candidate": candidate, "rollback": dict(current)}


def plan_retained_rollback_configuration(current, *, approved_dropin, argv, owned_final_sha256=None):
    """Restore prior bytes first, then layer the separately reviewed old launcher wrapper."""
    if type(argv) is not tuple or not argv or not all(
            type(a) is str and re.fullmatch(r"[/a-zA-Z0-9_.-]+", a) for a in argv):
        raise ValueError("rollback command is not a fixed argument vector")
    if (type(current) is not dict or not 2 <= len(current) <= 64
            or not {UNIT_FILE, NORMAL}.issubset(current)):
        raise ValueError("unexpected effective systemd unit input set")
    for p, (mode, raw) in current.items():
        _verify_leaf(p, mode, raw)
    _verify_leaf(FINAL, 0o444, approved_dropin)
    command = b"ExecStart=" + " ".join(argv).encode()
    # The prior runtime keeps its original sandbox, service settings and arguments.
    if ((FINAL in current and sha256(current[FINAL][1]).hexdigest() != owned_final_sha256)
            or (FINAL not in current and owned_final_sha256 is not None)
            or any(p > FINAL for p in current if p != UNIT_FILE)
            or approved_dropin.splitlines() != [b"[Service]", b"ExecStart=", command, b"Restart=no"]):
        raise ValueError("rollback must override only the pinned launch command")
    candidate = {**current, FINAL: (0o444, approved_dropin)}
    preceding, prior = _pin(current)
    target, selected = _pin(candidate)
    return {"prior": preceding, "target": target, "prior_configuration_sha256": prior,
            "target_configuration_sha256": selected,
            "candidate": candidate, "rollback": dict(current)}
