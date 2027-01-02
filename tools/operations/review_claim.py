"""Prepare private inputs for one claim. Never write grants or issue approvals."""

import argparse
import json
from pathlib import Path
from types import SimpleNamespace

from uif.engine import require
from uif.ops_adapters import ReadGrants, _read
from uif.ops_applicability import CANCELLATION, ORDINARY, inputs
from uif.ops_bundle import MAX_MANIFEST, parse_manifest, verify
from uif.ops_connector import _read as read_bytes
from uif.ops_connector import dependency_digest
from uif.ops_continuity import SCOPES, identifier, receipt_sha256
from uif.ops_core import Core
from uif.ops_runtime import options, remote_options


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=identifier)
    parser.add_argument("--original", nargs=3, metavar=("ISSUE", "OPERATION", "SEQ"))
    parser.add_argument("--export-cancellation", type=Path,
                        help="Read a frozen journal and emit private operations-cancellation.json")
    args = parser.parse_args()
    home = Path.home()
    root = home / ".config/uif"
    revision = (home / ".local/lib/uif/current").resolve(strict=True).name
    grants = ReadGrants(root, revision, {})
    config = grants._config()
    target = config["acceptance"]["target"]
    require(grants._target(target) == target and target["revision"] == revision)
    rows = json.loads(_read(root, "operations-acceptance.json"))
    (row,) = (r for r in rows if r["id"] == args.receipt)
    name = row["criterion"]
    require(name in SCOPES and row["verdict"] == "passed")
    require(all(row[k] == target[k] for k in ("repository", "branch")))
    require(bool(args.original) == (name == CANCELLATION))
    subject = None
    if args.original:
        issue, operation, seq = args.original
        subject = {"issue": issue, "operation": operation, "seq": int(seq)}
    local = options(root / "operations.json", revision)
    bundle = home / ".local/lib/uif-operations" / revision
    verify(bundle, revision, local["manifest"])
    files = parse_manifest(
        read_bytes(bundle / "manifest.json", MAX_MANIFEST), revision, local["manifest"]
    )
    profile = None
    if name == ORDINARY:
        port, remote = remote_options(
            root / "operations-remote.json", revision, local["port"]
        )
        profile = local, port, remote, json.loads(_read(root, "mcp-connector.json"))
    reader = SimpleNamespace(
        journal=home / ".local/state/uif/state.db", sources=grants, revision=revision
    )
    if args.export_cancellation:
        require(name == CANCELLATION)
        reader.journal = args.export_cancellation.resolve(strict=True)
    reader._read = lambda sql, params: Core._read(reader, sql, params)
    facts = inputs(name, reader, subject, profile, dependency_digest(files))
    draft = {
        "decision": {
            "receipt_sha256": receipt_sha256(row),
            "fingerprint": receipt_sha256(facts),
        }
    }
    if subject:
        draft["subject"] = subject
    require(grants._config() == config and grants._target(target) == target)
    if args.export_cancellation:
        entry = config["acceptance"]["continuity"][name]
        require(entry["subject"] == subject)
        require(all(entry["decision"][k] == v for k, v in draft["decision"].items()))
        print(json.dumps(facts["original"]))
    else:
        print(json.dumps({name: draft}, sort_keys=True))


if __name__ == "__main__":
    main()
