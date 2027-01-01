"""Native Linear intake and scoped writes for one externally enrolled project."""

import http.client
import json
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID


_ENDPOINT = "https://api.linear.app/graphql"
_PAGE = 50
_MAX_RESPONSE = 4 * 1024 * 1024
_PAGE_INFO = "pageInfo { hasNextPage endCursor }"
_IDENTITY = "organization { id urlKey archivedAt } viewer { id active organization { id } }"
_TEAMS = """teams(first: 2) {
    nodes { id key archivedAt organization { id } } pageInfo { hasNextPage }
}"""
_ISSUE = """
    id identifier title description url createdAt updatedAt completedAt archivedAt
    team { id } project { id } state { id type } parent { id }
    creator { id active app } assignee { id } delegate { id }
    botActor { type } externalUserCreator { __typename }
    integrationSourceType sourceComment { id } recurringIssueTemplate { id }
"""
_BLOCKER = "id type issue { id state { type } } relatedIssue { id }"
_ORIGIN = """id issue { id } issueImport { id } archived
    fromStateId toStateId fromTeamId toTeamId fromProjectId toProjectId"""
_COMPLETION = """id issue { id } actor { id } botActor { __typename }
    autoClosed fromStateId toStateId"""
_COMMENT = "id body issueId user { id } archivedAt botActor { __typename } onBehalfOf { id }"
_ROLE_TYPES = {
    "triage": "triage", "backlog": "backlog", "todo": "unstarted", "started": "started",
    "review": "started", "done": "completed", "canceled": "canceled", "duplicate": "duplicate",
}
_ADMISSION = ("triage", "backlog", "todo")
_TRANSITIONS = {"started": _ADMISSION, "review": ("started",), "done": ("review",)}


class LinearError(RuntimeError):
    """A sanitized Linear transport, authorization, configuration or data error."""


class LinearUnauthorized(LinearError):
    """An authenticated read was refused by the issuer."""


class LinearConflict(LinearError):
    """The current identity, scope or authority failed a precondition."""


class LinearUncertain(LinearError):
    """A sent mutation needs readback under its original operation identity."""


class LinearNotSubmitted(LinearConflict):
    """The original write did not reach the local transport."""


