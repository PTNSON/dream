"""MCP SDK transport lifecycle and explicit per-agent visibility."""
from __future__ import annotations

import asyncio
import os
import re
from contextlib import asynccontextmanager, AsyncExitStack
from datetime import timedelta

from langchain_core.tools import StructuredTool


def _env(refs):
    values = {}
    for key, ref in refs.items():
        if ref not in os.environ:
            raise ValueError('MCP credential environment variable is not set')
        values[key] = os.environ[ref]
    return values


@asynccontextmanager
async def session(server):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from mcp.client.streamable_http import streamablehttp_client
    from mcp.client.sse import sse_client
    async with AsyncExitStack() as stack:
        if server['transport'] == 'stdio':
            # Do not inherit provider credentials into third-party subprocesses.
            params = StdioServerParameters(command=server['command'], args=server['args'], env=_env(server['env_refs']))
            log = stack.enter_context(open(os.devnull, 'w'))
            streams = await stack.enter_async_context(stdio_client(params, errlog=log))
        elif server['transport'] == 'http':
            streams = await stack.enter_async_context(streamablehttp_client(
                server['url'], headers=_env(server['header_refs']), timeout=timedelta(seconds=server['timeout_seconds'])))
        else:
            streams = await stack.enter_async_context(sse_client(
                server['url'], headers=_env(server['header_refs']), timeout=server['timeout_seconds']))
        client = await stack.enter_async_context(ClientSession(streams[0], streams[1],
            read_timeout_seconds=timedelta(seconds=server['timeout_seconds'])))
        await client.initialize()
        yield client


async def listed(client):
    tools, cursor, seen = [], None, set()
    for _ in range(100):
        page = await client.list_tools(cursor=cursor)
        tools.extend(page.tools)
        cursor = page.nextCursor
        if not cursor:
            return tools
        if cursor in seen:
            raise ValueError('MCP tool pagination repeated a cursor')
        seen.add(cursor)
    raise ValueError('MCP tool list exceeds 100 pages')


async def discover(server):
    async with asyncio.timeout(server['timeout_seconds']):
        async with session(server) as client:
            return [{'name': t.name, 'description': t.description or '', 'inputSchema': t.inputSchema}
                    for t in await listed(client)]


async def attach(stack, servers):
    result = []
    for server in servers:
        async with asyncio.timeout(server['timeout_seconds']):
            client = await stack.enter_async_context(session(server))
            definitions = await listed(client)
        for definition in definitions:
            name = f"mcp__{server['key']}__{definition.name}"
            if not re.fullmatch(r'[A-Za-z0-9_-]+', definition.name) or len(name) > 200:
                raise ValueError('MCP tool name is not supported')
            if len(name) > 64:
                import hashlib
                name = name[:47] + '_' + hashlib.sha256(name.encode()).hexdigest()[:16]
            def factory(bound_client, tool_name, timeout):
                async def call(**arguments):
                    async with asyncio.timeout(timeout):
                        response = await bound_client.call_tool(tool_name, arguments)
                        return response.model_dump(mode='json', exclude_none=True)
                return call
            result.append(StructuredTool(name=name, description=definition.description or definition.name,
                args_schema=definition.inputSchema, coroutine=factory(client, definition.name, server['timeout_seconds'])))
    return result
