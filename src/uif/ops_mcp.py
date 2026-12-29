"""Official SDK transport for machine-scoped operations tools."""

import logging
from contextlib import asynccontextmanager
from contextvars import ContextVar

from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse

from uif.ops_auth import ADMIN_OPERATIONS, permitted
from uif.ops_validation import CHECKS, check_inputs, validation_tool

# Each entry has a bounded target in the coordinator or an enrolled read source.
# New core operations do not automatically become MCP tools.
_READS = frozenset(
    {
        "get_system_status",
        "list_projects",
        "get_project_status",
        "list_operations",
        "get_provider_capacity",
        "get_history",
        "compare_history_releases",
        "get_health_report",
        "get_operation_timeline",
        "get_issue_status",
        "search_logs",
        "inspect_error",
        "get_integrations",
        "get_sentry",
        "get_workflow_results",
        "get_deployment_evidence",
        "get_acceptance",
        "get_pull_request",
        "inspect_diff",
        "list_files",
        "read_file",
        "get_file_history",
    }
)


def _allowed(actor: dict, name: str) -> bool:
    return (
        name not in ADMIN_OPERATIONS
        and (
            name in _READS
            or (
                name == "ask"
                and (not actor.get("remote") or actor.get("local_guide") is True)
            )
        )
        and permitted(actor, name)
    )


def _validation_allowed(request: Request, actor: dict, name: str) -> bool:
    return (
        name in CHECKS
        and actor.get("role") == "admin"
        and actor.get("human") is False
        and not actor.get("remote")
        and name in actor["scopes"]
        and request.client is not None
        and request.client.host == "127.0.0.1"
        and request.url.hostname in {"127.0.0.1", "localhost"}
    )


def _annotations(name: str) -> types.ToolAnnotations:
    # Private ask may advance a conversation and send evidence to a provider.
    read = name in _READS
    return types.ToolAnnotations(
        readOnlyHint=read,
        destructiveHint=False,
        idempotentHint=read,
        openWorldHint=not read,
    )


_PRIVATE_REQUEST = ContextVar("uif_operations_mcp_request", default=False)
_SDK_LOGS = (
    "mcp.server.lowlevel.server",
    "mcp.server.streamable_http",
    "mcp.server.streamable_http_manager",
    "mcp.server.transport_security",
    "mcp.server.session",
    "mcp.shared.session",
)


