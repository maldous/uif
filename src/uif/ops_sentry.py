"""Read-only, project-bound Sentry observations for UIF Operations."""

import http.client
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from threading import BoundedSemaphore, Lock
from urllib.parse import urlencode
from uuid import UUID

_HOSTS = {"sentry.io", "us.sentry.io", "de.sentry.io"}
_ID = re.compile(r"[1-9][0-9]{0,19}")
_CURSOR = re.compile(r"-?[0-9]{1,20}:[0-9]{1,20}:[01]")
_TOKEN = re.compile(r"[A-Za-z0-9_.~+/=-]{20,512}")
_EVENT = re.compile(r"[a-f0-9]{32}")
_CORRELATION = re.compile(r"[a-f0-9]{16}")
_COMMIT = re.compile(r"[a-f0-9]{40}")
_RELEASE = re.compile(r"[a-f0-9]{40}|v?[0-9]{1,6}(\.[0-9]{1,6}){1,3}")
_ENVIRONMENTS = {"production", "staging", "preview", "development", "test", "qa"}
_LEVELS = {"fatal", "error", "warning", "info", "debug"}
_STATES = {"resolved", "unresolved", "ignored", "archived"}
_PERIODS = {"24h", "7d", "14d", "30d"}
_VIEWS = {"issues", "events", "releases", "regressions", "alerts"}
_OUTCOMES = {
    "accepted",
    "filtered",
    "rate_limited",
    "invalid",
    "abuse",
    "client_discard",
    "cardinality_limited",
}
_MAX_PROJECTS = 50
_MAX_BODY = 2 * 1024 * 1024


class SentryUnavailable(RuntimeError):
    """Only code-owned evidence states can cross the Operations boundary."""


class SentryRateLimited(SentryUnavailable):
    def __init__(self, header, reset=None):
        super().__init__("rate_limited")
        self.delay = 60
        if isinstance(header, str) and len(header) <= 80:
            if re.fullmatch(r"[0-9]{1,15}", header):
                self.delay = max(int(header), self.delay)
            else:
                try:
                    date = parsedate_to_datetime(header)
                    self.delay = max(
                        (date - datetime.now(UTC)).total_seconds(), self.delay
                    )
                except (TypeError, ValueError, OverflowError):
                    pass
        if isinstance(reset, str) and re.fullmatch(r"[0-9]{1,15}", reset):
            self.delay = max(int(reset) - time.time(), self.delay)


def _match(pattern, value):
    return value if isinstance(value, str) and pattern.fullmatch(value) else None


def _id(value):
    if type(value) is int and 0 < value < 10**20:
        value = str(value)
    return _match(_ID, value)


def _uuid(value):
    if not isinstance(value, str) or len(value) != 36:
        raise ValueError("Expected a canonical Linear project UUID")
    if str(UUID(value)) != value:
        raise ValueError("Expected a canonical Linear project UUID")
    return value


def _enum(value, allowed):
    return value if isinstance(value, str) and value in allowed else None


def _stamp(value):
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        timestamp = datetime.fromisoformat(value)
        if timestamp.tzinfo is not None:
            return timestamp.astimezone(UTC).isoformat()
    except (ValueError, OverflowError):
        pass
    return None


def _count(value):
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,19}", value):
        value = int(value)
    return value if type(value) is int and 0 <= value < 2**63 else None


def _rows(value, limit):
    if (
        not isinstance(value, list)
        or len(value) > limit
        or not all(isinstance(row, dict) for row in value)
    ):
        raise SentryUnavailable("unexpected_response")
    return value


