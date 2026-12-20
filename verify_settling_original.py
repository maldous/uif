"""Read-only guard for preserving UIF-1358 across a protected cutover.

This program has no transport, service, database-write, or subprocess calls.
The cutover owner supplies a captured dashboard state before stopping the
predecessor, then supplies another captured state and the first report after
stopping it.  A matching report proves only the retained author effects and
pending review state survived; it is deliberately not a review, settlement,
or restart action.
"""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import stat
from typing import Any


UIF_1358 = "UIF-1358"
RESULT = "10b972637e872ba2e3a141f698120e9ffdf2d414b056eae23d6dce26709825f2"
RESULT_SHA256 = "f917145ac644688670de0f7eb49c4012f7fde8e8af95306fb6b20f0f6e2c33cb"
COMPLETION_SHA256 = "3df954f73bc70b694b23c8ce48ef73fe6080815d067e1894b3a2c1ae665b33ed"
CLAIM = "529ac9f75a9b1a6aacb8e341685a9c88f07725a998cb2308f4b840de98b9414e"
REVIEW_ORIGINAL = "bad0ef752bd26c887b736f11bea6f9452e110a9b6f7dd3cde4b8196b24152b35"
SLOT = "47f8c106a4a0fbf074afbb8b74682dc3ef85aa4b30ee6eeae59102ea55c7ccbe"

DEFAULT_CHECKPOINT = Path(
    "/home/user/src/bugfix/uif-1348-paired-quota-92b61e46/live-checkpoint-facts.json"
)
DEFAULT_WORKSPACE = Path("/var/lib/uif-stokowski/native-core-workspaces/uif")
DEFAULT_POOL_DB = Path("/var/lib/uif-stokowski/runtime/pool/state.sqlite")
DEFAULT_RECORD_ROOT = Path("/var/lib/uif-stokowski/runtime/ordinary-review/records")
DEFAULT_SLOT_ROOT = Path("/var/lib/uif-stokowski/runtime/ordinary-review")
DEFAULT_ROLE_ROOT = Path("/var/lib/uif-role-attempts/review")


def _fail(message: str) -> None:
    raise AssertionError(message)


def _sha(raw: bytes) -> str:
    return sha256(raw).hexdigest()


def _regular(path: Path, expected: str | None = None) -> bytes:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        _fail(f"not immutable regular file: {path}")
    raw = path.read_bytes()
    if expected is not None and _sha(raw) != expected:
        _fail(f"digest differs: {path}")
    return raw


def _json(path: Path) -> dict[str, Any]:
    value = json.loads(_regular(path))
    if type(value) is not dict:
        _fail(f"JSON object required: {path}")
    return value


def _effect_paths(checkpoint: dict[str, Any], workspace: Path) -> dict[str, str]:
    """Return the complete immutable author/admission effect map.

    Names are derived only from the retained checkpoint.  This avoids a broad
    directory scan and proves no pre-cutover author artifact is silently lost.
    """
    observed: dict[str, str] = {}
    for field in ("author_results", "admissions"):
        rows = checkpoint.get(field)
        if type(rows) is not list:
            _fail(f"checkpoint {field} missing")
        for row in rows:
            if type(row) is not dict or not all(type(row.get(key)) is str for key in
                                              ("issue", "claim_request_id", "native_original_id")):
                _fail(f"invalid checkpoint {field} row")
            root = workspace / row["issue"] / ".git" / "uif-original-effects"
            if not root.is_dir() or root.is_symlink():
                _fail(f"effect root unavailable: {root}")
            names = {row["claim_request_id"] + ".ordinary-start"}
            if field == "author_results":
                names |= {
                    row["claim_request_id"] + ".ordinary-completion-signal",
                    row["native_original_id"] + ".codex-intent",
                    row["native_original_id"] + ".codex-result",
                }
            actual = {item.name for item in root.iterdir()}
            if actual != names:
                _fail(f"unexpected retained effects for {row['issue']}")
            for name in names:
                observed[str(root / name)] = _sha(_regular(root / name))
    return dict(sorted(observed.items()))


def _uif_1358_effects(workspace: Path) -> None:
    root = workspace / UIF_1358 / ".git" / "uif-original-effects"
    result = root / (RESULT + ".codex-result")
    completion = root / (CLAIM + ".ordinary-completion-signal")
    _regular(result, RESULT_SHA256)
    _regular(completion, COMPLETION_SHA256)
    # A decision is an authenticated reviewer effect, never inferred from an
    # author terminal.  Its absence is therefore required while review pending.
    if (root / (REVIEW_ORIGINAL + ".reviewer-authored-decision")).exists():
        _fail("reviewer decision exists while UIF-1358 is review-pending")


