"""Owner-side inverse for an exhausted failed start. Never resume a stopped unit."""
from contextlib import closing
from pathlib import Path
import json
import os
import re
import subprocess
import time

from .engine import Journal, digest, require
from .ops_bundle import verify
from .paired import encode, enrollment, pins, store
from .rollout import release_pointer, replace_link, verify_artifacts
from .service import CONFIG, ROOT, configuration, enrollment as bind, exclusive, read
from .writer_handover import _journal_custody


def manager(*args):
    return subprocess.check_output(["/usr/bin/systemctl", "--user", *args], timeout=10, text=True).strip()


def _limit_record(unit, invocation, change):
    """Some managers keep the last process result after refusing a restart."""
    if not re.fullmatch("[0-9a-f]{32}", invocation) or change <= 0:
        return False
    output = subprocess.check_output(
        ["/usr/bin/journalctl", "--user", "--boot=0", "--no-pager", "--output=json",
         "--lines=8", "USER_UNIT=" + unit, "USER_INVOCATION_ID=" + invocation,
         "_UID=" + str(os.getuid()), "_SYSTEMD_USER_UNIT=init.scope", "_COMM=systemd"],
        timeout=5, text=True,
    )
    expected = {
        "_UID": str(os.getuid()), "_SYSTEMD_USER_UNIT": "init.scope", "_COMM": "systemd",
        "_SYSTEMD_UNIT": f"user@{os.getuid()}.service", "_TRANSPORT": "journal",
        "USER_INVOCATION_ID": invocation, "USER_UNIT": unit,
        "MESSAGE": unit + ": Start request repeated too quickly.",
    }
    for line in output.splitlines():
        row = json.loads(line)
        if (all(row.get(k) == v for k, v in expected.items())
                and abs(int(row["__MONOTONIC_TIMESTAMP"]) - change) <= 1_000_000):
            return True
    return False


def _state():
    return manager("show", "uif.service", "--all", "-p",
                    "ActiveState,SubState,MainPID,ControlPID,Job,Result,NeedDaemonReload")


def failed():
    state = _state()
    fields = dict(line.split("=", 1) for line in state.splitlines())
    result = fields.pop("Result", None)
    if fields != dict(ActiveState="failed", SubState="failed", MainPID="0", ControlPID="0",
                      Job="", NeedDaemonReload="no"):
        return False
    if result == "start-limit-hit":
        return True
    if result not in ("exit-code", "signal", "core-dump", "timeout", "protocol", "resources"):
        return False
    change = failure_identity()["change"]
    invocation = manager("show", "uif.service", "-p", "InvocationID", "--value")
    return (_limit_record("uif.service", invocation, change)
            and failure_identity()["change"] == change
            and manager("show", "uif.service", "-p", "InvocationID", "--value") == invocation
            and _state() == state)


def failure_identity():
    """Bind retries to one failed manager transition, including failures before Python starts."""
    change = int(manager("show", "uif.service", "-p", "StateChangeTimestampMonotonic", "--value"))
    require(change > 0)
    return dict(boot=Path("/proc/sys/kernel/random/boot_id").read_text().strip(), change=change)


def _same_failure(original):
    # A second start can also exhaust its limit while we consult the journal.
    return failure_identity() == original and failed() and failure_identity() == original


def eligible(failure):
    # The approved, unchanged unit has a 300-second start limit. The owner
    # timer rechecks eligibility every minute, never resets systemd counters.
    return time.monotonic() > failure["change"] / 1_000_000 + 300


def restore():
    """Only a pending, unpublished service proof can be reversed by this owner."""
    if not failed():
        return
    failure = failure_identity()
    exclusive()
    config, _ = configuration()
    bind(config)
    home = Path.home()
    core = home / ".local/lib/uif"
    bundle = home / ".local/lib/uif-operations"
    with closing(Journal(ROOT, config)) as journal:
        owner = _journal_custody(journal)
        op, = [item for item in journal.active() if item.get("rollout", {}).get("automatic")]
        receipt = op["rollout"]
        old, new = receipt["previous"], receipt["desired"]
        require(op["stage"] == "destination" and not op.get("proof") and not op.get("stopped")
                and receipt["generation"] == op["owner"] == journal.generation
                and receipt["operation"] == op["op"] == op["target"]["operation_id"]
                and new["commit"] == op["merged"]["merge_sha"]
                and new["tree"] == op["target"]["candidate_tree"] == op["merged"]["tree"]
                and old["commit"] == receipt["forward_from"])
        approval = enrollment(journal, old)
        require(approval["recover_failed_start"] is True)
        require(release_pointer(core, "previous") == old["commit"])
        current = release_pointer(core, "current")
        require(current in (old["commit"], new["commit"]))
        for release, pin in ((new, receipt["manifest"]), (old, receipt["previous_manifest"])):
            verify_artifacts(core, release)
            verify(bundle / release["commit"], release["commit"], pin)
        marker = CONFIG / "paired-inverse.json"
        proof = dict(receipt=digest(receipt))
        if "inverse_failure" in op:
            if op["inverse_failure"] != failure:
                return
        else:
            require(current == new["commit"] and not marker.exists())
            require(_same_failure(failure))
            op["inverse_failure"] = failure
            journal.save(op)
        if current == old["commit"]:
            require(marker.exists())
        if marker.exists():
            require(json.loads(read(marker)) == proof)
        require(_same_failure(failure) and enrollment(journal, old) == approval and _journal_custody(journal) == owner)
        store(marker, encode(proof))
        pins(CONFIG, new, old, receipt["manifest"], receipt["previous_manifest"],
             home / ".local/share/uif" / ("operations-source-" + old["commit"]))
        require(_same_failure(failure) and enrollment(journal, old) == approval)
        if current != old["commit"]:
            replace_link(core, "current", old["commit"])
        if op.get("reverted") != proof["receipt"]:
            journal.event(op, stage="rollout", outcome="reverted", receipt=proof["receipt"])
            op["reverted"] = proof["receipt"]
            journal.save(op)
        # Let systemd enforce its existing start limit. Clearing failure
        # first would create an ambiguous inactive state after a crash.
        require(_same_failure(failure) and enrollment(journal, old) == approval and _journal_custody(journal) == owner)
        require(json.loads(read(marker)) == proof and release_pointer(core, "current") == old["commit"])
        if eligible(failure) and _same_failure(failure):
            # A changed failure identity, a successful invocation or an
            # intentional stop all terminate this single restart authority.
            manager("start", "--no-block", "uif.service")