def normalize_project_map(config):
    """Map immutable Linear UUIDs to owner-authorized immutable Sentry IDs."""
    if not isinstance(config, dict) or len(config) > _MAX_PROJECTS:
        raise ValueError("Invalid Sentry project grant")
    projects = {}
    seen = set()
    for project, components in config.items():
        project = _uuid(project)
        if (
            not isinstance(components, list)
            or not 1 <= len(components) <= _MAX_PROJECTS
            or any(not _match(_ID, component) for component in components)
        ):
            raise ValueError("Invalid Sentry component grant")
        if len(components) != len(set(components)) or seen.intersection(components):
            raise ValueError("Sentry component bound more than once")
        seen.update(components)
        projects[project] = tuple(sorted(components))
    if len(seen) > _MAX_PROJECTS:
        raise ValueError("Too many Sentry components in one observation grant")
    return projects


def _request(host, path, token):
    if not _match(_TOKEN, token):
        raise SentryUnavailable("credential_unavailable")
    conn = http.client.HTTPSConnection(host, timeout=3)
    try:
        conn.request(
            "GET",
            path,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        )
        with conn.getresponse() as response:
            if response.status != 200:
                if response.status == 429:
                    raise SentryRateLimited(
                        response.getheader("Retry-After"),
                        response.getheader("X-Sentry-Rate-Limit-Reset"),
                    )
                reason = {
                    400: "query_unsupported",
                    401: "authentication_failed",
                    403: "permission_denied",
                    404: "resource_unavailable",
                    410: "resource_unavailable",
                }
                raise SentryUnavailable(
                    reason.get(response.status, "source_unavailable")
                )
            data = response.read(_MAX_BODY + 1)
            if len(data) > _MAX_BODY:
                raise SentryUnavailable("response_too_large")
            return json.loads(data), _next_cursor(response.getheader("Link", ""))
    except (http.client.HTTPException, OSError, ValueError, RecursionError):
        raise SentryUnavailable("source_unavailable") from None
    finally:
        conn.close()


def _next_cursor(link):
    if len(link) > 8192:
        raise SentryUnavailable("unexpected_pagination")
    for part in re.split(r",\s*(?=<)", link):
        attributes = dict(
            re.findall(r';\s*([A-Za-z]+)="([^"\s]+)"', part.partition(">")[2])
        )
        if attributes.get("rel") == "next" and attributes.get("results") == "true":
            cursor = _match(_CURSOR, attributes.get("cursor"))
            if cursor is None:
                raise SentryUnavailable("unexpected_pagination")
            return cursor
    return None


class SentryReadBudget:
    """Keep concurrent reads bounded and carry provider backoff across callers."""

    def __init__(self, *, transport=_request, clock=time.monotonic):
        self._transport = transport
        self._clock = clock
        self._slots = BoundedSemaphore(3)
        self._lock = Lock()
        self._resume = 0.0

    def request(self, host, path, token):
        if not self._slots.acquire(blocking=False):
            raise SentryUnavailable("read_budget_busy")
        try:
            with self._lock:
                if self._clock() < self._resume:
                    raise SentryUnavailable("rate_limited")
            return self._transport(host, path, token)
        except SentryRateLimited as exc:
            with self._lock:
                self._resume = max(self._resume, self._clock() + exc.delay)
            raise
        finally:
            self._slots.release()


