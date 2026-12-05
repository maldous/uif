"""Exclude one inherited historical citation from the next UIF-1374 assessment."""

from functools import wraps
from hashlib import sha256

from .stokowski_trial_unknown_recovery import ISSUE_ID, SCOPE_SHA256

_STALE = {"identifier": "UIF-1359", "comment_id": "293dce2e-29d7-4fcc-9b80-ffca7583fbc8"}
_ORIGINS = (
    ("5bba6b8a-80e0-4616-b331-4ffbac24afe4", "1b7ad771cc481fa0211f797c2448563e2356305db1edf3d1636600b6b8222907"),
    ("7012be30-59c0-4072-9616-b1a0e6c8bfca", "b6636ac05fbcea736ebff559d68fde5dcad11a996005f1e5ea7067516dfb265c"),
)


def install_trial_dependency_correction(orchestrator, publication, run):
    """Keep the ordinary dependency reader and every original gate intact."""
    if run != 10:
        return
    from stokowski.tracking import parse_latest_tracking

    core = orchestrator.Orchestrator
    native = core._prior_dependency_sources

    @wraps(native)
    def prior(owner, issue, comments):
        sources = native(owner, issue, comments)
        if (
            owner.project_name != "UIF" or issue.id != ISSUE_ID or publication.scope(issue) != SCOPE_SHA256
            or owner._issue_state_runs.get(issue.id) != run or issue.blocked_by
            or sources.count(_STALE) != 1
        ):
            return sources
        tracking = parse_latest_tracking(comments) or {}
        if (tracking.get("type"), tracking.get("state"), tracking.get("run")) != ("state", "assess", run):
            return sources
        for identifier, digest in _ORIGINS:
            rows = [row.get("body") for row in comments if row.get("id") == identifier]
            if len(rows) != 1 or not isinstance(rows[0], str) or sha256(rows[0].encode()).hexdigest() != digest:
                return sources
        return [source for source in sources if source != _STALE]

    core._prior_dependency_sources = prior