class OperationsMCP:
    """A stateless endpoint checks the active bearer on every request and tool call."""

    def __init__(
        self,
        models,
        machine_actor,
        invoke,
        *,
        hosts,
        origins,
        max_body,
        private_validation=False,
        drafts=None,
        requests=None,
        invoke_request=None,
    ):
        self._machine_actor = machine_actor
        server = Server("UIF Operations", version="1.0.0")

        def scoped_names(actor, binding):
            if (
                binding
                and actor
                and actor.get("remote") is True
                and actor.get("actor") == "morgan"
                and actor.get("role") == "operator"
                and actor.get("human") is False
            ):
                return set(binding.names).intersection(actor["scopes"])
            return set()

        @server.list_tools()
        async def list_tools() -> list[types.Tool]:
            request = server.request_context.request
            actor = await machine_actor(request)
            if actor is None:
                return []
            return (
                [
                    types.Tool(
                        name=name,
                        description=name.replace("_", " ").capitalize(),
                        inputSchema=model.model_json_schema(),
                        annotations=_annotations(name),
                    )
                    for name, model in models.items()
                    if _allowed(actor, name)
                ]
                + [
                    validation_tool(name, models)
                    for name in CHECKS
                    if private_validation and _validation_allowed(request, actor, name)
                ]
                + (
                    [
                        tool
                        for tool in requests.tools()
                        if tool.name in scoped_names(actor, requests)
                    ]
                    if requests
                    else []
                )
                + (
                    [
                        tool
                        for tool in drafts.tools()
                        if tool.name in scoped_names(actor, drafts)
                    ]
                    if drafts
                    else []
                )
            )

        @server.call_tool(validate_input=False)
        async def call_tool(name: str, arguments: dict) -> dict | types.CallToolResult:
            # The shared dispatcher validates strict types and suppresses raw input in errors.
            request = server.request_context.request
            actor = await machine_actor(request)
            if name in scoped_names(actor, requests):
                try:
                    return await invoke_request(name, arguments)
                except Exception:
                    return self._error(
                        "Owner request unavailable. Check scope and reuse the original request ID on retry."
                    )
            if name in scoped_names(actor, drafts):
                try:
                    return drafts.compose(name, arguments)
                except (ValueError, TypeError, OverflowError, RecursionError):
                    return self._error("Invalid UIF draft inputs")
            if (
                actor is not None
                and private_validation
                and _validation_allowed(request, actor, name)
            ):
                try:
                    return check_inputs(name, arguments)
                except (ValueError, TypeError, OverflowError, RecursionError):
                    return self._error("Invalid operation inputs")
            if actor is None or name not in models or not _allowed(actor, name):
                return self._error("Operation is outside the machine token's scope")
            try:
                return await invoke(actor, name, arguments)
            except HTTPException as exc:
                return self._error(exc.detail)
            except Exception:  # noqa: BLE001 - The SDK otherwise reports arbitrary exception messages.
                return self._error("Operation failed")

        self.manager = StreamableHTTPSessionManager(
            server,
            stateless=True,
            json_response=True,
            max_request_body_size=max_body,
            security_settings=TransportSecuritySettings(
                enable_dns_rebinding_protection=True,
                allowed_hosts=sorted(hosts),
                allowed_origins=sorted(origins),
            ),
        )

    @staticmethod
    def _error(message: str) -> types.CallToolResult:
        return types.CallToolResult(
            isError=True,
            content=[types.TextContent(type="text", text=message)],
        )

    @asynccontextmanager
    async def run(self):
        # The SDK can include supplied names and validation values in its diagnostics.
        # Filter only calls on this listener, retaining logging for other SDK users.
        loggers = [logging.getLogger(name) for name in _SDK_LOGS]

        def outside_private_request(_record: logging.LogRecord) -> bool:
            return not _PRIVATE_REQUEST.get()

        for logger in loggers:
            logger.addFilter(outside_private_request)
        try:
            async with self.manager.run():
                yield
        finally:
            for logger in loggers:
                logger.removeFilter(outside_private_request)

    async def __call__(self, scope, receive, send) -> None:
        request = Request(scope, receive)
        if await self._machine_actor(request) is None:
            response = JSONResponse(
                {"detail": "Machine authentication required"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
            await response(scope, receive, send)
            return
        if request.method == "POST":
            body = await request.body()
            try:
                message = types.JSONRPCMessage.model_validate_json(body).root
                if isinstance(message, types.JSONRPCRequest):
                    types.ClientRequest.model_validate(
                        message.model_dump(
                            by_alias=True, mode="json", exclude_none=True
                        )
                    )
                elif isinstance(message, types.JSONRPCNotification):
                    types.ClientNotification.model_validate(
                        message.model_dump(
                            by_alias=True, mode="json", exclude_none=True
                        )
                    )
            except ValueError:
                response = JSONResponse(
                    {
                        "jsonrpc": "2.0",
                        "id": None,
                        "error": {"code": -32600, "message": "Invalid MCP request"},
                    },
                    status_code=400,
                )
                await response(scope, receive, send)
                return

            async def replay():
                nonlocal body
                if body is None:
                    return await receive()
                payload, body = body, None
                return {"type": "http.request", "body": payload, "more_body": False}
        else:
            replay = receive
        token = _PRIVATE_REQUEST.set(True)
        try:
            await self.manager.handle_request(scope, replay, send)
        finally:
            _PRIVATE_REQUEST.reset(token)
