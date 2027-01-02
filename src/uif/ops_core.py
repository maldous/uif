"""Shared, transport-independent Operations policy and journal read model."""

from contextlib import closing
from datetime import UTC, datetime
import json
import os
import resource
import shutil
import sqlite3
import time
from threading import Lock
from typing import get_args, get_origin
from uuid import UUID

from .observability import _ERRORS, correlation_id
from .portfolio import scan_status

_READ = {
    name: {}
    for name in (
        "get_system_status",
        "list_projects",
        "list_operations",
        "get_provider_capacity",
        "get_configuration_summary",
        "get_admin_catalog",
        "get_audit_history",
        "get_integrations",
        "get_workflow_results",
        "get_deployment_evidence",
        "get_acceptance",
    )
}
_READ.update(
    get_history=dict(before_gap=int | None),
    get_project_status=dict(project=str),
    get_sentry=dict(
        project=str,
        component=str | None,
        view=str | None,
        period=str | None,
        environment=str | None,
        release=str | None,
        correlation=str | None,
        limit=int | None,
        cursor=str | None,
    ),
    compare_history_releases=dict(baseline_release=str, candidate_release=str),
    get_health_report=dict(finding=str | None),
    get_operation_timeline=dict(operation=str),
    get_issue_status=dict(issue=str),
    search_logs=dict(
        query=str | None,
        level=str | None,
        operation=str | None,
        after=int | None,
        limit=int | None,
        since=str | None,
        until=str | None,
        stage=str | None,
        outcome=str | None,
    ),
    inspect_error=dict(outcome=str),
    get_pull_request=dict(number=int),
    inspect_diff=dict(base=str, head=str),
    list_files=dict(head=str, path=str | None),
    read_file=dict(head=str, path=str),
    get_file_history=dict(head=str, path=str),
    ask=dict(question=str, project=str, session=str | None, route=str | None, context=str | None),
)
_PREPARE = {
    "prepare_issue": dict(
        project=str,
        title=str,
        description=str,
        priority=int | None,
        dependencies=list[str] | None,
        parent=str | None,
        labels=list[str] | None,
        acceptance=str | None,
        destination=str | None,
        qualification=str | None,
    ),
    "prepare_configuration_change": dict(debug_minutes=int),
    "prepare_repair": dict(operation=str),
    "request_reconciliation": dict(operation=str),
    "drain_delivery": {},
    "pause_delivery": {},
    "resume_authorized_delivery": {},
    "restart_uif": {},
    "shutdown_uif": {},
}
_CONFIRM = {
    name: dict(confirmation=str)
    for name in (
        "submit_confirmed_issue",
        "apply_confirmed_configuration",
        "execute_confirmed_repair",
        "confirm_action",
    )
}
_ADMIN = (
    {"get_configuration_summary", "get_admin_catalog", "get_audit_history"}
    | _PREPARE.keys()
    | _CONFIRM.keys()
)


def validate(schema, args):
    if type(args) is not dict or args.keys() - schema.keys():
        raise ValueError("Unknown parameters")
    clean = {}
    for key, spec in schema.items():
        optional = type(None) in get_args(spec)
        if optional and args.get(key) is None:
            continue
        value = args.get(key)
        expected = get_args(spec)[0] if optional else spec
        if type(value) is not (get_origin(expected) or expected):
            raise ValueError("Invalid parameter type")
        if isinstance(value, list):
            if len(value) > 50 or any(
                type(x) is not str or not 0 < len(x) <= 128 for x in value
            ):
                raise ValueError("Invalid identifier list")
        elif isinstance(value, str):
            maximum = 8192 if key in {"description", "acceptance", "question"} else 512
            if (
                len(value) > maximum
                or "\x00" in value
                or (not optional and not value.strip())
            ):
                raise ValueError("Invalid text length")
        elif not 0 <= value <= 2**63 - 1:
            raise ValueError("Integer outside supported range")
        clean[key] = value
    if not 1 <= clean.get("limit", 100) <= 100 or clean.get("number", 1) < 1:
        raise ValueError("Invalid bound")
    return clean


