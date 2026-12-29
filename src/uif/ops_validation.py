"""Closed, input-only checks. This module has no dispatcher or destination handle."""

from mcp import types

from .ops_admin import DEFINITIONS
from .ops_auth import ADMIN_OPERATIONS, CONFIRMATIONS
from .ops_core import Core, validate

# The private confirmation endpoints must never receive a real secret through MCP.
PLACEHOLDER = "synthetic-confirmation-only"
CHECKS = {
    "validate_" + name: name
    for name in sorted(set(Core.specs) | {cap.value for cap in DEFINITIONS})
}


def validation_tool(name: str, models: dict) -> types.Tool:
    action = CHECKS[name]
    definition = DEFINITIONS.get(action)
    if definition:
        schema = {
            "type": "object",
            "properties": {key: field.schema() for key, field in definition.fields},
            "required": [key for key, field in definition.fields if not field.optional],
            "additionalProperties": False,
        }
    elif action in CONFIRMATIONS:
        schema = {
            "type": "object",
            "properties": {"confirmation": {"type": "string", "const": PLACEHOLDER}},
            "required": ["confirmation"],
            "additionalProperties": False,
        }
    else:
        schema = models[action].model_json_schema()
    return types.Tool(
        name=name,
        description=(
            f"Check {action} inputs only. Use synthetic examples, never credentials. "
            "Does not contact a destination, authorize, schedule or execute an action."
        ),
        inputSchema=schema,
        annotations=types.ToolAnnotations(
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )


def check_inputs(name: str, arguments: dict) -> dict:
    action = CHECKS[name]
    definition = DEFINITIONS.get(action)
    if definition:
        definition.validate(arguments)
    else:
        validate(Core.specs[action], arguments)
        if action in CONFIRMATIONS and arguments != {"confirmation": PLACEHOLDER}:
            raise ValueError("Only the synthetic confirmation placeholder is accepted")
    return {
        "capability": action,
        "inputs_valid": True,
        "target_verified": False,
        "authorized": False,
        "executed": False,
        "administrative": bool(definition) or action in ADMIN_OPERATIONS,
        "independent_owner_required": bool(definition and definition.local_only),
    }
