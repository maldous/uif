"""Owner-side inverse for an exhausted failed start. Never resume a stopped unit."""
from contextlib import closing
from pathlib import Path
import json
import subprocess

from .engine import Journal, digest, require
from .ops_bundle import verify
from .paired import encode, enrollment, pins, store
from .rollout import release_pointer, replace_link, verify_artifacts
from .service import CONFIG, ROOT, configuration, enrollment as bind, exclusive, read
from .writer_handover import _journal_custody


def manager(*args):
    return subprocess.check_output(["/usr/bin/systemctl", "--user", *args], timeout=10, text=True).strip()


def failed():
    state = manager("show", "uif.service", "--all", "-p",
                    "ActiveState,SubState,MainPID,ControlPID,Job,Result,NeedDaemonReload")
    return dict(line.split("=", 1) for line in state.splitlines()) == dict(
        ActiveState="failed", SubState="failed", MainPID="0", ControlPID="0", Job="",
        Result="start-limit-hit", NeedDaemonReload="no")


def restore():
    """Only a pending, unpublished service proof can be reversed by this owner."""
    if not failed():
        return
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
        if current == old["commit"]:
            require(marker.exists())
        if marker.exists():
            require(json.loads(read(marker)) == proof)
        require(failed() and enrollment(journal, old) == approval and _journal_custody(journal) == owner)
        store(marker, encode(proof))
        pins(CONFIG, new, old, receipt["manifest"], receipt["previous_manifest"],
             home / ".local/share/uif" / ("operations-source-" + old["commit"]))
        require(failed() and enrollment(journal, old) == approval)
        if current != old["commit"]:
            replace_link(core, "current", old["commit"])
        if op.get("reverted") != proof["receipt"]:
            journal.event(op, stage="rollout", outcome="reverted", receipt=proof["receipt"])
            op["reverted"] = proof["receipt"]
            journal.save(op)
        # Let systemd enforce its existing start limit. Clearing failure
        # first would create an ambiguous inactive state after a crash.
        require(failed() and enrollment(journal, old) == approval and _journal_custody(journal) == owner)
        require(json.loads(read(marker)) == proof and release_pointer(core, "current") == old["commit"])
        manager("start", "--no-block", "uif.service")
