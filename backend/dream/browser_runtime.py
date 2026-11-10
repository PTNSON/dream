"""Intent-owned browser profiles, CLI daemons and task-scoped proxy configuration."""
from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
import uuid

from .config import CONFIG
from .execution import require_actions
from .proxy import proxy_httpx

log = logging.getLogger('dream.browser')
BROWSER_COMMAND = 'playwright-mcp'


def managed_browser(server):
    return server['key'] == 'browser' and server['transport'] == 'stdio' and server['command'] == BROWSER_COMMAND


async def seed_browser(con):
    from .skillkit import get_registry
    if not CONFIG.browser_enabled:
        return
    if await con.fetchval("SELECT EXISTS(SELECT 1 FROM registry_seed_flags WHERE key='browser-v1')"):
        return
    async with con.transaction():
        await con.execute("SELECT pg_advisory_xact_lock(hashtextextended('dream-browser-seed',0))")
        if await con.fetchval("SELECT EXISTS(SELECT 1 FROM registry_seed_flags WHERE key='browser-v1')"):
            return
        if not await con.fetchval("SELECT EXISTS(SELECT 1 FROM registry_agents WHERE key='worker' AND builtin)"):
            return
        inserted = await con.fetchval(
            "INSERT INTO registry_mcp(key,name,transport,command,args,timeout_seconds) "
            "VALUES('browser','Playwright browser','stdio',$1,$2,90) ON CONFLICT DO NOTHING RETURNING key",
            BROWSER_COMMAND, ['--headless', '--no-sandbox'])
        if inserted:
            await con.execute("INSERT INTO registry_agent_mcp VALUES('worker','browser') ON CONFLICT DO NOTHING")
        if any(s.name == 'playwright-cli' for s in get_registry(CONFIG.skills_dir)):
            await con.execute("INSERT INTO registry_agent_skills VALUES('worker','playwright-cli') ON CONFLICT DO NOTHING")
        await con.execute("INSERT INTO registry_seed_flags VALUES('browser-v1')")


