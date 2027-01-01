"""Owner-authorized stage metadata for the pinned, signed observation route."""

from datetime import UTC, datetime
from hashlib import sha256
import json

from .engine import require
from .ops_binding import _target
from .ops_connector import _read
from .ops_history import _id
from .ops_requests import canonical


def _unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def retained_scope(core, path, port, options, stop, target):
    """Bind the loaded caller, manager target and existing grants on every page."""
    from .route_change import _closed

    expected = dict(options, port=port, release=core.revision)
    identity = {k: options[k] for k in ("issuer", "audience", "origin", "email")}
    principal = sha256(canonical(identity).encode()).hexdigest()
    root = path.parent

    def read(name):
        return json.loads(_read(root / name, 65536), object_pairs_hook=_unique)

    def authorize(pin):
        _target(target)
        require(not stop.is_set() and not core.standby and core.history._journal == core.journal)
        require(core.revision == target["revision"] and core.sources.root == root)
        require(core.project["enrolled"] is True
                and core.project["repository"] == target["repository"] == "maldous/uif")
        require(not {"request_tools", "draft_tools", "qualification"}.intersection(options))
        require(canonical(read(path.name)) == canonical(expected))
        _closed(root / "operations-window.json")
        config = core.sources._config()
        require(read("sources.json") == config and config["acceptance"]["target"] == target)
        require(read("operations-destination.json")["target"] == target)
        require(core.sources._target(target) == target)
        grant = read("operations-retained.json")
        require(type(grant) is dict and grant.keys() == {
            "purpose", "principal", "connector", "target", "workspace", "project", "journal",
            "expires", "items"
        })
        require(canonical(read("mcp-connector.json")) == canonical(pin)
                and grant["connector"] == sha256(canonical(pin).encode()).hexdigest())
        require(grant["purpose"] == "retained-worker-stage" and grant["principal"] == principal)
        require(grant["target"] == target and grant["project"] == core.project["id"])
        linear = config["linear"]
        require(_id(grant["workspace"]) and grant["workspace"] == linear["workspace"])
        binding = linear["grants"][grant["project"]]
        require(binding["enrolled"] is True and binding["repository"] == target["repository"])
        require(datetime.now(UTC) < datetime.fromisoformat(grant["expires"])
                <= datetime.fromisoformat(config["expires"]))
        require(type(grant["items"]) is list and all(type(row) is list for row in grant["items"]))
        return grant["journal"], grant["project"], tuple(tuple(row) for row in grant["items"])

    return authorize


def verify_originals(db, generation, project, allowed, rows):
    """Check project and issue custody in the same snapshot as the source events."""
    require(_id(generation) and _id(project))
    seen = set()
    for seq, at, op, raw in rows:
        _, operation, issue, digest = allowed[seq]
        require(digest == sha256(canonical([seq, at, op, raw]).encode()).hexdigest())
        event = json.loads(raw, object_pairs_hook=_unique)
        require(op == operation and event["generation"] == generation and event["issue"] == issue)
        if (issue, op) in seen:
            continue
        fields = db.execute(
            "select j.key,j.value from operations o, json_each(o.body) j "
            "where o.id=? and j.key in ('id','op','owner','origin_project')", (issue,),
        ).fetchall()
        require(len(fields) == 4 and dict(fields) == {
            "id": issue, "op": op, "owner": generation, "origin_project": project,
        })
        seen.add((issue, op))
