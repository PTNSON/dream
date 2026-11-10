"""Real Chromium/CLI/MCP against a local SPA, with an isolated DB and no provider calls."""
import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import replace
import json
import os
from pathlib import Path
import shlex
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from dream.browser_runtime import BrowserRun
from dream.agent_logging import invoke_agent
from dream.config import CONFIG
from dream.mcp_runtime import attach
from dream.proxy import start_proxy, stop_proxy
from dream.proxy import proxy_httpx
from dream.registry import BindingsInput
from dream.tools.skill import make_skill_tools
from dream.tools.shell import make_shell_tools
from test_registry import RegistryPostgresTests
from test_reporter import ScriptedChatModel


class HoldingBrowserModel(ScriptedChatModel):
    waiting: object

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
        if self.responses:
            return self._generate(messages, stop=stop, run_manager=run_manager, **kwargs)
        self.waiting.set()
        await asyncio.sleep(3600)


class BrowserSkillTests(unittest.IsolatedAsyncioTestCase):
    async def test_browser_requires_task_proxy_and_honors_stopped_run(self):
        from types import SimpleNamespace
        from dream.execution import RunControl, execution_scope
        with tempfile.TemporaryDirectory() as folder:
            run = BrowserRun(SimpleNamespace(exp_id=1), 1, folder)
            with patch('dream.browser_runtime.proxy_httpx', return_value=(None, None)):
                run.begin()
                config = json.loads((run.root/'mcp.json').read_text())
                self.assertEqual(config['network']['blockedOrigins'], ['**'])
                with self.assertRaisesRegex(ValueError, 'recording proxy'):
                    await run.guard('browser_navigate', {'url':'http://127.0.0.1'})
            with execution_scope(RunControl(stopped=True)):
                with self.assertRaisesRegex(ValueError, 'stopped'):
                    await run.guard('browser_snapshot', {})

    async def test_full_reference_catalog_and_confinement(self):
        cfg = replace(CONFIG, skills_dir=str(Path(__file__).parents[1] / 'skills'))
        with patch('dream.tools.skill.CONFIG', cfg):
            tool = make_skill_tools(None, 'worker', ['playwright-cli'])[0]
        loaded = await tool.ainvoke({'name': 'playwright-cli'})
        self.assertEqual(len(loaded['references']), 9)
        for ref in loaded['references']:
            result = await tool.ainvoke({'name': 'playwright-cli', 'reference': ref})
            self.assertGreater(len(result['content']), 100)
        for ref in ('../../dream/config.py', '../api-recon/SKILL.md', '/etc/passwd', 'references/missing.md'):
            self.assertIn('error', await tool.ainvoke({'name': 'playwright-cli', 'reference': ref}))
        self.assertIn('error', await tool.ainvoke({'name': 'api-recon'}))


