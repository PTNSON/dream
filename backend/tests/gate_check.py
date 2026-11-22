"""Provider-free check of the MCP defer gate and payload placeholder: locked
tools reject calls until the providing skill unlocks them, and unlocked calls
take a single JSON-string payload. Run inside the stack (compose run dream)."""
from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack

from dream.mcp_runtime import DeferredGate, attach

SERVER = {'key': 'recon', 'name': 'Pentest Recon', 'transport': 'http',
          'url': 'http://pentest-recon:8001/mcp', 'env_refs': {}, 'header_refs': {},
          'timeout_seconds': 300, 'enabled': True}


async def main():
    gate = DeferredGate(['recon'])
    async with AsyncExitStack() as stack:
        tools = await attach(stack, [SERVER], gate=gate)
        by_name = {t.name: t for t in tools}
        run, probe = 'mcp__recon__run_command', 'mcp__recon__httpx_probe'
        assert run in by_name and probe in by_name, sorted(by_name)
        # placeholder schema: exactly one payload argument
        schema = by_name[probe].get_input_schema().model_json_schema()
        assert schema['properties']['payload']['type'] == 'string', schema
        locked = await by_name[run].coroutine(payload='{"command": "echo should-not-run"}')
        assert 'locked' in str(locked).lower(), locked
        print('locked call blocked:', str(locked)[:100])
        gate.unlock(['recon'])
        bad = await by_name[run].coroutine(payload='not-json')
        assert 'payload must be a JSON string' in str(bad), bad
        print('bad payload rejected:', str(bad)[:100])
        opened = await by_name[run].coroutine(payload='{"command": "echo gate-open"}')
        assert 'gate-open' in str(opened), opened
        print('unlocked call works:', str(opened)[:160])
        print('GATE CHECK PASS')


if __name__ == '__main__':
    asyncio.run(main())
