"""MCP SDK transport lifecycle and explicit per-agent visibility."""
from __future__ import annotations

import asyncio
import json
import os
import re
from contextlib import asynccontextmanager, AsyncExitStack
from datetime import timedelta

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

# Parity with Weaver's MCP capture: oversized tool output is capped, with the full
# payload spilled to disk when a workdir is available for the read_file pointer.
_MAX_RESULT = 30_000


def runtime_tool_name(server: str, tool: str) -> str:
    name = f"mcp__{server}__{tool}"
    if not re.fullmatch(r'[A-Za-z0-9_-]+', tool) or len(name) > 200:
        raise ValueError('MCP tool name is not supported')
    if len(name) > 64:
        import hashlib
        name = name[:47] + '_' + hashlib.sha256(name.encode()).hexdigest()[:16]
    return name


def _capped(text: str, workdir, label: str):
    if len(text) <= _MAX_RESULT:
        return text
    if workdir:
        from .tools._spill import spill
        return spill(text, workdir, label)
    return text[:_MAX_RESULT] + f"\n…[truncated; full output was {len(text)} chars]"


def _env(refs):
    values = {}
    for key, ref in refs.items():
        if ref not in os.environ:
            raise ValueError('MCP credential environment variable is not set')
        values[key] = os.environ[ref]
    return values


@asynccontextmanager
async def session(server, *, env=None, cwd=None):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from mcp.client.streamable_http import streamablehttp_client
    from mcp.client.sse import sse_client
    async with AsyncExitStack() as stack:
        if server['transport'] == 'stdio':
            # Do not inherit provider credentials into third-party subprocesses.
            params = StdioServerParameters(command=server['command'], args=server['args'], env={**_env(server['env_refs']), **(env or {})}, cwd=cwd)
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


class DeferredGate:
    """MCP servers locked until the agent loads the providing skill (Weaver-style defer).

    Every MCP tool is attached with a single-argument payload placeholder — real
    schemas never enter the prompt. Locked servers' tools stay unbound (hidden)
    and reject calls until unlock() marks their server; the skill meta-tool calls
    unlock() when the agent loads a skill whose frontmatter declares these servers.
    """

    def __init__(self, server_keys):
        self.locked = set(server_keys)

    def unlock(self, server_keys):
        self.locked.difference_update(server_keys)


def _arg_docs(schema, cap: int = 1800) -> str:
    """Compact argument documentation derived from an MCP tool's input schema.

    Weaver hides MCP schemas entirely, so the tool description carries this
    doc; the providing skill remains the authoritative, detailed reference.
    """
    if not isinstance(schema, dict):
        return ''
    lines = []
    for name, spec in (schema.get('properties') or {}).items():
        if not isinstance(spec, dict):
            continue
        typ = spec.get('type', 'any')
        if isinstance(typ, list):
            typ = '/'.join(str(t) for t in typ)
        req = 'required' if name in (schema.get('required') or []) else 'optional'
        desc = str(spec.get('description') or '').strip().replace('\n', ' ')
        if len(desc) > 300:
            desc = desc[:300] + '…'
        line = f'- {name} ({typ}, {req})'
        default = spec.get('default')
        if default is not None:
            line += f' [default: {default}]'
        if desc:
            line += f': {desc}'
        lines.append(line)
    text = '\n'.join(lines)
    if len(text) > cap:
        text = text[:cap] + '\n…(argument list truncated; load the providing skill for full details)'
    return text


class _PayloadInput(BaseModel):
    """Arguments for an MCP tool, delivered as one JSON string."""

    payload: str = Field(description='JSON string containing all of this tool\'s arguments, '
                                     'e.g. "{\\"url\\": \\"https://example.com\\"}".')


async def attach(stack, servers, *, browser=None, workdir=None, gate=None):
    result = []
    for server in servers:
        from .browser_runtime import managed_browser
        owned_browser = browser if managed_browser(server) else None
        if managed_browser(server):
            from .config import CONFIG
            if browser is None or not CONFIG.browser_enabled:
                continue
            server = browser.server(server)
        async with asyncio.timeout(server['timeout_seconds']):
            client = await stack.enter_async_context(session(server,
                env=owned_browser.environment() if owned_browser else None,
                cwd=str(owned_browser.workdir) if owned_browser else None))
            definitions = await listed(client)
        used = {'value': False}
        if owned_browser:
            async def save(bound=client, owner=owned_browser, flag=used):
                if flag['value']:
                    await owner.save_mcp(bound)
            stack.push_async_callback(save)
        for definition in definitions:
            name = runtime_tool_name(server['key'], definition.name)
            docs = _arg_docs(definition.inputSchema)
            def factory(bound_client, tool_name, timeout, owner=owned_browser, flag=used,
                        gate=gate, server_key=server['key'], docs=docs):
                async def call(payload: str = ''):
                    if gate and server_key in gate.locked:
                        return ("Error: this tool is locked — load the skill that provides it "
                                "first by calling the skill tool with its name.")
                    try:
                        arguments = json.loads(payload)
                    except (TypeError, json.JSONDecodeError) as error:
                        return (f"Error: payload must be a JSON string of named arguments, "
                                f"got {payload!r} ({error}). Expected arguments:\n{docs or '(none)'}")
                    if not isinstance(arguments, dict):
                        return (f"Error: payload must be a JSON object of named arguments, got "
                                f"{type(arguments).__name__}. Expected arguments:\n{docs or '(none)'}")
                    if owner:
                        await owner.guard(tool_name, arguments)
                        if tool_name == 'browser_close':
                            if flag['value']:
                                await owner.save_mcp(bound_client)
                            flag['value'] = False
                        else:
                            flag['value'] = True
                    async with asyncio.timeout(timeout):
                        response = await bound_client.call_tool(tool_name, arguments)
                        if owner:
                            return owner.result(response)
                        data = response.model_dump(mode='json', exclude_none=True)
                        text = json.dumps(data, ensure_ascii=False)
                        return data if len(text) <= _MAX_RESULT else _capped(
                            text, workdir, f"mcp-{tool_name[:24]}")
                return call
            description = (definition.description or definition.name).strip()
            if docs:
                description += ('\n\nCall with a single "payload" argument: a JSON string of this '
                                'tool\'s named arguments. Expected arguments:\n' + docs)
            result.append(StructuredTool(name=name, description=description,
                args_schema=_PayloadInput, coroutine=factory(client, definition.name, server['timeout_seconds'])))
    return result