def observed():
    return datetime.now(UTC).isoformat()


class JournalBusy(RuntimeError):
    """The journal stayed busy through the status read budget."""


class Core:
    specs = _READ | _PREPARE | _CONFIRM

    def __init__(
        self,
        journal,
        revision,
        project,
        history,
        controls,
        sources,
        chat,
        *,
        capacity=None,
        standby=False,
        enrollments=(),
    ):
        self.journal, self.revision = journal, revision
        self.project, self.history = project, history
        self.controls, self.sources, self.chat = controls, sources, chat
        self.capacity = capacity
        self.standby = standby
        self.enrollments = tuple(
            {key: route[key] for key in ("id", "name", "repository")}
            for route in enrollments
        )
        self.availability = None
        self.effects = False
        self.history_error = None
        self._status_lock = Lock()
        self._status_epoch = 0
        self._last_status = None

    def _read(self, sql, parameters=(), *, retry_busy=False):
        # A burst of exclusive commits can occupy SQLite's entire busy
        # timeout. Only the status snapshot may reopen on SQLITE_BUSY.
        deadline = time.monotonic() + 0.35
        for attempt in range(2 if retry_busy else 1):
            now = time.monotonic()
            remaining = deadline - now
            if remaining <= 0:
                if attempt == 0:
                    raise RuntimeError("Journal observation unavailable")
                break
            try:
                with closing(
                    sqlite3.connect(
                        self.journal.as_uri() + "?mode=ro",
                        uri=True,
                        timeout=min(0.25, remaining),
                    )
                ) as db:
                    db.set_progress_handler(
                        lambda: int(time.monotonic() > deadline), 1000
                    )
                    db.execute("pragma query_only=on")
                    return db.execute(sql, parameters).fetchall()
            except sqlite3.Error as exc:
                if getattr(exc, "sqlite_errorcode", None) != sqlite3.SQLITE_BUSY:
                    raise RuntimeError("Journal observation unavailable") from None
        raise JournalBusy("Journal observation unavailable") from None

    def _display_status(self):
        # Keep this display snapshot private to this process. All decision
        # paths use status() directly. Never hold the lock across SQLite.
        with self._status_lock:
            epoch = self._status_epoch
            started = time.monotonic()
        try:
            result = self.status()
        except JournalBusy:
            with self._status_lock:
                cached = self._last_status
                if cached and time.monotonic() - cached[0] <= 2:
                    return dict(cached[1], state="standby" if self.standby else "stale",
                                observation="journal_busy")
            raise
        with self._status_lock:
            if epoch != self._status_epoch:
                return result
            cached = self._last_status
            if cached and (
                (started < cached[0] and result["scans"] > cached[1]["scans"])
                or (started >= cached[0] and result["scans"] < cached[1]["scans"])
            ):
                # A delayed read or activation change makes the order
                # ambiguous. Require another fresh observation.
                self._last_status = None
                self._status_epoch += 1
            elif not cached or started >= cached[0]:
                self._last_status = (started, result.copy())
        return result

    def status(self):
        rows = self._read(
            """select scans,last_sync,(select count(*) from excluded),
          (select count(*) from operations where state not in ('done','excluded','canceled'))
          from activation limit 1""",
            retry_busy=True,
        )
        if not rows:
            raise RuntimeError("Enrollment unavailable")
        scans, sync, excluded, active = rows[0]
        age = (
            (datetime.now(UTC) - datetime.fromisoformat(sync)).total_seconds()
            if sync
            else None
        )
        state = "current" if age is not None and 0 <= age <= 60 else "stale"
        return dict(
            release=self.revision,
            pid=os.getpid(),
            scans=scans,
            last_sync=sync,
            excluded=excluded,
            active=active,
            state="standby" if self.standby else state,
            cpu_seconds=round(time.process_time(), 3),
            memory_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            disk_free=shutil.disk_usage(self.journal.parent).free,
            observed_at=observed(),
            history=self.history_error or "observing",
        )

    def operations(self, issue=None):
        # Only extract fixed columns, never return the operation body, scope or tool inputs.
        visible = _ERRORS.keys() | {
            "Hold", "DuplicateOutcome", "InferenceAccountingPending", "TransitionWriterUnavailable",
        }
        sql = """select id,state,json_extract(body,'$.op'),json_extract(body,'$.attempt'),
          json_extract(body,'$.error'),json_extract(body,'$.retry_at'),json_extract(body,'$.created')
          from operations """
        rows = self._read(
            sql + ("where id=?" if issue else "order by rowid desc limit 101"),
            (issue,) if issue else (),
        )
        items = []
        for uid, stage, op, attempt, error, retry, created in rows[:100]:
            items.append(
                dict(
                    issue=str(UUID(uid)),
                    operation=str(UUID(op)),
                    stage=stage,
                    attempt=attempt,
                    error=(error if error in visible else "Other") if error else None,
                    retry_at=retry,
                    created=created,
                )
            )
        return dict(items=items, truncated=len(rows) > 100)

    def _bound_projects(self):
        projects = {self.project["id"]: dict(self.project)}
        for route in self.enrollments:
            bound = projects.setdefault(route["id"], dict(route, enrolled=True, state="enrolled"))
            bound["repositories"] = sorted(
                set(bound.get("repositories", [])) | {bound["repository"], route["repository"]}
            )
        return projects

    def _enrolled_project(self, bound, result):
        repository = bound["repository"]
        project = dict(bound | result, enrolled=True, repository=repository)
        repositories = set(project.get("repositories", [])) | {repository}
        if self.enrollments:
            repositories.update(bound.get("repositories", []))
        project["repositories"] = sorted(repositories)
        project["membership"] = result.get("membership", "unknown")
        if self.standby:
            eligibility = "standby"
        elif result.get("archived") or result.get("holds"):
            eligibility = "held"
        else:
            eligibility = "unverified"
            # The legacy status describes the primary scheduler only.
            if not self.enrollments and "membership" in result:
                try:
                    if self.status()["state"] == "current":
                        eligibility = "subject_to_issue_checks"
                except RuntimeError:
                    pass
        project["delivery_eligibility"] = eligibility
        return project

    def projects(self):
        try:
            result = self.sources.call("list_projects", {})
        except (RuntimeError, LookupError):
            result = dict(items=[], state="unavailable")
        # Discovery supplies read evidence. The coordinator binding supplies enrollment.
        bound = self._bound_projects()
        matched, items = {}, []
        for project in result["items"]:
            if project["id"] in bound:
                matched.setdefault(project["id"], project)
            else:
                visible = dict(project, enrolled=False)
                if self.enrollments:
                    visible["delivery_eligibility"] = "unenrolled"
                items.append(visible)
        enrolled = []
        for uid, project in bound.items():
            observed = matched.get(uid)
            if observed:
                enrolled.append(self._enrolled_project(project, observed))
            elif self.enrollments:
                enrolled.append(self._enrolled_project(project, {"state": "unknown"}))
            else:
                enrolled.append(dict(project, state="unknown"))
        remaining = max(128 - len(enrolled), 0)
        return dict(
            result, items=[*enrolled, *items[:remaining]], truncated=len(items) > remaining,
            intake_inventory=scan_status(self._read),
        )

    def project_status(self, uid):
        bound = self._bound_projects().get(uid)
        try:
            result = self.sources.call("get_project_status", {"project": uid})
        except (RuntimeError, LookupError):
            if bound is not None:
                return self._enrolled_project(bound, {"state": "unknown"})
            raise
        default_id = uid if bound is not None and not self.enrollments else None
        if result.get("id", default_id) != uid:
            raise LookupError("Unknown project")
        if bound is not None:
            return self._enrolled_project(bound, result)
        return dict(result, enrolled=False, delivery_eligibility="unenrolled")

    def providers(self):
        if self.capacity:
            return self.capacity()
        from .ops_capacity import provider_capacity

        rows = self.availability.observations() if self.availability else []
        if not any(row.get("name") == "OpenRouter" for row in rows):
            rows.append(dict(name="OpenRouter", state="supported", supported=True))
        return provider_capacity(
            [
                *rows,
                dict(
                    name="UIF OpenAPI",
                    state="reachable",
                    reachable=True,
                    observed_at=observed(),
                ),
            ]
        )

    def events(self, after):
        if type(after) is not int or not 0 <= after <= 2**63 - 1:
            raise ValueError("Invalid cursor")
        return self.history.events(after)

    def call(self, actor, name, args):
        if name not in self.specs:
            raise LookupError("Unknown capability")
        if not actor.get("actor") or actor.get("role") not in ("operator", "admin"):
            raise PermissionError()
        human = actor.get("human") is True
        if (
            not human
            and name == "ask"
            and not {
                "get_system_status",
                "list_operations",
                "get_provider_capacity",
                "search_logs",
            }.issubset(actor.get("scopes", ()))
        ):
            raise PermissionError()
        if not human and (
            name == "get_admin_catalog" or name not in actor.get("scopes", ())
        ):
            raise PermissionError()
        if (name in _ADMIN and actor["role"] != "admin") or (
            name in _CONFIRM and not human
        ):
            raise PermissionError()
        args = validate(self.specs[name], args)
        if name == "get_issue_status" and actor.get("remote") is True:
            records = self.operations(str(UUID(args["issue"])))["items"]
            if not records:
                raise LookupError("No observed operation")
            return records[0]
        if name == "ask":
            from .ops_guide import explain

            result = explain(self, actor, **args)
        else:
            result = self._dispatch(actor["actor"], name, args)
        if (
            not isinstance(result, dict)
            or len(json.dumps(result, allow_nan=False).encode()) > 524288
        ):
            raise RuntimeError("Result exceeds limit")
        return result

    def health(self):
        from .ops_health import report

        signals = getattr(self.sources, "health_signals", None)
        return report(
            self.status(),
            self.history.summary(),
            self.operations(),
            signals=signals() if signals else (),
        )

    def _investigate_incident(self, identity):
        from .ops_history import _STAGES, _id

        result = self.history.investigate_incident(self.project["id"], identity)
        if not result:
            return None
        from .ops_incidents import present

        incident = result["incident"] = present(self._read, result["incident"])
        evidence = result["evidence"] = {}
        checks = result["next_checks"] = []
        sequence = incident["evidence_seq"]
        if sequence:
            try:
                evidence["event"] = self.history.inspect(str(sequence))
            except LookupError:
                evidence["state"] = "event_not_in_active_index"
        operation = incident["operation"]
        if operation:
            evidence["operation"] = operation
            checks.append(dict(tool="get_operation_timeline", arguments=dict(operation=operation)))
            try:
                rows = self._read(
                    "select id,state from operations where json_extract(body,'$.op')=? limit 2",
                    (operation,),
                )
            except RuntimeError:
                rows = []
            if len(rows) == 1 and _id(rows[0][0]):
                incident["issue"] = rows[0][0]
                evidence["linear_issue"] = rows[0][0]
                checks.append(dict(tool="get_issue_status", arguments=dict(issue=rows[0][0])))
                if rows[0][1] in _STAGES:
                    evidence["operation_state"] = rows[0][1]
        if incident["release"]:
            evidence["revision"] = incident["release"]
        if incident["release"] == self.revision:
            checks.extend(
                dict(tool=tool, arguments={})
                for tool in ("get_workflow_results", "get_deployment_evidence")
            )
        if self.project.get("repository"):
            evidence["repository"] = self.project["repository"]
        if operation or incident["release"]:
            arguments = dict(project=self.project["id"], view="events")
            if operation:
                arguments["correlation"] = correlation_id(operation)
            if incident["release"]:
                arguments["release"] = incident["release"]
            checks.append(dict(tool="get_sentry", arguments=arguments))
        return result

    def _dispatch(self, actor, name, args):
        if name == "get_health_report":
            try:
                result = self.health()
            except (RuntimeError, OSError):
                result = dict(state="unknown", observed_at=observed(), items=[])
            from .ops_incidents import present

            summary = result["incidents"] = self.history.incidents(self.project["id"])
            summary["items"] = [
                row for row in summary["items"] if present(self._read, row)["state"] == "open"
            ]
            if "finding" in args:
                incident = self._investigate_incident(args["finding"])
                if incident:
                    result["investigation"] = incident
                    return result
                baseline = self.history.finding(args["finding"])
                result["baseline"] = baseline
                result["comparison"] = "no_sample"
                if baseline:
                    match = next(
                        (
                            row
                            for row in result["items"]
                            if row["component"] == baseline["component"]
                            and row["operation"] == baseline["operation"]
                            and row["issue"] == baseline["issue"]
                        ),
                        None,
                    )
                    if not match or match["state"] == "unknown":
                        result["comparison"] = "insufficient_evidence"
                    elif match["id"] == baseline["id"]:
                        result["comparison"] = "same_condition"
                    elif (
                        baseline["state"] == "attention" and match["state"] == "current"
                    ):
                        # A delayed or repeated source observation is not recovery.
                        try:
                            newer = datetime.fromisoformat(
                                match["observed_at"]
                            ) > datetime.fromisoformat(baseline["last_seen"])
                        except (TypeError, KeyError, ValueError, OverflowError):
                            newer = False
                        result["comparison"] = (
                            "now_current" if newer else "insufficient_evidence"
                        )
                    else:
                        result["comparison"] = "changed"
            return result
        if name == "get_system_status":
            return self._display_status()
        if name == "list_operations":
            return self.operations()
        if name == "get_issue_status":
            items = self.operations(str(UUID(args["issue"])))["items"]
            if not items:
                return self.sources.call(name, args)
            try:
                upstream = self.sources.call(name, args)
            except (RuntimeError, LookupError):
                upstream = {"state": "unavailable"}
            return dict(items[0], linear=upstream)
        if name == "get_operation_timeline":
            return self.history.search(operation=str(UUID(args["operation"])))
        if name == "list_projects":
            return self.projects()
        if name == "get_project_status":
            return self.project_status(str(UUID(args["project"])))
        if name == "get_provider_capacity":
            return self.providers()
        if name == "get_configuration_summary":
            return dict(
                revision=self.revision,
                project=self.project,
                admission="Native Linear",
                effects="disabled",
                telemetry="not observed",
                observed_at=observed(),
            )
        if name == "get_admin_catalog":
            from .ops_admin import admin_catalog

            return admin_catalog()
        if name == "get_audit_history":
            return self.controls.audit()
        if name == "get_history":
            return self.history.summary(classify=True, **args)
        if name == "compare_history_releases":
            return self.history.compare_releases(**args)
        if name == "search_logs":
            return self.history.search(**args)
        if name == "inspect_error":
            return self.history.inspect(**args)
        if name in _PREPARE:
            if name == "prepare_issue" and args["project"] != self.project["id"]:
                raise PermissionError()
            if not self.effects:
                from .ops_controls import preview_only

                return preview_only(name, args, self.revision)
            return self.controls.prepare(actor, name, args, self.revision)
        if name in _CONFIRM:
            if not self.effects:
                raise PermissionError("Read-only deployment")
            return self.controls.confirm(
                actor, name, args["confirmation"], self.revision
            )
        return self.sources.call(name, args)
