"""Fail-open, redacted observation of an already-decided Native scan branch."""
from hashlib import sha256
import json
import re
_UUID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$")
_SHA = re.compile(r"[0-9a-f]{64}$")
_CHECKS = frozenset({"project", "native_unavailable", "core_ineligible", "reservation", "stage", "wrapper"})


def _correlation(issue_id, attempt_id):
    issue = issue_id if type(issue_id) is str and _UUID.fullmatch(issue_id) else None
    attempt = attempt_id if type(attempt_id) is str and _SHA.fullmatch(attempt_id) else None
    if issue is None and attempt is None:
        return None
    return sha256(json.dumps({"issue": issue, "attempt": attempt}, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def record_skip(record, issue, *, attempt_id=None, check_id, started):
    """Emit only an existing wrapper result; failure never affects admission."""
    try:
        if check_id not in _CHECKS:
            check_id = "wrapper"
        record("native", "intake", "observed", "scan_" + check_id, started,
               operation=_correlation(getattr(issue, "id", None), attempt_id))
    except Exception:
        pass