def _dashboard_state(state: dict[str, Any], checkpoint: dict[str, Any]) -> None:
    projects = state.get("projects")
    running = state.get("running")
    pool = state.get("pool")
    if type(projects) is not list or type(running) is not list or type(pool) is not dict:
        _fail("dashboard state shape differs")
    paused = {item.get("name"): item.get("paused") for item in projects if type(item) is dict}
    if paused.get("UIF") is not True or paused.get("OffMenu") is not True:
        _fail("UIF and OffMenu must be paused before predecessor stop")
    if pool.get("global_running") != 1:
        _fail("exactly one dashboard global seat must remain settling")
    expected = {row["issue"]: row for row in checkpoint.get("author_results", [])
                if type(row) is dict and type(row.get("issue")) is str}
    if len(expected) != 4 or UIF_1358 not in expected:
        _fail("expected exactly four retained author results including UIF-1358")
    current = {row.get("issue_identifier"): row for row in running if type(row) is dict}
    if set(current) != set(expected):
        _fail("dashboard running set differs from retained author results")
    for issue, original in expected.items():
        row = current[issue]
        if (row.get("issue_id"), row.get("status"), row.get("turn_count")) != (
            original.get("issue_id"), "settling", 0
        ):
            _fail(f"dashboard settlement differs for {issue}")


def _no_reviewer_effects(pool_db: Path, record_root: Path, slot_root: Path, role_root: Path) -> None:
    """Verify pending review has no durable Pool admission, prepare, or run."""
    if not pool_db.is_file() or pool_db.is_symlink():
        _fail("Pool database unavailable")
    connection = sqlite3.connect(f"file:{pool_db}?mode=ro", uri=True)
    try:
        active = connection.execute(
            "SELECT id FROM leases WHERE status IN ('running', 'cancel_requested', 'uncertain')"
        ).fetchall()
    finally:
        connection.close()
    if active:
        _fail("review Pool has an active lease")
    if (record_root / (REVIEW_ORIGINAL + ".json")).exists():
        _fail("review Pool prepared record exists")
    # The slot is a sealed failed launch projection, not an admitted Pool row.
    slot = slot_root / SLOT
    if not slot.is_dir() or slot.is_symlink():
        _fail("sealed failed review slot differs")
    if (role_root / SLOT).exists():
        _fail("reviewer role attempt exists")


def inspect(args: argparse.Namespace) -> dict[str, Any]:
    checkpoint = _json(args.checkpoint)
    if args.prior_observation is None:
        if args.state is None:
            _fail("a captured dashboard state is required before predecessor stop")
        _dashboard_state(_json(args.state), checkpoint)
    effects = _effect_paths(checkpoint, args.workspace)
    _uif_1358_effects(args.workspace)
    _no_reviewer_effects(args.pool_db, args.record_root, args.slot_root, args.role_root)
    observed = {
        "schema": "uif.uif1358-settling-cutover-observation/1",
        "author_effects": effects,
        "completion_sha256": COMPLETION_SHA256,
        "result_sha256": RESULT_SHA256,
        "review_original": REVIEW_ORIGINAL,
        "review_pending": True,
        "pool_active_leases": 0,
    }
    if args.prior_observation is not None:
        prior = _json(args.prior_observation)
        keys = ("schema", "author_effects", "completion_sha256", "result_sha256",
                "review_original", "review_pending", "pool_active_leases")
        if {key: prior.get(key) for key in keys} != {key: observed[key] for key in keys}:
            _fail("retained author effects or pending-review state changed after predecessor stop")
        observed["post_stop_matches_pre_stop"] = True
    return observed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("state", type=Path, nargs="?",
                        help="captured dashboard state JSON; required before stop and never fetched here")
    parser.add_argument("--checkpoint", type=Path, default=DEFAULT_CHECKPOINT)
    parser.add_argument("--workspace", type=Path, default=DEFAULT_WORKSPACE)
    parser.add_argument("--pool-db", type=Path, default=DEFAULT_POOL_DB)
    parser.add_argument("--record-root", type=Path, default=DEFAULT_RECORD_ROOT)
    parser.add_argument("--slot-root", type=Path, default=DEFAULT_SLOT_ROOT)
    parser.add_argument("--role-root", type=Path, default=DEFAULT_ROLE_ROOT)
    parser.add_argument("--prior-observation", type=Path,
                        help="previous JSON emitted by this program before predecessor stop")
    args = parser.parse_args()
    print(json.dumps(inspect(args), sort_keys=True, separators=(",", ":")))


if __name__ == "__main__":
    main()