class LinearRateLimited(LinearError):
    """The read could not run within the current Linear rate limit."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _field(obj, key):
    if not isinstance(obj, dict) or key not in obj:
        raise LinearError(f"Linear response is missing {key}")
    return obj[key]


def _string(value, name, *, empty=False):
    if not isinstance(value, str) or (not empty and not value.strip()):
        raise LinearError(f"Invalid Linear {name}")
    return value


def _uuid(value):
    try:
        if isinstance(value, str) and str(UUID(value)) == value:
            return value
    except ValueError:
        pass
    raise LinearError("Expected a canonical Linear UUID")


def _id(obj):
    return _uuid(_field(obj, "id"))


def _related_id(obj, name, *, optional=False):
    relation = _field(obj, name)
    if relation is None and optional:
        return None
    return _id(relation)


def _timestamp(value):
    try:
        observed = datetime.fromisoformat(_string(value, "timestamp"))
        if observed.tzinfo is not None:
            return observed.astimezone(UTC)
    except ValueError:
        pass
    raise LinearError("Expected a timezone-aware Linear timestamp")


def _iso(value):
    return value.isoformat().replace("+00:00", "Z")


def _server_date(headers):
    try:
        dates = headers.get_all("Date", [])
        if len(dates) != 1 or int(headers.get("Age", "0")) != 0:
            raise ValueError()
        value = parsedate_to_datetime(dates[0])
        if value.tzinfo is not None and value.utcoffset() == timedelta(0):
            return value
    except (ValueError, TypeError, OverflowError):
        pass
    raise LinearError("Missing or invalid uncached Linear server Date")


def _match(nodes, key, expected):
    matches = [node for node in nodes if _field(node, key) == expected]
    if len(matches) != 1:
        raise LinearConflict(f"Linear enrollment requires a unique {key} match")
    if _field(matches[0], "archivedAt") is not None:
        raise LinearConflict("Linear enrollment matched an archived resource")
    return matches[0]


def _issue_record(issue):
    creator = _field(issue, "creator")
    native = (
        creator is not None
        and _field(creator, "active") is True
        and _field(creator, "app") is False
        and all(_field(issue, source) is None for source in (
            "botActor", "externalUserCreator", "integrationSourceType", "sourceComment",
            "recurringIssueTemplate",
        ))
    )
    description = _field(issue, "description")
    if description is not None:
        _string(description, "issue description", empty=True)
    completed = _field(issue, "completedAt")
    archived = _field(issue, "archivedAt")
    if archived is not None:
        _timestamp(archived)
    return {
        "id": _id(issue),
        "identifier": _string(_field(issue, "identifier"), "issue identifier"),
        "title": _string(_field(issue, "title"), "issue title"),
        "description": description,
        "url": _string(_field(issue, "url"), "issue URL"),
        "created_at": _iso(_timestamp(_field(issue, "createdAt"))),
        "updated_at": _iso(_timestamp(_field(issue, "updatedAt"))),
        "completed_at": _iso(_timestamp(completed)) if completed is not None else None,
        "archived": archived is not None,
        "team_id": _related_id(issue, "team"),
        "project_id": _related_id(issue, "project", optional=True),
        "state_id": _related_id(issue, "state"),
        "state_type": _string(_field(_field(issue, "state"), "type"), "state type"),
        "parent_id": _related_id(issue, "parent", optional=True),
        "creator_id": _related_id(issue, "creator", optional=True),
        "assignee_id": _related_id(issue, "assignee", optional=True),
        "delegate_id": _related_id(issue, "delegate", optional=True),
        "native_creation": native,
    }


class LinearClient:
    def __init__(self, token, *, oauth=False, timeout=20, opener=None):
        self.grant = token if oauth and callable(token) else None
        self._authorization = None if self.grant is not None else self._header(token, oauth)
        self.stopping = None
        self._timeout = timeout
        self._opener = opener if opener is not None else build_opener(_NoRedirect())

    @staticmethod
    def _header(token, oauth):
        token = _string(token, "credential")
        if not token.isascii() or not token.isprintable() or " " in token:
            raise LinearError("Invalid Linear credential")
        return f"Bearer {token}" if oauth else token

    def _unauthorized(self, auth, write, message):
        # Invalidate only the exact bearer this request sent. Never retry a
        # business request inline or infer a write was unsent from a denial.
        if self.grant is not None:
            self.grant.rejected(auth.removeprefix("Bearer "))
        error = LinearUncertain if write else LinearUnauthorized
        raise error(message) from None

    def _request(self, document, variables, *, write=False, before_transport=None):
        if write and self.stopping is not None and self.stopping.is_set():
            raise LinearConflict("Service stopping before tracker preparation")
        # A refresh and its identity checks finish before the submission marker.
        auth = self._authorization if self.grant is None else self._header(self.grant(), True)
        request = Request(
            _ENDPOINT,
            data=json.dumps({"query": document, "variables": variables}).encode(),
            headers={
                "Authorization": auth,
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Cache-Control": "no-cache",
            },
            method="POST",
        )
        if write and self.stopping is not None and self.stopping.is_set():
            raise LinearConflict("Service stopping before tracker submission")
        error = LinearUncertain if write else LinearError
        # The coordinator persists that this mutation may have escaped before
        # transport starts. Preflights and request construction have finished.
        if before_transport is not None:
            before_transport()
            if self.stopping is not None and self.stopping.is_set():
                raise LinearNotSubmitted("Service stopping before tracker submission")
        try:
            with self._opener.open(request, timeout=self._timeout) as response:
                headers = response.headers
                raw = response.read(_MAX_RESPONSE + 1)
        except HTTPError as exc:
            status = exc.code
            exc.close()
            if status == 401:
                self._unauthorized(auth, write, "Linear HTTP status 401")
            if status == 429 and not write:
                raise LinearRateLimited("Linear HTTP rate limit") from None
            raise error(f"Linear HTTP status {status}") from None
        except (URLError, OSError, http.client.HTTPException):
            raise error("Linear transport failed") from None
        if len(raw) > _MAX_RESPONSE:
            raise error("Linear response exceeds the size limit")
        try:
            payload = json.loads(raw)
        except (UnicodeError, ValueError):
            raise error("Linear response is not valid JSON") from None
        if not isinstance(payload, dict):
            raise error("Linear response has an invalid envelope")
        errors = payload.get("errors")
        if errors is not None and errors != []:
            if payload.get("data") is None and isinstance(errors, list) and all(
                isinstance(item, dict)
                and isinstance(item.get("extensions"), dict)
                and item["extensions"].get("type") == "authentication error"
                for item in errors
            ):
                self._unauthorized(auth, write, "Linear GraphQL authentication declined")
            if not write and isinstance(errors, list) and any(
                isinstance(item, dict)
                and isinstance(item.get("extensions"), dict)
                and item["extensions"].get("code") in ("RATELIMITED", "RATE_LIMITED")
                for item in errors
            ):
                raise LinearRateLimited("Linear GraphQL rate limit")
            raise error("Linear GraphQL operation returned errors")
        if not isinstance(payload.get("data"), dict):
            raise error("Linear response has no data object")
        return payload["data"], headers

    @staticmethod
    def _identity(data):
        organization = _field(data, "organization")
        viewer = _field(data, "viewer")
        workspace_id = _id(organization)
        if (_related_id(viewer, "organization") != workspace_id
                or _field(organization, "archivedAt") is not None
                or _field(viewer, "active") is not True):
            raise LinearConflict("Linear workspace or viewer is inactive or mismatched")
        return {
            "workspace_id": workspace_id,
            "workspace_key": _string(_field(organization, "urlKey"), "workspace URL key"),
            "viewer_id": _id(viewer),
        }

    def identity(self):
        """Read the authenticated workspace and viewer without enrolling or writing."""
        data, _ = self._request(f"query Identity {{ {_IDENTITY} }}", {})
        return self._identity(data)

    @staticmethod
    def _single_team(data, workspace_id, team_key, team_id=None):
        teams = _field(data, "teams")
        nodes = _field(teams, "nodes")
        if (not isinstance(nodes, list) or len(nodes) != 1
                or _field(_field(teams, "pageInfo"), "hasNextPage") is not False):
            raise LinearConflict("Linear credential must expose exactly one team")
        team = nodes[0]
        observed = _id(team)
        if (_field(team, "key") != team_key or _field(team, "archivedAt") is not None
                or _related_id(team, "organization") != workspace_id
                or (team_id is not None and observed != team_id)):
            raise LinearConflict("Linear credential team differs from enrollment")
        return observed

    def _query(self, operation, declarations, fields, variables, binding, *, check_team=False):
        args = f"({declarations})" if declarations else ""
        roster = _TEAMS if check_team else ""
        data, headers = self._request(
            f"query {operation}{args} {{ {_IDENTITY} {roster} {fields} }}", variables,
        )
        identity = self._identity(data)
        if binding is not None and any(binding.get(key) != value for key, value in identity.items()):
            raise LinearConflict("Linear credential differs from enrolled workspace or viewer")
        if check_team:
            self._single_team(data, binding["workspace_id"], binding["team_key"],
                              _uuid(_field(binding, "team_id")))
        return data, headers

    @staticmethod
    def _pages(fetch):
        after = None
        cursors = set()
        while True:
            page = fetch(after)
            nodes = _field(page, "nodes")
            info = _field(page, "pageInfo")
            more = _field(info, "hasNextPage")
            if not isinstance(nodes, list) or type(more) is not bool:
                raise LinearError("Malformed Linear connection")
            if not all(isinstance(node, dict) for node in nodes):
                raise LinearError("Malformed Linear connection node")
            yield from nodes
            if not more:
                return
            after = _string(_field(info, "endCursor"), "pagination cursor")
            if after in cursors or not nodes:
                raise LinearError("Linear pagination failed to advance")
            cursors.add(after)

    def enroll(self, workspace_key, team_key, project_name, *, viewer_id, state_names, creator_ids):
        """Resolve explicit selectors once, with no issue changes or imported bindings."""
        return self._resolve_enrollment(workspace_key, team_key, project_name, viewer_id,
                                        state_names, creator_ids)

    def _resolve_enrollment(self, workspace_key, team_key, project_name, viewer_id, state_names,
                            creator_ids, *, expected=None):
        workspace_key = _string(workspace_key, "workspace key")
        team_key = _string(team_key, "team key")
        project_name = _string(project_name, "project name")
        viewer_id = _uuid(viewer_id)
        if not isinstance(state_names, dict) or state_names.keys() != _ROLE_TYPES.keys():
            raise LinearError("Linear enrollment requires all workflow roles")
        for name in state_names.values():
            _string(name, "workflow state name")
        if len(set(state_names.values())) != len(_ROLE_TYPES):
            raise LinearError("Linear workflow role names must be distinct")
        if not isinstance(creator_ids, (list, tuple)) or not creator_ids:
            raise LinearError("Linear enrollment requires authorized creator UUIDs")
        creators = sorted({_uuid(creator) for creator in creator_ids})

        data, _ = self._request(f"query EnrollTeams {{ {_IDENTITY} {_TEAMS} }}", {})
        binding = self._identity(data)
        if binding["workspace_key"] != workspace_key or binding["viewer_id"] != viewer_id:
            raise LinearConflict("Linear enrollment workspace key or viewer differs")
        expected_team = None
        if expected is not None:
            if binding["workspace_id"] != _uuid(_field(expected, "workspace_id")):
                raise LinearConflict("Linear enrollment workspace UUID differs")
            expected_team = _uuid(_field(expected, "team_id"))
        team_id = self._single_team(data, binding["workspace_id"], team_key, expected_team)
        binding.update(team_key=team_key, team_id=team_id, project_name=project_name)

        def team_connection(name, fields):
            def fetch(after):
                data, _ = self._query(
                    "EnrollTeamResources", "$id: String!, $after: String",
                    f"""team(id: $id) {{ id
                        {name}(first: {_PAGE}, after: $after) {{
                            nodes {{ {fields} }} {_PAGE_INFO}
                        }}
                    }}""",
                    {"id": binding["team_id"], "after": after}, binding,
                )
                observed = _field(data, "team")
                if _id(observed) != binding["team_id"]:
                    raise LinearConflict("Linear team differs from enrollment")
                return _field(observed, name)
            return self._pages(fetch)

        project = _match(team_connection("projects", "id name archivedAt"), "name", project_name)
        states = list(team_connection("states", "id name archivedAt type team { id }"))
        state_ids = {}
        for role, name in state_names.items():
            state = _match(states, "name", name)
            if (_field(state, "type") != _ROLE_TYPES[role]
                    or _related_id(state, "team") != binding["team_id"]):
                raise LinearConflict(f"Linear state type or team differs for workflow role {role}")
            state_ids[role] = _id(state)
        if len(set(state_ids.values())) != len(_ROLE_TYPES):
            raise LinearConflict("Linear workflow state UUIDs must be distinct")

        for creator_id in creators:
            data, _ = self._query(
                "EnrollCreator", "$id: String!", "user(id: $id) { id active app organization { id } }",
                {"id": creator_id}, binding,
            )
            user = _field(data, "user")
            if (_id(user) != creator_id or _field(user, "active") is not True
                    or _field(user, "app") is not False
                    or _related_id(user, "organization") != binding["workspace_id"]):
                raise LinearConflict("Linear creator is not an active human in the enrolled workspace")
        binding.update(project_id=_id(project), states=state_ids, state_names=dict(state_names),
                       creator_ids=creators)
        return binding

    def validate_team(self, binding):
        """Check shared intake identity without granting any project authority."""
        self._query("EnrollTeams", "", "", {}, binding, check_team=True)

    def validate(self, binding):
        """Recheck the live enrollment without silently accepting changed UUIDs."""
        observed = self._resolve_enrollment(
            _field(binding, "workspace_key"), _field(binding, "team_key"),
            _field(binding, "project_name"), _field(binding, "viewer_id"),
            _field(binding, "state_names"), _field(binding, "creator_ids"), expected=binding,
        )
        if any(binding.get(key) != value for key, value in observed.items()):
            raise LinearConflict("Live Linear enrollment no longer matches its stored UUIDs")
        return observed

    def server_time(self, binding):
        """Read authenticated HTTPS Date, at whole-second precision."""
        _, headers = self._query("ServerTime", "", "", {}, binding)
        return _iso(_server_date(headers))

    def _issues(self, binding, date_filter, fields):
        filters = {"createdAt": date_filter, "team": {"id": {"eq": _uuid(_field(binding, "team_id"))}}}

        def fetch(after):
            data, _ = self._query(
                "CreatedIssues", "$where: IssueFilter!, $after: String",
                f"""issues(first: {_PAGE}, after: $after, filter: $where,
                            includeArchived: true, orderBy: createdAt) {{
                    nodes {{ {fields} }} {_PAGE_INFO}
                }}""",
                {"where": filters, "after": after}, binding, check_team=True,
            )
            return _field(data, "issues")
        return self._pages(fetch)

    def snapshot(self, binding):
        """Capture pre-cutover UUIDs. The cursor is an inclusive UTC timestamp."""
        self.validate(binding)
        cutoff = _timestamp(self.server_time(binding)) + timedelta(seconds=1)
        through = _iso(cutoff)
        # Date omits milliseconds. Wait for the selected whole-second boundary
        # before listing, and exclude every issue at or before it even if a
        # previously invisible issue later enters the scope of the credential.
        sleep(1)
        if _timestamp(self.server_time(binding)) < cutoff:
            raise LinearError("Linear server time did not reach the activation boundary")
        existing = set()
        for issue in self._issues(binding, {"lte": through}, "id team { id } createdAt"):
            if (_related_id(issue, "team") != binding["team_id"]
                    or _timestamp(_field(issue, "createdAt")) > cutoff):
                raise LinearConflict("Linear baseline returned an issue outside its filter")
            existing.add(_id(issue))
        return {"server_time": through, "existing_ids": sorted(existing), "cursor": through}

    def list_created(self, binding, after, through):
        """Read one bounded creation-time interval; callers persist and replay the cursor."""
        start, end = _timestamp(after), _timestamp(through)
        if start > end:
            raise LinearConflict("Linear creation cursor moved backwards")
        if start == end:
            return []
        observed = {}
        ranks = {}
        for row in self._issues(binding, {"gt": _iso(start), "lte": _iso(end)},
                                "id team { id } project { id } createdAt priority"):
            if (_related_id(row, "team") != binding["team_id"]
                    or not start < _timestamp(_field(row, "createdAt")) <= end):
                raise LinearConflict("Linear scan returned an issue outside its filter")
            issue_id = _id(row)
            created_at = _iso(_timestamp(_field(row, "createdAt")))
            issue = {"id": issue_id, "team_id": binding["team_id"], "created_at": created_at,
                     "project_id": _related_id(row, "project", optional=True)}
            if observed.setdefault(issue_id, issue) != issue:
                raise LinearConflict("Linear creation or project binding changed during scan")
            # Native priority is a scheduling hint, never an eligibility or identity field.
            priority = row.get("priority")
            ranks.setdefault(issue_id, priority if type(priority) is int and 1 <= priority <= 4 else 5)
        # Rank only within this scan. The journal inserts new UUIDs once and keeps
        # existing positions, continuations and round-robin order across rescans.
        return sorted(observed.values(), key=lambda issue: (
            ranks[issue["id"]], _timestamp(issue["created_at"]), issue["id"]
        ))

    def _issue_query(self, binding, issue_id, fields, *, connection=False, after=None):
        variables = {"id": _uuid(issue_id)}
        declarations = "$id: String!"
        if connection:
            variables["after"] = after
            declarations += ", $after: String"
        data, _ = self._query("IssueByUuid", declarations, f"issue(id: $id) {{ id {fields} }}",
                              variables, binding, check_team=True)
        issue = _field(data, "issue")
        if _id(issue) != issue_id:
            raise LinearConflict("Linear returned a different issue UUID")
        return issue

    def _issue_nodes(self, binding, issue_id, connection, fields, updated_at):
        def fetch(after):
            obj = self._issue_query(
                binding, issue_id,
                f"""updatedAt {connection}(first: {_PAGE}, after: $after) {{
                    nodes {{ {fields} }} {_PAGE_INFO}
                }}""",
                connection=True, after=after,
            )
            if _timestamp(_field(obj, "updatedAt")) != _timestamp(updated_at):
                raise LinearConflict("Linear issue changed during a paginated read")
            return _field(obj, connection)
        return self._pages(fetch)

    def _completion_event(self, binding, issue):
        """Require one attributable native transition, even after a successful no-op reply."""
        states, uid = binding["states"], issue["id"]
        found = None
        for entry in self._issue_nodes(binding, uid, "history", _COMPLETION, issue["updated_at"]):
            if _related_id(entry, "issue") != uid:
                raise LinearConflict("Linear completion history belongs to another issue")
            before, after = _field(entry, "fromStateId"), _field(entry, "toStateId")
            if states["done"] not in (before, after):
                continue
            if (before != states["review"] or after != states["done"]
                    or _related_id(entry, "actor", optional=True) != binding["viewer_id"]
                    or _field(entry, "botActor") is not None
                    or _field(entry, "autoClosed") not in (None, False)):
                return None
            identity = _id(entry)
            if found is not None and found != identity:
                return None
            found = identity
        return found

    def get_issue(self, binding, issue_id):
        """Read a complete issue, including incoming active blockers, by immutable UUID."""
        issue = _issue_record(self._issue_query(binding, issue_id, _ISSUE))
        if issue["team_id"] != _uuid(_field(binding, "team_id")):
            raise LinearConflict("Linear issue belongs to another team")
        initial = {binding["states"][role] for role in _ADMISSION}
        if issue["state_id"] == binding["states"]["done"] and issue["project_id"] == binding["project_id"]:
            issue["completion_event"] = self._completion_event(binding, issue)
        if (issue["native_creation"] and not issue["archived"]
                and issue["state_id"] in initial
                and issue["project_id"] in (None, binding["project_id"])):
            history = self._issue_nodes(binding, issue_id, "history", _ORIGIN, issue["updated_at"])
            for entry in history:
                _id(entry)
                if _related_id(entry, "issue") != issue_id:
                    raise LinearConflict("Linear history belongs to another issue")
                # Null provenance cannot certify the source of an import, but
                # positive import, restoration, move or reopening evidence
                # always prevents a fresh claim. An initial project is allowed.
                if (_field(entry, "issueImport") is not None
                        or _field(entry, "archived") is not None
                        or _field(entry, "fromTeamId") is not None
                        or _field(entry, "fromProjectId") is not None
                        or _field(entry, "toTeamId") not in (None, binding["team_id"])
                        or _field(entry, "toProjectId") not in (None, binding["project_id"])
                        or _field(entry, "fromStateId") not in (None, *initial)
                        or _field(entry, "toStateId") not in (None, *initial)):
                    issue["native_creation"] = False
                    break
        labels = self._issue_nodes(binding, issue_id, "labels", "id name", issue["updated_at"])
        issue["labels"] = sorted({_string(_field(label, "name"), "label name") for label in labels})
        incoming = self._issue_nodes(binding, issue_id, "inverseRelations", _BLOCKER, issue["updated_at"])
        blockers = set()
        for relation in incoming:
            if _related_id(relation, "relatedIssue") != issue_id:
                raise LinearConflict("Linear returned an inverse relation for a different issue")
            if _field(relation, "type") == "blocks":
                blocker = _field(relation, "issue")
                # A canceled or duplicate blocker has no completion evidence.
                if _field(_field(blocker, "state"), "type") != "completed":
                    blockers.add(_id(blocker))
        issue["blocked_by"] = sorted(blockers)
        return issue

    def _writable(self, binding, issue_id, expected):
        self.validate(binding)
        current = self.get_issue(binding, issue_id)
        if current != expected:
            raise LinearConflict("Linear issue changed before the requested write")
        if (current["archived"] or not current["native_creation"]
                or current["creator_id"] not in binding["creator_ids"]
                or current["assignee_id"] is not None or current["delegate_id"] is not None):
            raise LinearConflict("Linear issue is archived, externally owned, or lacks creation authority")
        return current

    def _update(self, binding, issue_id, field, target, before_transport):
        data, _ = self._request(
            """mutation UpdateIssue($id: String!, $input: IssueUpdateInput!) {
                issueUpdate(id: $id, input: $input) {
                    success issue { id completedAt team { id } project { id } state { id } }
                }
            }""",
            {"id": issue_id, "input": {f"{field}Id": target}}, write=True,
            before_transport=before_transport,
        )
        try:
            payload = _field(data, "issueUpdate")
            issue = _field(payload, "issue")
            if (_field(payload, "success") is True and _id(issue) == issue_id
                    and _related_id(issue, "team") == binding["team_id"]
                    and _related_id(issue, field) == target):
                receipt = {"id": issue_id, "team_id": binding["team_id"], field + "_id": target}
                if field == "state" and target == binding["states"]["done"]:
                    receipt["completed_at"] = _iso(_timestamp(_field(issue, "completedAt")))
                return receipt
        except LinearError:
            pass
        raise LinearUncertain("Linear issue mutation lacks a matching outcome")

    def set_project(self, binding, issue_id, *, expected, before_transport=None):
        current = self._writable(binding, issue_id, expected)
        admitted_states = {binding["states"][role] for role in _ADMISSION}
        if current["project_id"] is not None or current["state_id"] not in admitted_states:
            raise LinearConflict("Linear project association requires a projectless intake issue")
        return self._update(binding, issue_id, "project", _uuid(binding["project_id"]), before_transport)

    def set_state(self, binding, issue_id, role, *, expected, before_transport=None):
        if role not in _TRANSITIONS:
            raise LinearConflict("Linear workflow role is outside autonomous progression")
        current = self._writable(binding, issue_id, expected)
        allowed = {binding["states"][source] for source in _TRANSITIONS[role]}
        if (current["project_id"] != binding["project_id"] or current["state_id"] not in allowed
                or current["blocked_by"]):
            raise LinearConflict("Linear workflow change violates project, progression, or dependencies")
        return self._update(binding, issue_id, "state", _uuid(binding["states"][role]), before_transport)

    def add_comment(self, binding, issue_id, body, *, expected, comment_id=None, before_transport=None):
        body = _string(body, "evidence body")
        current = self._writable(binding, issue_id, expected)
        active = {binding["states"][role] for role in (*_ADMISSION, "started", "review")}
        if current["project_id"] != binding["project_id"] or current["state_id"] not in active:
            raise LinearConflict("Linear evidence requires an active issue in the enrolled project")
        values = {"issueId": issue_id, "body": body, "doNotSubscribeToIssue": True}
        if comment_id is not None:
            values["id"] = _uuid(comment_id)
            if UUID(comment_id).version != 4:
                raise LinearError("Linear comment creation requires a version 4 UUID")
        data, _ = self._request(
            f"""mutation AddEvidence($input: CommentCreateInput!) {{
                commentCreate(input: $input) {{ success comment {{ {_COMMENT} }} }}
            }}""",
            {"input": values}, write=True, before_transport=before_transport,
        )
        try:
            payload = _field(data, "commentCreate")
            if _field(payload, "success") is True:
                comment = _field(payload, "comment")
                observed_id = self._evidence_id(comment, binding, issue_id, body)
                if observed_id and (comment_id is None or observed_id == comment_id):
                    return observed_id
        except LinearError:
            pass
        raise LinearUncertain("Linear evidence mutation lacks a matching outcome")

    @staticmethod
    def _evidence_id(comment, binding, issue_id, body):
        if _field(comment, "issueId") != issue_id:
            raise LinearConflict("Linear comment belongs to another issue")
        if (_field(comment, "body") == body and _field(comment, "archivedAt") is None
                and _related_id(comment, "user", optional=True) == binding["viewer_id"]
                and _field(comment, "botActor") is None and _field(comment, "onBehalfOf") is None):
            return _id(comment)
        return None

    def find_comment(self, binding, issue_id, body):
        """Return an exact-body, viewer-authored comment UUID after uncertain creation."""
        body = _string(body, "evidence body")
        issue = self.get_issue(binding, issue_id)
        if issue["project_id"] != _uuid(_field(binding, "project_id")):
            raise LinearConflict("Linear comment lookup is outside the enrolled project")
        comments = self._issue_nodes(binding, issue_id, "comments", _COMMENT, issue["updated_at"])
        matches = {
            match for comment in comments
            if (match := self._evidence_id(comment, binding, issue_id, body)) is not None
        }
        if len(matches) > 1:
            raise LinearConflict("Multiple Linear comments match the same exact evidence")
        return next(iter(matches), None)
