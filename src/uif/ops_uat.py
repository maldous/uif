"""Project current acceptance from verified receipts and a live target binding."""

import re
from collections.abc import Callable, Collection, Mapping
from datetime import UTC, datetime

from .ops_git import git_revision
from .ops_gitlinks import evidence_link, repository_name

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")
_DIGEST = re.compile(r"(?:sha256:)?[0-9a-f]{64}")
_BRANCH = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]{0,254}")


def _instant(value: object) -> datetime:
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError("Expected an evidence timestamp")
    timestamp = datetime.fromisoformat(value)
    if timestamp.tzinfo is None:
        raise ValueError("Evidence timestamp has no time zone")
    return timestamp.astimezone(UTC)


def _identifier(value: object) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError("Invalid acceptance evidence identity")
    return value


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


class AcceptanceSource:
    """Evaluate only reviewed criteria and receipts supplied by their existing owner."""

    def __init__(
        self,
        *,
        current: Callable[[], Mapping | None],
        receipts: Callable[[], Collection[Mapping]],
        required: Collection[str],
        link_hosts: Collection[str] = (),
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        if isinstance(required, str) or not 1 <= len(required) <= 32:
            raise ValueError("Configure a bounded, nonempty acceptance checklist")
        self._required = tuple(sorted({_identifier(item) for item in required}))
        self._current = current
        self._receipts = receipts
        self._hosts = frozenset(link_hosts)
        self._now = now

    def get_acceptance(self) -> dict:
        target = self._current()
        if target is None:
            return {"state": "unavailable", "accepted": False, "items": []}
        try:
            target = _binding(target)
            rows = self._receipts()
            if not isinstance(rows, Collection) or len(rows) > 200:
                raise ValueError("Expected a bounded acceptance receipt collection")
            candidates = {criterion: [] for criterion in self._required}
            stale = set()
            for row in rows:
                if not isinstance(row, Mapping):
                    raise TypeError("Invalid acceptance receipt")
                criterion = _identifier(row.get("criterion"))
                if criterion not in candidates:
                    continue
                if _binding(row) != target:
                    stale.add(criterion)
                    continue
                observed = _instant(row.get("observed_at"))
                expiry = row.get("expires_at")
                expires = _instant(expiry) if expiry is not None else None
                verdict = row.get("verdict")
                if verdict not in ("passed", "failed") or (expires is not None and expires <= observed):
                    raise ValueError("Invalid acceptance verdict or validity interval")
                candidates[criterion].append((
                    observed,
                    expires,
                    {
                        "criterion": criterion, "receipt": _identifier(row.get("id")),
                        "state": verdict,
                        "observed_at": observed.isoformat(), "expires_at": expires.isoformat() if expires else None,
                        "url": evidence_link(row.get("url"), self._hosts),
                    },
                ))
            newest_target = self._current()
            if newest_target is None or _binding(newest_target) != target:
                return {"state": "invalidated", "accepted": False, **target, "items": []}
            now = self._now()
        except (ValueError, TypeError):
            return {"state": "unavailable", "accepted": False, "items": []}

        items = []
        for criterion, evidence in candidates.items():
            if not evidence:
                items.append({"criterion": criterion, "state": "invalidated" if criterion in stale else "missing"})
                continue
            most_recent = max(observed for observed, _, _ in evidence)
            latest = [(expires, item) for observed, expires, item in evidence if observed == most_recent]
            expires, item = latest[0]
            if any(candidate != latest[0] for candidate in latest[1:]):
                items.append({"criterion": criterion, "state": "conflicting"})
                continue
            if most_recent > now or (expires is not None and now >= expires):
                item["state"] = "stale"
            items.append(item)
        states = {item["state"] for item in items}
        state = next(
            candidate for candidate in ("conflicting", "failed", "stale", "invalidated", "missing", "passed")
            if candidate in states
        )
        return {"state": state, "accepted": state == "passed", **target, "items": items}
