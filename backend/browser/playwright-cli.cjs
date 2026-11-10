#!/usr/bin/env node
// Keep the upstream CLI command set; scope its daemons/state to the current intent.
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { createRequire } = require('node:module');
const upstream = createRequire(require.resolve('@playwright/cli/package.json'));
const { program, parseArgs } = upstream('playwright-core/lib/tools/cli-client/program');
const coreRoot = path.dirname(upstream.resolve('playwright-core/package.json'));
const { Registry, createClientInfo, resolveSessionName } = require(path.join(coreRoot, 'lib/tools/cli-client/registry.js'));
const version = upstream('@playwright/cli/package.json').version;

async function main() {
  const args = parseArgs(process.argv.slice(2));
  if (args.help || args.version || !args._[0])
    return program({ args, embedderVersion: version });
  const root = process.env.DREAM_BROWSER_WORKDIR;
  if (!root || !process.env.DREAM_BROWSER_PROXY)
    throw new Error('Run browser commands through a Dream Worker with DREAM_BROWSER=1 and the task recording proxy enabled.');
  const session = resolveSessionName(args.session);
  if (!/^[a-zA-Z0-9_.-]{1,80}$/.test(session))
    throw new Error('Use a session name containing letters, digits, dots, underscores or hyphens.');
  if (args.profile) {
    const resolved = path.resolve(args.profile);
    if (resolved !== path.resolve(root) && !resolved.startsWith(path.resolve(root) + path.sep))
      throw new Error('Keep browser profiles inside this intent working directory.');
  }
  // Upstream kill-all scans every daemon process, ignoring workspace/cache isolation.
  // Map it to graceful cleanup of this intent's sessions instead.
  if (args._[0] === 'kill-all') args._[0] = 'close-all';
  const states = path.join(root, 'browser', 'cli-state');
  fs.mkdirSync(states, { recursive: true, mode: 0o700 });
  const statePath = name => path.join(states, crypto.createHash('sha256').update(name).digest('hex') + '.json');
  const invoke = a => program({ args: a, embedderVersion: version });
  const save = async name => {
    const code = `async page => { await page.context().storageState({ path: ${JSON.stringify(statePath(name))}, indexedDB: true }); return 'Dream browser state saved'; }`;
    try { await invoke({ _: ['run-code', code], session: name, json: true }); }
    catch { /* A closed/stale session has no state to save; keep its last snapshot. */ }
  };
  const command = args._[0];
  if (command === 'close-all') {
    const registry = await Registry.load();
    for (const entry of registry.entries(createClientInfo())) await save(entry.config.name);
  } else if (command === 'close') {
    await save(session);
  }
  // Import authentication before the requested navigation, including session cookies.
  if (command === 'open' && !args.profile && fs.existsSync(statePath(session))) {
    const url = args._[1];
    await invoke({ ...args, _: ['open'] });
    await invoke({ _: ['state-load', statePath(session)], session, json: true });
    if (url) await invoke({ _: ['goto', url], session, json: args.json, raw: args.raw });
    return;
  }
  await invoke(args);
}

main().catch(error => { console.error(error.message); process.exitCode = 1; });