class SentrySource:
    def __init__(
        self, config, token, *, request=_request, now=lambda: datetime.now(UTC)
    ):
        if not isinstance(config, dict) or set(config) != {
            "host",
            "organization_id",
            "projects",
        }:
            raise ValueError("Invalid Sentry observation grant")
        self.organization = _match(_ID, config["organization_id"])
        self.host = _enum(config["host"], _HOSTS)
        if not self.organization or not self.host:
            raise ValueError("Invalid Sentry organization grant")
        self.projects = normalize_project_map(config["projects"])
        self.token = token
        self.request = request
        self.now = now

    def _query(self, token, endpoint, args):
        path = f"/api/0/organizations/{self.organization}/{endpoint}/?{urlencode(args, doseq=True)}"
        return self.request(self.host, path, token)

    def _credential(self):
        try:
            return self.token()
        except (OSError, RuntimeError, ValueError):
            raise SentryUnavailable("credential_unavailable") from None

    def _alerts(self, token, components, limit, cursor=None):
        args = {"project": components, "type": "alert", "per_page": limit}
        if cursor is not None:
            args["cursor"] = cursor
        data, next_cursor = self._query(token, "workflows", args)
        items = []
        for row in _rows(data, limit):
            identity = _id(row.get("id"))
            if (
                _id(row.get("organizationId")) != self.organization
                or not identity
                or type(row.get("enabled")) is not bool
                or row.get("type") != "alert"
            ):
                raise SentryUnavailable("scope_or_schema_mismatch")
            items.append(
                {
                    "id": identity,
                    "enabled": row["enabled"],
                    # Shared workflows may include activity outside the selected project.
                    "last_triggered": None,
                }
            )
        return items, next_cursor

    def _outcomes(self, token, components):
        data, _ = self._query(
            token,
            "stats_v2",
            {
                "project": components,
                "groupBy": ["project", "outcome"],
                "field": "sum(quantity)",
                "category": "error",
                "statsPeriod": "24h",
            },
        )
        if not isinstance(data, dict):
            raise SentryUnavailable("unexpected_response")
        start, end = _stamp(data.get("start")), _stamp(data.get("end"))
        if start is None or end is None or start >= end:
            raise SentryUnavailable("unexpected_response")
        counts = {}
        for row in _rows(data.get("groups"), _MAX_PROJECTS * len(_OUTCOMES)):
            by, totals = row.get("by"), row.get("totals")
            if not isinstance(by, dict) or not isinstance(totals, dict):
                raise SentryUnavailable("unexpected_response")
            component = _id(by.get("project"))
            outcome = _enum(by.get("outcome"), _OUTCOMES)
            quantity = _count(totals.get("sum(quantity)"))
            if component not in components or outcome is None or quantity is None:
                raise SentryUnavailable("scope_or_schema_mismatch")
            project_counts = counts.setdefault(component, {})
            if outcome in project_counts:
                raise SentryUnavailable("unexpected_response")
            project_counts[outcome] = quantity
        return {"state": "observed", "start": start, "end": end}, counts

    def _component_inventory(self, token):
        results = set()
        seen = set()
        cursor = None
        for _ in range(2):
            args = {"per_page": 100, "collapse": ["latestDeploys", "unusedFeatures"]}
            if cursor is not None:
                args["cursor"] = cursor
            data, next_cursor = self._query(token, "projects", args)
            for row in _rows(data, 100):
                identity = _id(row.get("id"))
                if (
                    identity is None
                    or identity in seen
                    or type(row.get("hasAccess")) is not bool
                ):
                    raise SentryUnavailable("unexpected_response")
                seen.add(identity)
                if row["hasAccess"]:
                    results.add(identity)
            if next_cursor is None:
                return results, True
            if next_cursor == cursor:
                raise SentryUnavailable("unexpected_pagination")
            cursor = next_cursor
        return results, False

    def _latest_receipts(self, token, components):
        # The first row per component is its latest observed ingestion.
        # Busy projects may fill this bounded page. Absence stays unknown.
        data, _ = self._query(
            token,
            "events",
            {
                "project": components,
                "dataset": "errors",
                "statsPeriod": "30d",
                "field": ["project.id", "received"],
                "sort": "-received",
                "per_page": 50,
            },
        )
        if not isinstance(data, dict):
            raise SentryUnavailable("unexpected_response")
        latest = {}
        for item in _rows(data.get("data"), 50):
            project = _id(item.get("project.id"))
            stamp = _stamp(item.get("received"))
            if project not in components or not stamp:
                raise SentryUnavailable("unexpected_response")
            latest.setdefault(project, stamp)
        return latest

    def health(self):
        components = tuple(
            component for grant in self.projects.values() for component in grant
        )
        if not components:
            return {
                "state": "unavailable",
                "observed_at": self.now().isoformat(),
                "reason": "no_project_grants",
            }

        def observe(read):
            try:
                return read()
            except SentryUnavailable as exc:
                return {"state": "unavailable", "reason": str(exc)}

        token = self._credential()
        with ThreadPoolExecutor(max_workers=3) as executor:
            inventory = executor.submit(
                observe, lambda: self._component_inventory(token)
            )
            outcomes = executor.submit(
                observe, lambda: self._outcomes(token, components)
            )
            receipts = executor.submit(
                observe, lambda: self._latest_receipts(token, components)
            )
            alerts = executor.submit(
                observe, lambda: self._alerts(token, components, 50)
            )
        inventory, outcomes, alerts = (
            inventory.result(),
            outcomes.result(),
            alerts.result(),
        )
        if self._credential() != token:
            raise SentryUnavailable("credential_changed")
        latest = receipts.result()
        visible, complete = (
            inventory if isinstance(inventory, tuple) else (set(), False)
        )
        outcome_state, counts = (
            outcomes if isinstance(outcomes, tuple) else (outcomes, {})
        )
        if isinstance(alerts, tuple):
            rules, cursor = alerts
            enabled = sum(rule["enabled"] for rule in rules)
            alerts = {
                "state": "observed",
                "enabled": enabled,
                "disabled": len(rules) - enabled,
                "truncated": cursor is not None,
                "delivery": "unverified",
            }

        def component_health(component):
            project_counts = counts.get(component, {}) if component in visible else {}
            dropped = [
                quantity
                for outcome, quantity in project_counts.items()
                if outcome != "accepted"
            ]
            state = (
                "visible"
                if component in visible
                else "unavailable"
                if complete
                else "unverified"
            )
            return {
                "id": component,
                "state": state,
                "accepted_errors_24h": project_counts.get("accepted"),
                "dropped_errors_24h": sum(dropped) if dropped else None,
                "last_ingestion_at": latest.get(component)
                if component in visible
                else None,
            }

        failed = sum(
            isinstance(result, dict) and result.get("state") == "unavailable"
            for result in (inventory, outcome_state, alerts)
        )
        full = not failed and set(components) <= visible
        state = "available" if full else "unavailable" if failed == 3 else "degraded"
        return {
            "state": state,
            "observed_at": None if failed == 3 else self.now().isoformat(),
            "evidence": {
                "projects": [
                    {
                        "project": project,
                        "components": [component_health(item) for item in grant],
                    }
                    for project, grant in sorted(self.projects.items())
                ],
                "inventory": inventory
                if isinstance(inventory, dict)
                else {"state": "observed" if complete else "incomplete"},
                "outcomes": outcome_state,
                "alerts": alerts,
                "quota": {"state": "unverified"},
            },
        }

    def get_sentry(
        self,
        project,
        component=None,
        view="issues",
        period="24h",
        environment=None,
        release=None,
        correlation=None,
        limit=20,
        cursor=None,
    ):
        project = _uuid(project)
        components = self.projects.get(project)
        if not components or (component is not None and component not in components):
            raise PermissionError(
                "Sentry project or component is outside its read grant"
            )
        if component is not None:
            components = (component,)
        if (
            not _enum(view, _VIEWS)
            or not _enum(period, _PERIODS)
            or type(limit) is not int
            or not 1 <= limit <= 50
            or (environment is not None and not _enum(environment, _ENVIRONMENTS))
            or (release is not None and not _match(_RELEASE, release))
            or (correlation is not None and not _match(_CORRELATION, correlation))
            or (cursor is not None and not _match(_CURSOR, cursor))
        ):
            raise ValueError("Invalid bounded Sentry query")
        if (correlation is not None and view in {"releases", "alerts"}) or (
            view == "alerts" and (environment or release or period != "24h")
        ):
            raise ValueError("This Sentry view does not support the selected filters")
        base = {
            "project": project,
            "view": view,
            "period": None if view == "alerts" else period,
        }
        try:
            token = self._credential()
            if view == "alerts":
                items, next_cursor = self._alerts(token, components, limit, cursor)
            else:
                items, next_cursor = self._history(
                    token,
                    components,
                    view,
                    period,
                    environment,
                    release,
                    correlation,
                    limit,
                    cursor,
                )
            if next_cursor is not None and next_cursor == cursor:
                raise SentryUnavailable("unexpected_pagination")
            if self._credential() != token:
                raise SentryUnavailable("credential_changed")
        except SentryUnavailable as exc:
            return dict(
                base,
                state="unavailable",
                items=[],
                next_cursor=None,
                reason=str(exc),
                observed_at=None,
            )
        return dict(
            base,
            state="observed",
            items=items,
            next_cursor=next_cursor,
            observed_at=self.now().isoformat(),
        )

    def _history(
        self,
        token,
        components,
        view,
        period,
        environment,
        release,
        correlation,
        limit,
        cursor,
    ):
        args = {"project": components, "statsPeriod": period}
        if environment:
            args["environment"] = environment
        if cursor:
            args["cursor"] = cursor
        terms = []
        if view == "regressions":
            terms.append("is:regressed")
        if release:
            terms.append(f"release:{release}")
        if correlation:
            terms.append(f"correlation:{correlation}")
        args["query"] = " ".join(terms)
        if view in {"issues", "regressions"}:
            endpoint = "issues"
            args.update(
                limit=limit, sort="date", shortIdLookup="0", groupStatsPeriod=""
            )
        elif view == "events":
            endpoint = "events"
            args.update(
                dataset="errors",
                per_page=limit,
                sort="-timestamp",
                field=[
                    "id",
                    "project.id",
                    "issue.id",
                    "timestamp",
                    "environment",
                    "release",
                    "level",
                    "correlation",
                ],
            )
        else:
            endpoint = "releases"
            args.update(per_page=limit, flatten="1")
        data, next_cursor = self._query(token, endpoint, args)
        if view == "events":
            data = data.get("data") if isinstance(data, dict) else None
        items = [
            self._project_history(view, row, components) for row in _rows(data, limit)
        ]
        return items, next_cursor

    @staticmethod
    def _project_history(view, row, components):
        if view == "events":
            component = _id(row.get("project.id"))
            identity = _match(_EVENT, row.get("id"))
            if component not in components or identity is None:
                raise SentryUnavailable("scope_or_schema_mismatch")
            return {
                "id": identity,
                "component": component,
                "issue_id": _id(row.get("issue.id")),
                "timestamp": _stamp(row.get("timestamp")),
                "level": _enum(row.get("level"), _LEVELS),
                "environment": _enum(row.get("environment"), _ENVIRONMENTS),
                "release": _match(_RELEASE, row.get("release")),
                "correlation": _match(_CORRELATION, row.get("correlation")),
            }
        identity = _id(row.get("id"))
        if view == "releases":
            projects = {
                _id(item.get("id")) for item in _rows(row.get("projects"), 100)
            } & set(components)
            if not projects or identity is None:
                raise SentryUnavailable("scope_or_schema_mismatch")
            return {
                "id": identity,
                "components": sorted(projects),
                "version": _match(_RELEASE, row.get("version")),
                "revision": _match(_COMMIT, row.get("ref")),
                "created_at": _stamp(row.get("dateCreated")),
                "released_at": _stamp(row.get("dateReleased")),
            }
        project = row.get("project")
        component = _id(project.get("id")) if isinstance(project, dict) else None
        if component not in components or identity is None:
            raise SentryUnavailable("scope_or_schema_mismatch")
        return {
            "id": identity,
            "component": component,
            "state": _enum(row.get("status"), _STATES),
            "level": _enum(row.get("level"), _LEVELS),
            "count": _count(row.get("count")),
            "first_seen": _stamp(row.get("firstSeen")),
            "last_seen": _stamp(row.get("lastSeen")),
        }