class BrowserRun:
    def __init__(self, store, intent_id, workdir):
        self.store, self.intent_id = store, intent_id
        self.workdir = Path(workdir).resolve()
        self.root = self.workdir / 'browser'
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.lease = self.root / 'lease'
        self.state = self.root / 'mcp-state.json'

    def begin(self):
        self.lease.write_text(uuid.uuid4().hex, encoding='utf-8')
        self.prepare()

    def prepare(self):
        # Each CLI workspace has an independent registry/cache, even for -s=auth.
        (self.workdir / '.playwright').mkdir(exist_ok=True)
        (self.root / 'home').mkdir(exist_ok=True)
        if not self.lease.exists():
            self.lease.write_text(uuid.uuid4().hex, encoding='utf-8')
        watchdog = self.root / 'lease.ts'
        watchdog.write_text(
            "import fs from 'node:fs';\n"
            f"const file = {json.dumps(str(self.lease))};\n"
            "const expected = fs.readFileSync(file, 'utf8');\n"
            "const contexts = new WeakSet();\n"
            "export default async ({ page }) => {\n"
            " const context = page.context(); if (contexts.has(context)) return; contexts.add(context);\n"
            " const timer = setInterval(() => { let alive = false;\n"
            f"  try {{ process.kill({os.getpid()}, 0); alive = fs.readFileSync(file, 'utf8') === expected; }} catch {{}}\n"
            "  if (!alive) { clearInterval(timer); context.close().finally(() => process.exit(0)); }\n"
            " }, 1000); timer.unref(); context.on('close', () => clearInterval(timer));\n"
            "};\n", encoding='utf-8')
        proxy_url, _ = proxy_httpx()
        launch = {'headless': True, 'channel': 'chromium', 'chromiumSandbox': False}
        if proxy_url:
            launch['proxy'] = {'server': proxy_url, 'bypass': '<-loopback>'}
        base = {'browser': {'browserName': 'chromium', 'isolated': True,
                            'launchOptions': launch,
                            'contextOptions': {'ignoreHTTPSErrors': True, 'serviceWorkers': 'block'},
                            'initPage': [str(watchdog)]},
                'timeouts': {'action': 10000, 'navigation': 45000},
                'outputDir': str(self.root / 'artifacts'),
                'network': {} if proxy_url else {'blockedOrigins': ['**']}}
        cli_config = self.workdir / '.playwright' / 'cli.config.json'
        cli_config.write_text(json.dumps(base), encoding='utf-8')
        if self.state.is_file():
            # State belongs to this one intent, never a shared account/profile.
            base['browser']['contextOptions']['storageState'] = str(self.state)
        (self.root / 'mcp.json').write_text(json.dumps(base), encoding='utf-8')

    def environment(self, *, cli=False):
        proxy_url, ca = proxy_httpx()
        values = {'HOME': str(self.root / 'home'), 'XDG_CACHE_HOME': str(self.root / 'cli-cache'),
                  'PLAYWRIGHT_CLI_SESSION': 'worker', 'NO_UPDATE_NOTIFIER': '1', 'CI': '1',
                  'PLAYWRIGHT_MCP_CONFIG': str(self.workdir / '.playwright' / 'cli.config.json'),
                  'DREAM_BROWSER_WORKDIR': str(self.workdir), 'DREAM_BROWSER_PROXY': proxy_url or ''}
        if os.environ.get('PLAYWRIGHT_BROWSERS_PATH'):
            values['PLAYWRIGHT_BROWSERS_PATH'] = os.environ['PLAYWRIGHT_BROWSERS_PATH']
        if ca:
            values['NODE_EXTRA_CA_CERTS'] = ca
        return values

    def server(self, server):
        self.prepare()
        return {**server, 'args': [*server['args'], '--config', str(self.root / 'mcp.json')]}

    async def guard(self, name, arguments):
        require_actions()
        if not proxy_httpx()[0]:
            raise ValueError('Browser requires the task-scoped recording proxy. Enable DREAM_PROXY=1 and check proxy startup logs.')
        if name in ('browser_navigate', 'browser_tabs') and arguments.get('url'):
            url = arguments['url']
            if url != 'about:blank' and not (await self.store.scope_policy()).allows_url(url):
                raise ValueError('Browser URL is outside this task scope.')

    async def save_mcp(self, client):
        # Save before closing Chromium so session cookies and IndexedDB also resume.
        code = ('async (page) => { await page.context().storageState({path: '
                + json.dumps(str(self.state)) + ', indexedDB: true}); return "Dream browser state saved"; }')
        try:
            async with asyncio.timeout(4):
                result = await client.call_tool('browser_run_code_unsafe', {'code': code})
                if result.isError:
                    raise ValueError('Browser checkpoint tool failed')
        except Exception:
            log.warning('task #%s intent #%s browser checkpoint could not be saved', self.store.exp_id, self.intent_id)

    async def close(self):
        try:
            if (self.root / 'cli-cache').exists():
                env = {**os.environ, **self.environment(cli=True)}
                proc = await asyncio.create_subprocess_exec('playwright-cli', 'close-all', cwd=self.workdir, env=env,
                                                           stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
                try:
                    async with asyncio.timeout(6):
                        output, _ = await proc.communicate()
                    if proc.returncode:
                        log.warning('intent #%s CLI cleanup failed: %s', self.intent_id, output.decode(errors='replace')[:300])
                except BaseException:
                    proc.kill()
                    await proc.wait()
                    raise
        except Exception:
            log.warning('intent #%s browser CLI cleanup failed', self.intent_id, exc_info=True)
        finally:
            # Detached CLI daemons also close when their run/parent process disappears.
            self.lease.write_text('closed', encoding='utf-8')

    def result(self, response):
        from .tools._spill import spill
        data = response.model_dump(mode='json', exclude_none=True)
        for item in data.get('content', []):
            if item.get('type') == 'text':
                item['text'] = spill(item['text'], str(self.workdir), 'browser')
            elif item.get('type') == 'image':
                import base64
                suffix = '.jpg' if item.get('mimeType') == 'image/jpeg' else '.png'
                path = self.root / 'artifacts' / (uuid.uuid4().hex + suffix)
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(base64.b64decode(item['data']))
                item.clear()
                item.update(type='text', text=f'Image saved: {path.relative_to(self.workdir)}')
        return data
