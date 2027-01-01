"""Versioned, conservative host-code comparison for scoped acceptance evidence.

A match does not attest external connector bytes, runtime permissions, interpreter,
qualification inputs, third-party dependencies, actual outcomes or live identity.
Keep these explicit boundaries under review when moving logic between modules.
"""

import ast
import json
from functools import lru_cache
from hashlib import sha256
from importlib.resources import files
from zipfile import BadZipFile

# A blank selector covers the module. Otherwise bind a named definition,
# nested handler or one literal projection entry. Generated revision.py is
# intentionally separate from all claims.
_OFFLINE = dict.fromkeys(
    (
        "__init__",
        "service",
        "engine",
        "observability",
        "portfolio",
        "ops_bundle",
        "ops_runtime",
        "ops_core",
        "ops_http",
        "ops_auth",
        "ops_mcp",
        "ops_history",
        "ops_incidents",
        "ops_metrics",
        "ops_archive",
        "tracker",
        "linear_scope",
        "linear_grant",
        "parallel",
        "capacity",
        "deployment",
        "release",
        "rollout",
        "build",
        "scope",
        "ops_recovery",
        "ops_controls",
        "ops_requests",
        "ops_admin",
        "ops_drafts",
        "ops_validation",
        "ops_cli",
    ),
    "",
)
_REQUESTS = {
    "ops_requests": "ACTIONS TOOLS STATUS NEXT _ARCHIVE_NEXT REF canonical identifier "
    "Inbox.__init__ Inbox.submit Inbox.status Requests",
    "ops_admin": "",
    "ops_validation": "",
    "ops_drafts": "DRAFTS",
    "ops_controls": "_ISSUE_LIMITS _text issue_arguments private_directory private_file "
    "Controls.__init__ Controls._db",
    "ops_runtime": "remote_options _qualification",
    "route_change": "_closed",
    "ops_remote": "_configuration create_remote.record create_remote.invoke_request",
    "ops_connector": "backend.requests",
    "ops_mcp": "OperationsMCP.__init__ OperationsMCP._error _allowed _validation_allowed",
}
_SCOPES = {
    "D27": _OFFLINE,
    "morgan-29-inert-correspondence": _REQUESTS,
    "morgan-29-request-status": _REQUESTS,
    # The original event is independently checked by the receipt adapter.
    # Only the projection of that event is in scope here.
    "morgan-canceled-issue-readback": {
        "ops_core": "_READ:update.get_issue_status validate Core._read Core.operations Core.call",
        "ops_remote": "_PROJECTIONS.get_issue_status _project create_remote.invoke "
        "create_remote.call_admitted",
        "observability": "_ERRORS",
    },
    "morgan-ordinary-read-only": {
        "ops_auth": "permitted ADMIN_OPERATIONS CONFIRMATIONS ASK_EVIDENCE_SCOPES",
        "ops_runtime": "options remote_options _remote run _launch Listener",
        "ops_connector": "backend create verify_pin",
        "ops_remote": "",
        "ops_mcp": "",
        "ops_adapters": "ReadGrants",
        "ops_core": "_READ _READ:update _ADMIN _PREPARE _CONFIRM Core.__init__ Core.call",
        "ops_retained": "retained_scope verify_originals",
        "ops_binding": "_target",
    },
}


def _select(node, path):
    for part in path.split("."):
        if part.endswith(":update"):
            matches = [
                stmt.value
                for stmt in node.body
                if isinstance(stmt, ast.Expr)
                and isinstance(stmt.value, ast.Call)
                and isinstance(stmt.value.func, ast.Attribute)
                and stmt.value.func.attr == "update"
                and isinstance(stmt.value.func.value, ast.Name)
                and stmt.value.func.value.id == part.removesuffix(":update")
            ]
        elif isinstance(node, ast.Call):
            matches = [kw.value for kw in node.keywords if kw.arg == part]
        elif isinstance(node, ast.Dict):
            if any(not isinstance(key, ast.Constant) for key in node.keys):
                raise ValueError("Cannot resolve computed projection keys")
            matches = [
                value for key, value in zip(node.keys, node.values) if key.value == part
            ]
        elif isinstance(
            node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            matches = []
            for child in node.body:
                if isinstance(
                    child, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
                ):
                    if child.name == part:
                        matches.append(child)
                elif isinstance(child, ast.Assign) and any(
                    isinstance(t, ast.Name) and t.id == part for t in child.targets
                ):
                    matches.append(child.value)
        else:
            raise ValueError("Unsupported behavior input")
        if len(matches) != 1:
            raise ValueError("Missing or ambiguous behavior input")
        node = matches[0]
    return node


@lru_cache(maxsize=128)
def _semantic_digest(source: bytes, selector: str, *, initializer: bool) -> str:
    # Cache by exact bytes, never by filename, revision or criterion.
    tree = ast.parse(source)
    # Parsing alone accepts invalid nonlocal declarations and top-level returns.
    compile(tree, "<behavior>", "exec", dont_inherit=True)
    for node in ast.walk(tree):
        if (
            isinstance(
                node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
            )
            and ast.get_docstring(node, clean=False) is not None
        ):
            del node.body[0]
    if not tree.body and not initializer:
        raise ValueError("Missing implementation")
    nodes = [_select(tree, path) for path in selector.split()] if selector else [tree]
    values = [ast.dump(node, include_attributes=False) for node in nodes]
    return sha256(json.dumps([selector, values]).encode()).hexdigest()


def behavior(criterion: str) -> str:
    """Hash the current package's scoped Python ASTs, or refuse incomplete input."""
    if not isinstance(criterion, str) or criterion not in _SCOPES:
        raise ValueError("Unsupported behavior criterion")
    root = files(__package__)
    entries = []
    for module, selector in sorted(_SCOPES[criterion].items()):
        name = module + ".py"
        try:
            source = root.joinpath(name).read_bytes()
            if not source.strip():
                raise ValueError("Empty module")
            digest = _semantic_digest(
                source, selector, initializer=module == "__init__"
            )
            entries.append((name, digest))
        except (BadZipFile, OSError, LookupError, SyntaxError, ValueError) as exc:
            raise ValueError(f"Cannot fingerprint {name}") from exc
    payload = ["uif-host-ast-v2", criterion, entries]
    return sha256(json.dumps(payload, separators=(",", ":")).encode()).hexdigest()
