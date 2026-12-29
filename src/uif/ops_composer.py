"""Native Linear issue composition under the selected, verified enrollment."""

from dataclasses import dataclass
from hashlib import sha256

from .ops_controls import EffectReceipt, Intent, _encoded, issue_arguments
from .tracker import (
    _ISSUE,
    LinearConflict,
    LinearError,
    LinearUncertain,
    _field,
    _id,
    _issue_record,
    _related_id,
    _timestamp,
    _uuid,
)


@dataclass(frozen=True)
class CreationTarget:
    binding: dict
    actor_id: str
    generation: str
    cutoff: str


class LinearComposer:
    """Use the trusted native client and current coordinator-supplied target resolver."""

    def __init__(self, client, resolve_target):
        self._client = client
        self._resolve_target = resolve_target

    def _target(self, actor, project, *, validate=True):
        target = self._resolve_target(actor, project)
        if not isinstance(target, CreationTarget) or not target.generation:
            raise PermissionError("No active Linear target for this actor and project")
        binding = target.binding
        if (
            _uuid(target.actor_id) != binding["viewer_id"]
            or target.actor_id not in binding["creator_ids"]
            or project not in {binding["project_id"], binding["project_name"]}
        ):
            raise PermissionError(
                "Browser actor does not match the authorized native creator"
            )
        _timestamp(target.cutoff)
        if validate:
            self._client.validate(binding)
        return target

    def _label(self, binding, identity):
        data, _ = self._client._query(
            "ComposerLabel",
            "$id: String!",
            "issueLabel(id: $id) { id name archivedAt isGroup team { id } "
            "parent { id archivedAt groupType } }",
            {"id": _uuid(identity)},
            binding,
            check_team=True,
        )
        label = _field(data, "issueLabel")
        parent = _field(label, "parent")
        team = _related_id(label, "team", optional=True)
        if (
            _id(label) != identity
            or _field(label, "archivedAt") is not None
            or _field(label, "isGroup") is not False
            or team not in {None, binding["team_id"]}
            or (parent is not None and _field(parent, "archivedAt") is not None)
        ):
            raise LinearConflict("Label is outside the active Linear team or workspace")
        return {
            "id": identity,
            "name": _field(label, "name"),
            "parent": _related_id(label, "parent", optional=True),
            "group_type": _field(parent, "groupType") if parent is not None else None,
            "team": team,
        }

    @staticmethod
    def _base(target):
        binding = target.binding
        return {
            "workspace": _uuid(binding["workspace_id"]),
            "team": _uuid(binding["team_id"]),
            "project": _uuid(binding["project_id"]),
            "creator": target.actor_id,
            "generation": target.generation,
            "cutoff": target.cutoff,
            "enrollment": sha256(_encoded(binding).encode()).hexdigest(),
        }

    def _plan(self, target, args):
        if args["dependencies"]:
            raise ValueError(
                "This native creation route cannot atomically attach blocker relations"
            )
        binding = target.binding
        labels = [self._label(binding, identity) for identity in args["labels"]]
        groups = [
            label["parent"]
            for label in labels
            if label["parent"] is not None and label["group_type"] != "multiSelect"
        ]
        if len(set(groups)) != len(groups):
            raise LinearConflict(
                "Select at most one label per group for issue creation"
            )
        parent = None
        if args.get("parent"):
            parent = self._client.get_issue(binding, _uuid(args["parent"]))
            if parent["archived"] or parent["project_id"] != binding["project_id"]:
                raise LinearConflict("Parent is outside the active Linear project")
        description = args["description"]
        if args.get("acceptance"):
            description += "\n\n## Acceptance criteria\n\n" + args["acceptance"]
        if args.get("qualification"):
            description += "\n\n## Qualification\n\n" + args["qualification"]
        description += "\n\nDestination: " + args["destination"]
        native = {
            "teamId": binding["team_id"],
            "projectId": binding["project_id"],
            "stateId": _uuid(binding["states"]["todo"]),
            "useDefaultTemplate": False,
            "title": args["title"],
            "description": description,
            "priority": args["priority"],
            "labelIds": [label["id"] for label in labels],
            "parentId": parent["id"] if parent else None,
            "assigneeId": None,
            "delegateId": None,
        }
        return {
            **self._base(target),
            "native": native,
            "labels": labels,
            "parent_revision": parent["updated_at"] if parent else None,
            "trigger": "May enter native Linear delivery on the next coordinator scan.",
        }

    def preview(self, actor: str, args: dict) -> dict:
        args = issue_arguments(args)
        return self._plan(self._target(actor, args["project"]), args)

    def _original(self, target, identity):
        binding = target.binding
        data, _ = self._client._query(
            "ComposerOriginal",
            "$where: IssueFilter!",
            f"""issues(first: 2, filter: $where, includeArchived: true) {{
                nodes {{ {_ISSUE} priority labels(first: 20) {{
                    nodes {{ id }} pageInfo {{ hasNextPage }}
                }} }} pageInfo {{ hasNextPage }}
            }}""",
            {"where": {"id": {"eq": _uuid(identity)}}},
            binding,
            check_team=True,
        )
        issues = _field(data, "issues")
        nodes = _field(issues, "nodes")
        if (
            not isinstance(nodes, list)
            or len(nodes) > 1
            or _field(_field(issues, "pageInfo"), "hasNextPage") is not False
        ):
            raise LinearConflict("Original Linear UUID lookup was ambiguous")
        if not nodes:
            return None
        node = nodes[0]
        record = _issue_record(node)
        if record["id"] != identity:
            raise LinearConflict(
                "Linear returned another issue for the original mutation UUID"
            )
        labels = _field(node, "labels")
        if _field(_field(labels, "pageInfo"), "hasNextPage") is not False:
            raise LinearConflict("Linear issue label readback was incomplete")
        record.update(
            priority=_field(node, "priority"),
            label_ids=sorted(_id(label) for label in _field(labels, "nodes")),
        )
        return record

    @staticmethod
    def _verified(intent, plan, record):
        if record is None:
            return None
        native = plan["native"]
        if (
            not record["archived"]
            and record["native_creation"]
            and record["id"] == intent.id
            and record["team_id"] == native["teamId"]
            and record["project_id"] == native["projectId"]
            and record["creator_id"] == plan["creator"]
            and record["parent_id"] == native["parentId"]
            and record["title"] == native["title"]
            and record["description"] == native["description"]
            and record["priority"] == native["priority"]
            and record["label_ids"] == sorted(native["labelIds"])
            and _timestamp(record["created_at"]) > _timestamp(plan["cutoff"])
        ):
            return EffectReceipt(intent.id, record["id"])
        raise LinearUncertain(
            "Original Linear issue exists but creation details differ"
        )

    def execute(self, intent: Intent, before_effect) -> EffectReceipt | None:
        if intent.action != "prepare_issue" or not isinstance(intent.target, dict):
            raise PermissionError("A verified issue preview is required")
        args = issue_arguments(intent.payload)
        target = self._target(intent.actor, args["project"])
        plan = self._plan(target, args)
        if intent.target != plan:
            raise LinearConflict(
                "The confirmed Linear destination or proposal has changed"
            )
        original = self._original(target, intent.id)
        if original is not None:
            # A pre-existing UUID blocks creation. No transport boundary was crossed here.
            raise LinearConflict("Original Linear mutation UUID already exists")
        if _timestamp(self._client.server_time(target.binding)) <= _timestamp(
            plan["cutoff"]
        ):
            raise LinearConflict(
                "Linear server time has not passed the activation boundary"
            )
        data, _ = self._client._request(
            """mutation ComposerCreate($input: IssueCreateInput!) {
                issueCreate(input: $input) { success issue { id } }
            }""",
            {"input": {"id": _uuid(intent.id), **plan["native"]}},
            write=True,
            before_transport=before_effect,
        )
        try:
            payload = _field(data, "issueCreate")
            if (
                _field(payload, "success") is not True
                or _id(_field(payload, "issue")) != intent.id
            ):
                raise LinearUncertain(
                    "Linear creation result did not match the original mutation UUID"
                )
        except LinearError:
            raise LinearUncertain(
                "Linear creation result did not match the original mutation UUID"
            ) from None
        return self._verified(intent, plan, self._original(target, intent.id))

    def readback(self, intent: Intent) -> EffectReceipt | None:
        """Inspect the original UUID after possible submission, even after later issue progression."""
        if intent.action != "prepare_issue" or not isinstance(intent.target, dict):
            raise PermissionError("Original verified issue preview is required")
        target = self._target(intent.actor, intent.target["project"], validate=False)
        # Enrollment may change after creation. Keep original identity and current read grant.
        base = self._base(target)
        if any(
            intent.target.get(key) != base[key]
            for key in ("workspace", "team", "project", "creator")
        ):
            raise LinearConflict(
                "Original Linear creation target differs from current read authority"
            )
        return self._verified(intent, intent.target, self._original(target, intent.id))
