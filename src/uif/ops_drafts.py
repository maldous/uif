"""UIF-only review documents. No storage, dispatcher or permission to act."""

import json
import re


from .ops_admin import DEFINITIONS

# Review additions explicitly. Local recovery and confirmations have no draft route.
DRAFTS = {
    "draft_" + name: DEFINITIONS[name]
    for name in (
        "prepare_issue",
        "prepare_configuration_change",
        "prepare_repair",
        "request_reconciliation",
        "drain_delivery",
        "pause_delivery",
        "resume_authorized_delivery",
        "restart_uif",
        "shutdown_uif",
        "set_delivery_concurrency_limit",
        "reconnect_failed_integration",
        "extend_provider_cooldown",
        "enforce_zero_provider_budget",
        "roll_out_verified_release",
        "roll_back_verified_release",
        "verify_archive_retention",
        "record_uat_review",
        "withdraw_public_snapshot",
        "rotate_machine_credential",
        "revoke_machine_credential",
        "revoke_browser_session",
        "remove_operator_permission",
        "disconnect_mcp_route",
        "propose_evidence_bound_repair",
        "schedule_read_only_health_checks",
    )
}


class Drafts:
    def __init__(self, names, project, revision):
        if (
            type(names) is not list
            or not names
            or any(
                type(n) is not str or n not in DRAFTS or DRAFTS[n].local_only
                for n in names
            )
            or len(set(names)) != len(names)
            or project.get("repository") != "maldous/uif"
            or project.get("enrolled") is not True
            or not isinstance(project.get("id"), str)
            or not project["id"]
            or not re.fullmatch("[a-f0-9]{40}", revision)
        ):
            raise ValueError("Invalid UIF draft binding")
        self.names = tuple(names)
        self.project = project["id"]
        self.revision = revision

    def tools(self):
        from mcp import types

        for name in self.names:
            definition = DRAFTS[name]
            properties = {k: f.schema() for k, f in definition.fields}
            if "project" in properties:
                properties["project"]["const"] = "UIF"
            yield types.Tool(
                name=name,
                description=(
                    f"Compose a UIF {definition.capability.value} request for private human review. "
                    "Use opaque references only, never secrets. Returns an unverified draft. "
                    "Does not submit, confirm, or execute."
                ),
                inputSchema={
                    "type": "object",
                    "properties": properties,
                    "required": [k for k, f in definition.fields if not f.optional],
                    "additionalProperties": False,
                },
                annotations=types.ToolAnnotations(
                    readOnlyHint=True,
                    destructiveHint=False,
                    idempotentHint=True,
                    openWorldHint=False,
                ),
            )

    def compose(self, name, arguments):
        if name not in self.names:
            raise ValueError("Unknown UIF draft")
        definition = DRAFTS[name]
        definition.validate(arguments)
        if arguments.get("project", "UIF") != "UIF":
            raise ValueError("Wrong project")
        document = {
            "format": "uif-review-v1",
            "project": self.project,
            "revision": self.revision,
            "capability": definition.capability.value,
            "arguments": arguments,
        }
        encoded = json.dumps(document, sort_keys=True)
        if len(encoded) > 30000:
            raise ValueError("Draft exceeds review limit")
        return {
            "review_document": encoded,
            "target_verified": False,
            "authorized": False,
            "submitted": False,
            "executed": False,
        }


def review(raw, project, revision):
    """Reconstruct a canonical untrusted proposal. Never infer its author."""
    if type(raw) is not str or len(raw) > 30000:
        raise ValueError("Invalid draft")
    data = json.loads(raw)
    if type(data) is not dict or type(data.get("capability")) is not str:
        raise ValueError("Invalid draft")
    name = "draft_" + data["capability"]
    binding = Drafts([name], project, revision)
    result = binding.compose(name, data.get("arguments"))
    if result.pop("review_document") != raw:
        raise ValueError("Mismatched draft")
    definition = DRAFTS[name]
    return dict(
        **result,
        **data,
        owner=definition.owner.value,
        required_permission=definition.required_permission,
        risk=definition.risk,
        target=definition.target,
        readback=definition.readback,
        rollback=definition.rollback,
    )
