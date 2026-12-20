"""Scoped Linear destination checks. The caller retains sole writer custody."""
from http.client import HTTPSConnection
import json
import os

_QUERY = """
query Destination($id: String!) {
  issue(id: $id) {
    id identifier archivedAt trashed updatedAt assignee { id }
    state { id name }
    project { id }
    team { id states(first: 100) { nodes { id name type } pageInfo { hasNextPage } } }
    labels(first: 100) { nodes { name } pageInfo { hasNextPage } }
    inverseRelations(first: 100) { nodes { type } pageInfo { hasNextPage } }
  }
}"""
_UPDATE = """
mutation Settle($id: String!, $state: String!) {
  issueUpdate(id: $id, input: {stateId: $state}) {
    success issue { id state { id } }
  }
}"""


def _request(query, **variables):
    key = os.environ.get("LINEAR_UIF_KEY")
    if not key:
        raise RuntimeError("Missing Linear binding")
    # One direct TLS request. Never follow a redirect or expose a response body.
    connection = HTTPSConnection("api.linear.app", timeout=15)
    try:
        connection.request("POST", "/graphql", json.dumps({"query": query, "variables": variables}),
                           {"Authorization": key, "Content-Type": "application/json"})
        response = connection.getresponse()
        if response.status == 200:
            payload = json.loads(response.read(1_048_577))
            if not payload.get("errors") and isinstance(payload["data"], dict):
                return payload["data"]
    except Exception:
        pass  # Transport exceptions can contain credentials or private response text.
    finally:
        connection.close()
    raise RuntimeError("Linear request not verified")


def _nodes(connection):
    nodes = connection["nodes"]
    if connection["pageInfo"]["hasNextPage"] is not False or not isinstance(nodes, list):
        raise RuntimeError("Incomplete Linear scope evidence")
    return nodes


def _text(value):
    if not isinstance(value, str) or not value.strip():
        raise RuntimeError("Invalid Linear identity")
    return value


def _snapshot(identifier, uuid, team_id, project_id, label):
    issue = _request(_QUERY, id=_text(uuid))["issue"]
    if (issue["id"] != uuid or issue["identifier"] != _text(identifier)
            or issue["team"]["id"] != _text(team_id) or issue["project"]["id"] != _text(project_id)
            or issue["archivedAt"] is not None or (issue["trashed"] is not False and issue["trashed"] is not None)
            or _text(label) not in {_text(n["name"]) for n in _nodes(issue["labels"])}
            or "blocks" in {_text(r["type"]).strip().lower() for r in _nodes(issue["inverseRelations"])}):
        raise RuntimeError("Linear scope changed or blocked")
    assignee = issue["assignee"]
    summary = {"state": _text(issue["state"]["name"]), "updatedAt": _text(issue["updatedAt"]),
               "assigneeId": None if assignee is None else _text(assignee["id"])}
    return summary, issue


def read(identifier, uuid, team_id, project_id, label):
    """Return only current workflow state, revision and assignee ID."""
    try:
        return _snapshot(identifier, uuid, team_id, project_id, label)[0]
    except (KeyError, TypeError):
        raise RuntimeError("Incomplete Linear issue") from None


def settle(identifier, uuid, team_id, project_id, label, previous):
    """Compare immediately before the single write. Linear does not lock the read."""
    scope = identifier, uuid, team_id, project_id, label
    try:
        current, issue = _snapshot(*scope)
        if current != previous or current["state"] != "In Review" or current["assigneeId"] is not None:
            raise RuntimeError("Linear review state, revision or owner changed")
        done, = [_text(s["id"]) for s in _nodes(issue["team"]["states"])
                 if s["name"] == "Done" and s["type"] == "completed"]
    except (KeyError, TypeError, ValueError):
        raise RuntimeError("Incomplete issue or ambiguous Done state") from None

    try:
        result = _request(_UPDATE, id=uuid, state=done)["issueUpdate"]
        if (result["success"] is True and result["issue"]["id"] == uuid
                and result["issue"]["state"]["id"] == done):
            after, observed = _snapshot(*scope)
            if (after["state"] == "Done" and observed["state"]["id"] == done
                    and after["assigneeId"] is None and after["updatedAt"] != current["updatedAt"]):
                return after
    except (KeyError, TypeError, RuntimeError):
        pass
    raise RuntimeError("Linear settlement uncertain. Reconcile the original before any further write")
