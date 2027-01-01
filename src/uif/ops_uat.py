"""Project current acceptance from verified receipts and a live target binding."""

import re
from collections.abc import Callable, Collection, Mapping
from datetime import UTC, datetime

from . import ops_continuity
from .ops_continuity import identifier as _identifier
from .ops_continuity import instant as _instant
from .ops_git import git_revision
from .ops_gitlinks import evidence_link, repository_name

_DIGEST = re.compile(r"(?:sha256:)?[0-9a-f]{64}")
_BRANCH = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]{0,254}")


def _binding(value: object) -> dict:
    if not isinstance(value, Mapping):
        raise TypeError("Invalid acceptance target")
    digest = value.get("artifact")
    if not isinstance(digest, str) or not _DIGEST.fullmatch(digest):
        raise ValueError("Acceptance artifact digest is missing")
    branch = value.get("branch")
    if (not isinstance(branch, str) or not _BRANCH.fullmatch(branch) or ".." in branch
            or any(not part or part.startswith(".") or part.endswith((".lock", ".")) for part in branch.split("/"))):
        raise ValueError("Acceptance branch is invalid")
    return {
        "repository": repository_name(value.get("repository")),
        "branch": branch,
        "revision": git_revision(value.get("revision")),
        "artifact": digest,
        "deployment": _identifier(value.get("deployment")),
    }


# Only claims independent of the listener, live state and operator authority.
_DURABLE = {
    "D27": "offline-qualification",
    "morgan-canceled-issue-readback": "original-cancellation",
}


def _review(row, decision, observed, now):
    """Match a separate owner decision to the unchanged original receipt."""
    if not isinstance(decision, Mapping) or decision.keys() != {
        "scope", "receipt_sha256", "owner", "reference", "reason", "reviewed_at", "expires_at",
    }:
        return None
    if decision["scope"] != _DURABLE[row["criterion"]] or row["verdict"] != "passed":
        return None
    reason = decision["reason"]
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 1024:
        return None
    if decision["receipt_sha256"] != ops_continuity.receipt_sha256(row):
        return None
    reviewed = _instant(decision["reviewed_at"])
    until = _instant(decision["expires_at"])
    if not observed <= reviewed <= now < until:
        return None
    return {
        "scope": decision["scope"], "original_deployment": row["deployment"],
        "owner": _identifier(decision["owner"]), "reference": _identifier(decision["reference"]),
        "reviewed_at": reviewed.isoformat(), "expires_at": until.isoformat(),
    }


def _candidate(row, criterion, hosts):
    observed = _instant(row.get("observed_at"))
    expiry = row.get("expires_at")
    expires = _instant(expiry) if expiry is not None else None
    verdict = row.get("verdict")
    if verdict not in ("passed", "failed") or (expires is not None and expires <= observed):
        raise ValueError("Invalid acceptance verdict or validity interval")
    return (
        observed,
        expires,
        row,
        {
            "criterion": criterion, "receipt": _identifier(row.get("id")),
            "state": verdict,
            "observed_at": observed.isoformat(), "expires_at": expires.isoformat() if expires else None,
            "url": evidence_link(row.get("url"), hosts),
        },
    )


class AcceptanceSource:
    """Evaluate only reviewed criteria and receipts supplied by their existing owner."""

    def __init__(
        self,
        *,
        current: Callable[[], Mapping | None],
        receipts: Callable[[], Collection[Mapping]],
        required: Collection[str],
        reuse: Mapping | None = None,
        continuity: Callable[[dict], Mapping] | None = None,
        link_hosts: Collection[str] = (),
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        if isinstance(required, str) or not 1 <= len(required) <= 32:
            raise ValueError("Configure a bounded, nonempty acceptance checklist")
        self._required = tuple(sorted({_identifier(item) for item in required}))
        self._continuity = continuity
        self._reuse = {} if reuse is None or continuity is not None else reuse
        self._current = current
        self._receipts = receipts
        self._hosts = frozenset(link_hosts)
        self._now = now

    def get_acceptance(self) -> dict:
        try:
            target = _binding(self._current())
            if not isinstance(self._reuse, Mapping) or not self._reuse.keys() <= _DURABLE.keys():
                raise ValueError("Unsupported acceptance reuse scope")
            rows = self._receipts()
            if not isinstance(rows, Collection) or isinstance(rows, (str, bytes, Mapping)) or len(rows) > 200:
                raise ValueError("Expected a bounded acceptance receipt collection")
            candidates = {criterion: [] for criterion in self._required}
            scoped = ops_continuity.SCOPES if self._continuity is not None else {}
            stale = set()
            invalid = set()
            for row in rows:
                if not isinstance(row, Mapping):
                    raise TypeError("Invalid acceptance receipt")
                criterion = _identifier(row.get("criterion"))
                if criterion not in candidates:
                    continue
                try:
                    binding = _binding(row)
                    if binding != target:
                        stale.add(criterion)
                        if criterion in scoped:
                            if any(binding[k] != target[k] for k in ("repository", "branch")):
                                continue
                        elif criterion not in self._reuse or dict(binding, deployment=target["deployment"]) != target:
                            continue
                    candidates[criterion].append(_candidate(row, criterion, self._hosts))
                except (ValueError, TypeError, OverflowError):
                    if criterion not in scoped:
                        raise
                    # A malformed row must not expose an older pass.
                    invalid.add(criterion)
            if scoped:
                decisions = ops_continuity.snapshot(self._continuity, target)
            newest_target = self._current()
            if newest_target is None or _binding(newest_target) != target:
                return {"state": "invalidated", "accepted": False, **target, "items": []}
            now = self._now()
        except (ValueError, TypeError, OverflowError, OSError, LookupError, RuntimeError):
            return {"state": "unavailable", "accepted": False, "items": []}

        items = []
        for criterion, evidence in candidates.items():
            if criterion in invalid:
                items.append({"criterion": criterion, "state": "invalidated", "cause": "receipt_invalid"})
                continue
            if not evidence:
                items.append({"criterion": criterion, "state": "invalidated" if criterion in stale else "missing"})
                continue
            most_recent = max(entry[0] for entry in evidence)
            latest = [entry for entry in evidence if entry[0] == most_recent]
            _, expires, row, item = latest[0]
            if any(candidate != latest[0] for candidate in latest[1:]):
                items.append({"criterion": criterion, "state": "conflicting"})
                continue
            if most_recent > now or (expires is not None and now >= expires):
                item["state"] = "stale"
            elif criterion in scoped and item["state"] == "passed":
                item.update(ops_continuity.assess(row, most_recent, now, decisions.get(criterion)))
            elif criterion not in scoped and row["deployment"] != target["deployment"] and item["state"] == "passed":
                try:
                    review = _review(row, self._reuse[criterion], most_recent, now)
                except (ValueError, TypeError, OverflowError):
                    review = None
                if review is None:
                    item["state"] = "invalidated"
                else:
                    item["reuse"] = review
            items.append(item)
        states = {item["state"] for item in items}
        state = next(
            candidate for candidate in ("conflicting", "failed", "stale", "invalidated", "missing", "passed")
            if candidate in states
        )
        return {"state": state, "accepted": state == "passed", **target, "items": items}
