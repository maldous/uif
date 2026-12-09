"""Foo owner-side proof and private stock assessor assembly."""
import asyncio
from contextlib import asynccontextmanager
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
import re
import stat
import subprocess
from uif.handoff_store import digest
from uif.native_model_adapter import Unavailable
from uif.provider_pool import ProviderRoute
from uif.stokowski_cloudflare.stock_codex import StockCodexBinding

logger = logging.getLogger(__name__)

ROOT = Path("/opt/uif-stokowski/uif-stock-assess")
WORKSPACES = Path("/var/lib/uif-stokowski/native-core-workspaces/uif")
PROJECTIONS = Path("/var/lib/uif-stokowski/uif-stock-assess-projections")
UNIT = "uif-stock-assess.service"
UNIT_FILE = Path("/etc/systemd/system") / UNIT
SOCKET = "/run/uif-stock-assess/app.sock"
PROOF = ROOT / "runtime-observation.json"
FIELDS = {
    "MainPID", "InvocationID", "ActiveState", "PrivateTmp", "ProtectHome",
    "ProtectSystem", "NoNewPrivileges", "User",
}


def read_safe(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
        raise ValueError("Assessor owner record is writable")
    return path.read_bytes()


def systemd_readback():
    args = ["/usr/bin/systemctl", "show", UNIT]
    for field in sorted(FIELDS):
        args.extend(("-p", field))
    return dict(row.split("=", 1) for row in subprocess.check_output(args, text=True, timeout=3).splitlines())


def matched(proof):
    current = systemd_readback()
    expected = {
        "MainPID": str(proof["pid"]), "InvocationID": proof["invocation"],
        "ActiveState": "active", "PrivateTmp": "yes", "ProtectHome": "yes",
        "ProtectSystem": "strict", "NoNewPrivileges": "yes", "User": "uif-stock-assess",
    }
    return (
        current == expected
        and json.loads(read_safe(PROOF)) == proof
        and sha256(read_safe(UNIT_FILE)).hexdigest() == proof["unit_sha256"]
        and sha256(read_safe(ROOT / "profile/config.toml")).hexdigest() == proof["profile_sha256"]
    )


def acl_workspace_readable(path, uid):
    components = (*reversed(path.parents), path)
    for entry in components:
        acl = subprocess.check_output(
            ["/bin/getfacl", "--absolute-names", "--omit-header", "--numeric", str(entry)],
            text=True, timeout=3,
        )
        access = {}
        for row in acl.splitlines():
            if row and not row.startswith(("default:", "#")):
                key, value = row.split()[0].rsplit(":", 1)
                access[key] = set(value)
        needed = {"r", "x"} if entry == path else {"x"}
        if entry.stat().st_uid == uid:
            effective = access.get("user:", set())
        elif f"user:{uid}" in access:
            effective = access[f"user:{uid}"] & access.get("mask:", set("rwx"))
        else:
            # Do not assume the selected service group grants workspace access.
            # Existing explicit UID ACL remains the supported way to grant it.
            effective = access.get("other:", set())
        if not needed <= effective:
            return False
    return True


def workspace_confinement(proof, workspace, pid):
    target = Path(workspace)
    if (target.parent != PROJECTIONS or target.resolve(strict=True) != target or target.is_symlink()
            or not re.fullmatch(r"UIF-[1-9][0-9]*-[a-f0-9]{32}", target.name) or any(target.iterdir())):
        return False
    if pid != proof["pid"] or not matched(proof):
        return False
    mounts = []
    for line in Path(f"/proc/{pid}/mountinfo").read_text().splitlines():
        values = line.split()
        where = Path(values[4])
        if target.is_relative_to(where) or where.is_relative_to(target):
            mounts.append((where, values[5].split(",")))
    ancestors = [pair for pair in mounts if target.is_relative_to(pair[0])]
    return bool(ancestors and "ro" in max(ancestors, key=lambda x: len(x[0].parts))[1]
        and all("ro" in opts for where, opts in mounts if where.is_relative_to(target))
        and acl_workspace_readable(target, proof["uid"]))


def stage_projection(uid):
    @asynccontextmanager
    async def prepare_plan_cwd(call):
        stage = call.stage
        operation = call.turn.invocation
        if (
            (stage.stage, stage.role, stage.permission_mode) != ("assess", "assess", "plan")
            or stage.workspace.parent != WORKSPACES or stage.workspace.name != stage.issue_identifier
            or not re.fullmatch(r"UIF-[1-9][0-9]*", stage.issue_identifier)
            or type(operation) is not str or not re.fullmatch(r"[a-f0-9]{32}", operation)
        ):
            raise Unavailable("Stock projection requires exact no-write Native assessment")
        await call.assert_current()
        target = PROJECTIONS / f"{stage.issue_identifier}-{operation}"
        if (
            PROJECTIONS.resolve(strict=True) != PROJECTIONS or PROJECTIONS.stat().st_uid != os.getuid()
            or PROJECTIONS.stat().st_mode & 0o022
        ):
            raise Unavailable("Stock projection spool is not enrolled")
        try:
            target.mkdir(mode=0o700)
            first = target.lstat()
        except OSError as exc:
            raise Unavailable("Stock projection cannot be opened for this original") from exc
        try:
            try:
                subprocess.run(
                    ["/bin/setfacl", "-m", f"u:{uid}:r-x", str(target)],
                    check=True, timeout=3, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                raise Unavailable("Stock projection access cannot be granted for this original") from exc
            await call.assert_current()
            yield target
        finally:
            try:
                current = target.lstat()
                if (current.st_dev, current.st_ino) != (first.st_dev, first.st_ino):
                    raise OSError("Stock projection identity changed")
                # Exact new empty leaf only; never remove nested files or shared ancestors.
                target.rmdir()
            except OSError:
                # Cleanup cannot overwrite a terminal or uncertain provider result.
                logger.warning("Preserved stock assessment projection for exact reconciliation: %s",
                               target.name)

    return prepare_plan_cwd


def build_assessor(existing, lineage, *, max_turn_seconds):
    proof = json.loads(read_safe(PROOF))
    if proof["schema"] != "uif.foo-stock-assessment-runtime/1" or not matched(proof):
        raise ValueError("Dedicated stock assessor is not verified")
    if type(existing) is not StockCodexBinding or existing.route.model != "gpt-6.2-sol":
        raise ValueError("Existing included stock account differs")
    binding = StockCodexBinding(auth_scope_id=existing.auth_scope_id, route=existing.route,
                                socket_path=SOCKET, included_only=True)
    epoch = proof["credential_epoch_sha256"]
    route = ProviderRoute(
        "codex-foo-isolated-assessment", "codex", "codex", existing.route.model,
        proof["executable_sha256"], proof["account_sha256"], epoch,
        digest({"role": "assess", "profile": proof["profile_sha256"], "unit": proof["unit_sha256"]}),
        lineage.workspace_id, lineage.project_id, lineage.repository, frozenset({"assess"}),
    )

    def credential_epoch():
        try:
            return epoch if matched(proof) else None
        except (OSError, ValueError, subprocess.SubprocessError):
            return None

    def binary_matches(pid, expected):
        return pid == proof["pid"] and expected == proof["executable_sha256"] and credential_epoch() == epoch

    async def assert_isolated(workspace, pid):
        try:
            return await asyncio.to_thread(workspace_confinement, proof, workspace, pid)
        except (OSError, ValueError, subprocess.SubprocessError):
            return False

    return binding, {
        "stock_route": route, "credential_epoch": credential_epoch, "assert_isolated": assert_isolated,
        "limit_id": "codex", "max_turn_seconds": max_turn_seconds,
        "assessment_peer_uid": proof["uid"], "assessment_binary_matches": binary_matches,
        "prepare_plan_cwd": stage_projection(proof["uid"]),
    }
