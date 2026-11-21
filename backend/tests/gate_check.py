"""Provider-free check of the MCP defer gate: locked tools reject calls until
the providing skill unlocks them. Run inside the stack (compose run dream)."""
from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack

from dream.mcp_runtime import DeferredGate, attach

SERVER = {'key': 'pentest-tools', 'name': 'Pentest Tools', 'transport': 'http',
          'url': 'http://pentest-tools:8001/mcp', 'env_refs': {}, 'header_refs': {},
          'timeout_seconds': 300, 'enabled': True}


async def main():
    gate = DeferredGate(['pentest-tools'])
    async with AsyncExitStack() as stack:
        tools = await attach(stack, [SERVER], gate=gate)
        by_name = {t.name: t for t in tools}
        run, probe = 'mcp__pentest-tools__run_command', 'mcp__pentest-tools__httpx_probe'
        assert run in by_name and probe in by_name, sorted(by_name)
        locked = await by_name[run].coroutine(command='echo should-not-run')
        assert 'locked' in str(locked).lower(), locked
        print('locked call blocked:', str(locked)[:100])
        gate.unlock(['pentest-tools'])
        opened = await by_name[run].coroutine(command='echo gate-open')
        assert 'gate-open' in str(opened), opened
        print('unlocked call works:', str(opened)[:160])
        print('GATE CHECK PASS')


if __name__ == '__main__':
    asyncio.run(main())
