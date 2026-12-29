"""Local synthetic input checks only. No application, token, network or executor."""

import asyncio
import logging

from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from uif.ops_core import Core
from uif.ops_http import _call_models
from uif.ops_validation import CHECKS, check_inputs, validation_tool

server = Server("UIF input validation only")
models = _call_models(Core.specs)


@server.list_tools()
async def tools():
    return [validation_tool(name, models) for name in CHECKS]


@server.call_tool(validate_input=False)
async def call(name, arguments):
    try:
        return check_inputs(name, arguments)
    except (KeyError, ValueError, TypeError, OverflowError, RecursionError):
        return types.CallToolResult(
            isError=True,
            content=[types.TextContent(type="text", text="Invalid operation inputs")],
        )


async def main():
    logging.disable(logging.CRITICAL)
    async with stdio_server() as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