@unittest.skipUnless(os.environ.get('DREAM_TEST_PG_DSN') and shutil.which('playwright-mcp'), 'Docker browser verification')
class BrowserRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # Reuse the isolated-schema setup, without inheriting its test cases.
        await RegistryPostgresTests.asyncSetUp(self)
        cfg = replace(self.cfg, browser_enabled=True, command_enabled=True, command_mode='allow', command_timeout=60)
        for module in ('dream.config', 'dream.browser_runtime', 'dream.agent_runtime', 'dream.tools.shell', 'dream.tools.skill', 'dream.guard'):
            self.stack.enter_context(patch(module + '.CONFIG', cfg))
        await self.reg.seed()
        self.hits = []
        self.target_server = await asyncio.start_server(self.serve, '127.0.0.1', 0)
        self.addAsyncCleanup(self.target_server.wait_closed)
        self.addCleanup(self.target_server.close)
        self.url = 'http://127.0.0.1:' + str(self.target_server.sockets[0].getsockname()[1])
        await self.store.add_task_scope('url', self.url)
        await start_proxy(self.store, 0, str(Path(self.temp.name) / 'proxy'))
        self.addAsyncCleanup(stop_proxy)
        self.server = (await self.reg.get('worker'))['mcp'][0]

    async def serve(self, reader, writer):
        try:
            request = (await reader.readuntil(b'\r\n\r\n')).decode()
            self.hits.append(request)
            login = request.split(' ')[1].startswith('/login')
            body = ('<!doctype html><title>Dream browser fixture</title>'
                    '<button onclick="location.href=\'/login\'">Log in</button>'
                    '<div id="app">Local SPA</div>'
                    '<script>window.addEventListener("hashchange",()=>document.querySelector("#app").textContent=location.hash);'
                    + ('localStorage.setItem("account","alice");' if login else '') + '</script>').encode()
            headers = 'HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nConnection: close\r\n'
            if login:
                headers += 'Set-Cookie: auth=alice; Path=/; HttpOnly; SameSite=Lax\r\n'
            writer.write((headers + f'Content-Length: {len(body)}\r\n\r\n').encode() + body)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    @asynccontextmanager
    async def browser(self, name):
        run = BrowserRun(self.store, 1, Path(self.temp.name) / name)
        run.begin()
        async with AsyncExitStack() as stack:
            stack.push_async_callback(run.close)
            tools = await attach(stack, [self.server], browser=run)
            yield run, {tool.name.removeprefix('mcp__browser__'): tool for tool in tools}

    async def call(self, tools, name, **args):
        result = await tools[name].ainvoke(args)
        self.assertFalse(result.get('isError'), str(result))
        return '\n'.join(item.get('text', '') for item in result['content'])

    async def test_mcp_spa_isolation_checkpoint_proxy_and_scope(self):
        async with self.browser('a') as (a, ta), self.browser('b') as (b, tb):
            await self.call(ta, 'browser_navigate', url=self.url)
            await self.call(ta, 'browser_run_code_unsafe', code="async page => { await page.getByRole('button', {name:'Log in'}).click(); await page.waitForURL('**/login'); await page.evaluate(()=>location.hash='orders'); await page.waitForFunction(()=>document.querySelector('#app').textContent==='#orders'); return await page.locator('#app').innerText(); }")
            await self.call(tb, 'browser_navigate', url=self.url)
            text = await self.call(tb, 'browser_evaluate', function="() => localStorage.getItem('account')")
            self.assertIn('null', text)
            with self.assertRaisesRegex(ValueError, 'outside'):
                await self.call(tb, 'browser_navigate', url='http://127.0.0.1:1/outside')
            # Subrequests also go through the existing scope-enforcing proxy.
            denied = await ta['browser_run_code_unsafe'].ainvoke({'code':"async page => { const r=await page.request.get('http://127.0.0.1:1/outside'); return r.status(); }"})
            # Playwright may surface the proxy's 403 as an aborted-request error.
            self.assertIn('403', str(denied))
            self.assertIn('Image saved:', await self.call(ta, 'browser_take_screenshot'))
        saved = json.loads(a.state.read_text())
        self.assertEqual(saved['cookies'][0]['name'], 'auth')
        self.assertEqual(saved['cookies'][0]['value'], 'alice')
        async with self.browser('a') as (_, ta):
            await self.call(ta, 'browser_navigate', url=self.url)
            self.assertIn('alice', await self.call(ta, 'browser_evaluate', function="() => localStorage.getItem('account')"))
        self.assertTrue(any('Cookie: auth=alice' in hit or 'cookie: auth=alice' in hit for hit in self.hits))
        evidence = await self.store.list_evidence(limit=100)
        self.assertTrue(any(item['url'].startswith(self.url) for item in evidence))
        self.assertFalse(any(':1/outside' in item['url'] for item in evidence))

    async def shell(self, run, command):
        tools = make_shell_tools(self.store, 1, str(run.workdir))
        result = await tools[0].ainvoke({'command': command})
        self.assertEqual(result.get('exit_code'), 0, result)
        self.assertFalse(result['timed_out'], result)
        self.assertNotIn('### Error', result['output'])
        return result['output']

    async def test_cli_named_sessions_isolated_close_and_resume(self):
        a = BrowserRun(self.store, 1, Path(self.temp.name) / 'cli-a')
        b = BrowserRun(self.store, 2, Path(self.temp.name) / 'cli-b')
        a.begin(); b.begin()
        self.addAsyncCleanup(a.close); self.addAsyncCleanup(b.close)
        async def cli(run, args):
            return await self.shell(run, 'playwright-cli -s=auth ' + args)
        await cli(a, 'open ' + self.url + '/login')
        await cli(b, 'open ' + self.url)
        self.assertIn('null', await cli(b, 'eval "() => localStorage.getItem(\'account\')"'))
        # Actual upstream kill-all would close b. Dream must scope it to a.
        await cli(a, 'kill-all')
        self.assertIn('Local SPA', await cli(b, 'eval "() => document.querySelector(\'#app\').textContent"'))
        await a.close()
        a.begin()
        await cli(a, 'open ' + self.url)
        self.assertIn('alice', await cli(a, 'eval "() => localStorage.getItem(\'account\')"'))
        self.assertTrue(list((a.root / 'cli-state').glob('*.json')))

    async def test_cli_trace_video_and_request_mocking_artifacts(self):
        run = BrowserRun(self.store, 1, Path(self.temp.name)/'artifacts-cli')
        run.begin()
        self.addAsyncCleanup(run.close)
        await self.shell(run, 'playwright-cli open ' + self.url)
        await self.shell(run, 'playwright-cli tracing-start')
        await self.shell(run, 'playwright-cli video-start evidence.webm')
        await self.shell(run, "playwright-cli route '**/mocked' --body='mocked-fixture'")
        await self.shell(run, 'playwright-cli goto ' + self.url + '/mocked')
        self.assertIn('mocked-fixture', await self.shell(run, 'playwright-cli eval "() => document.body.textContent"'))
        await self.shell(run, 'playwright-cli unroute')
        await self.shell(run, 'playwright-cli goto ' + self.url)
        await self.shell(run, 'playwright-cli video-stop')
        await self.shell(run, 'playwright-cli tracing-stop')
        self.assertTrue(any(p.stat().st_size > 100 for p in run.workdir.rglob('*.webm')))
        self.assertTrue(any(p.stat().st_size > 100 for p in run.workdir.rglob('*.trace')))

    async def test_detached_cli_closes_when_owning_process_dies(self):
        run = BrowserRun(self.store, 1, Path(self.temp.name)/'orphan-cli')
        self.addAsyncCleanup(run.close)
        script = '''
import asyncio, os, sys
from pathlib import Path
from types import SimpleNamespace
from dream import browser_runtime
browser_runtime.proxy_httpx = lambda: (os.environ['ORPHAN_PROXY'], None)
async def main():
    run = browser_runtime.BrowserRun(SimpleNamespace(exp_id=1), 1, sys.argv[1])
    run.begin()
    p = await asyncio.create_subprocess_exec('playwright-cli', 'open', sys.argv[2], cwd=run.workdir,
        env={**os.environ, **run.environment()}, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    output, _ = await p.communicate()
    if p.returncode: raise RuntimeError(output.decode())
asyncio.run(main())
os._exit(0)
'''
        child = await asyncio.create_subprocess_exec(sys.executable, '-c', script, str(run.workdir), self.url,
            env={**os.environ, 'ORPHAN_PROXY':proxy_httpx()[0]}, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        output, _ = await asyncio.wait_for(child.communicate(), 30)
        self.assertEqual(child.returncode, 0, output.decode())
        # The real daemon socket disappears when its watchdog closes the browser.
        cache = run.root/'cli-cache'
        entries = [json.loads(p.read_text()) for p in cache.rglob('*.session')]
        self.assertEqual(len(entries), 1)
        sockets = [Path(e['socketPath']) for e in entries]
        async with asyncio.timeout(8):
            while any(p.exists() for p in sockets):
                await asyncio.sleep(.1)
        self.assertFalse(any(p.exists() for p in sockets))

    async def test_worker_receives_browser_tools_and_full_skill(self):
        from dream.agents.worker import build_worker_agent
        iid = await self.store.add_intent('Use the local browser fixture')
        calls = [('skill', {'name':'playwright-cli', 'reference':'references/storage-state.md'}),
                 ('mcp__browser__browser_navigate', {'url':self.url + '/login'}),
                 ('mcp__browser__browser_evaluate', {'function':"() => localStorage.getItem('account')"})]
        responses = [AIMessage(content='', tool_calls=[{'name':name, 'args':args, 'id':str(i)}]) for i, (name,args) in enumerate(calls)]
        model = ScriptedChatModel(responses=responses + [AIMessage(content='Browser fixture verified.')])
        with patch('dream.agents.worker.get_model', return_value=model):
            worker = build_worker_agent(self.store, iid, 'worker', [], str(Path(self.temp.name)/'worker'), 'Local browser verification')
            result = await invoke_agent(worker, {'messages':[HumanMessage('Verify the fixture.')]}, store=self.store, role='worker', node_id=iid, config={'configurable':{'thread_id':'browser-fixture'}})
        tool_messages = [m for m in result['messages'] if isinstance(m, ToolMessage)]
        self.assertEqual(len(tool_messages), 3)
        self.assertFalse(any(m.status == 'error' for m in tool_messages), str(tool_messages))
        self.assertIn('alice', str(tool_messages[-1].content))
        self.assertIn('mcp__browser__browser_navigate', model.bound_tools)
        self.assertTrue((Path(self.temp.name)/'worker/browser/mcp-state.json').exists())
        history = await self.store.read_agent_events(intent_id=iid)
        self.assertTrue(any(e['kind'] == 'tool_end' and e['name'] == 'mcp__browser__browser_navigate' for e in history['events']))

    async def test_cancel_worker_checkpoints_browser_and_resume_restores_login(self):
        from dream.agents.worker import build_worker_agent
        from dream.recovery import worker_resume_input
        iid = await self.store.add_intent('Pause and resume local authenticated browser')
        folder = str(Path(self.temp.name)/'paused-worker')
        waiting = asyncio.Event()
        calls = [('mcp__browser__browser_navigate', {'url':self.url + '/login'}),
                 ('run_command', {'command':'playwright-cli open ' + self.url + '/login'})]
        model = HoldingBrowserModel(waiting=waiting, responses=[AIMessage(content='', tool_calls=[{'name':name,'args':args,'id':str(i)}]) for i,(name,args) in enumerate(calls)])
        config = {'configurable':{'thread_id':'paused-browser-fixture'}}
        with patch('dream.agents.worker.get_model', return_value=model):
            worker = build_worker_agent(self.store, iid, 'worker', [], folder, 'Local fixture')
            task = asyncio.create_task(invoke_agent(worker, {'messages':[HumanMessage('Log in then wait.')]}, store=self.store, role='worker', node_id=iid, config=config))
            try:
                await asyncio.wait_for(waiting.wait(), 30)
            finally:
                task.cancel('pause requested')
                with self.assertRaises(asyncio.CancelledError):
                    await asyncio.wait_for(task, 12)
        self.assertTrue((Path(folder)/'browser/mcp-state.json').exists())
        self.assertTrue(list((Path(folder)/'browser/cli-state').glob('*.json')))
        snapshot = await worker.aget_state(config)
        self.assertTrue(any(isinstance(m, ToolMessage) for m in snapshot.values['messages']))
        resume_calls = [('mcp__browser__browser_navigate', {'url':self.url}),
                        ('mcp__browser__browser_evaluate', {'function':"() => localStorage.getItem('account')"}),
                        ('run_command', {'command':'playwright-cli open ' + self.url}),
                        ('run_command', {'command':"playwright-cli eval \"() => localStorage.getItem('account')\""})]
        resumed = ScriptedChatModel(responses=[AIMessage(content='', tool_calls=[{'name':name,'args':args,'id':'resume'+str(i)}]) for i,(name,args) in enumerate(resume_calls)] + [AIMessage(content='Resumed.')])
        with patch('dream.agents.worker.get_model', return_value=resumed):
            worker2 = build_worker_agent(self.store, iid, 'worker', [], folder, 'Local fixture')
            result = await invoke_agent(worker2, worker_resume_input(snapshot.values['messages']), store=self.store, role='worker', node_id=iid, config=config)
        outputs = {m.tool_call_id:str(m.content) for m in result['messages'] if isinstance(m, ToolMessage)}
        self.assertIn('alice', outputs['resume1'])
        self.assertIn('alice', outputs['resume3'])
        history = await self.store.read_agent_events(intent_id=iid)
        self.assertEqual({s['state'] for s in history['sessions']}, {'interrupted', 'completed'})

    async def test_browser_seed_does_not_reenable_removed_assignment(self):
        worker = await self.reg.get('worker')
        self.assertIn('playwright-cli', worker['skills'])
        self.assertEqual(worker['mcp'][0]['command'], 'playwright-mcp')
        await self.reg.bindings('worker', BindingsInput(tools=worker['tools'], skills=[], mcp=[]))
        await self.reg.seed()
        changed = await self.reg.get('worker')
        self.assertEqual(changed['skills'], [])
        self.assertEqual(changed['mcp'], [])
