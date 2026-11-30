"""Resolve registry snapshots into real LangGraph agents and bounded MCP sessions."""
from __future__ import annotations

import asyncio
import json
import os
from contextlib import AsyncExitStack

from langgraph.prebuilt import ToolNode, create_react_agent
from langchain_core.language_models.chat_models import BaseChatModel

from .registry import BUILTINS, Registry
from .storage import Store
from . import tools
from .config import CONFIG
from .budgets import recursion_limit
from . import skillkit
from .llm import get_profile_model
from .interception import intercept_tool_calls
from .mcp_runtime import DeferredGate


# Capability/base tools — Dream's analogue of Weaver's SDK DefaultTools. Produced by
# make_shell_tools / make_web_tools / make_fs_tools and attached per role by candidate_tools.
# They are ALWAYS available to a role that has them (never filtered by a tools-table binding),
# so they are NOT seeded into registry_tools and never appear in the System tools catalog —
# the catalog holds only domain/orchestration tools. Mirrors Weaver assembly.go (a tool with
# no DB row passes through untouched) and toolcatalog.go (DefaultTools excluded from the seed).
BASE_TOOL_NAMES = frozenset({
    'Bash', 'sleep',                                   # make_shell_tools
    'WebRequest', 'web_search',                        # make_web_tools (WebRequest unifies GET + arbitrary HTTP)
    'Read', 'Write', 'Edit', 'LS',                     # make_fs_tools
    'Glob', 'Grep',                                    # make_fs_tools (full)
})


def candidate_tools(store, role, workdir, finding_id=None):
    if role == 'mainagent':
        from .tools.mainagent import make_mainagent_tools
        return make_mainagent_tools(store)
    if role == 'goals':
        return tools.make_goals_tools(store)
    if role == 'reporter':
        return tools.make_reporter_tools(store, finding_id)
    common = tools.default_tools(store, None, workdir, full=role in ('planner', 'custom'))
    if role == 'worker':
        return common + tools.make_worker_graph_tools(store, 0, 'catalogue', workdir=workdir)
    if role == 'retester':
        from .tools.retest import make_retester_tools
        return common + make_retester_tools(store, finding_id or 0, [])
    graph = tools.make_planner_tools(store, kill_work=lambda *_: '', steer_work=lambda *_: '')
    if role == 'custom':
        graph = [t for t in graph if t.name not in ('add_intent','prove_goal','todo_write','kill_work','steer_work')]
        graph += tools.make_reporter_tools(store, finding_id)
    return list({t.name: t for t in common + graph}.values())


async def register_tools(pool, role, candidates, *, refresh=False):
    # Base/capability tools are not catalog rows — skip them so they are never seeded into
    # registry_tools or bound in registry_agent_tools (they are injected directly at assembly).
    candidates = [t for t in candidates if t.name not in BASE_TOOL_NAMES]
    async with pool.acquire() as con:
        async with con.transaction():
            existing = {r['name']: r['roles'] for r in await con.fetch(
                'SELECT name,roles FROM registry_tools WHERE name=ANY($1::text[])', [t.name for t in candidates])}
            for tool in sorted(candidates, key=lambda t: t.name):
                if not refresh and role in existing.get(tool.name, []):
                    continue
                inserted = await con.fetchval(
                    'INSERT INTO registry_tools(name,description,input_schema,roles) VALUES($1,$2,$3,$4) '
                    'ON CONFLICT(name) DO UPDATE SET description=$2,input_schema=$3, '
                    'roles=ARRAY(SELECT DISTINCT unnest(registry_tools.roles || $4::text[])) RETURNING (xmax=0)',
                    tool.name, tool.description, tool.get_input_schema().model_json_schema()
                    if not isinstance(tool.args_schema,dict) else tool.args_schema, [role])
                if role in BUILTINS and (inserted or role not in existing.get(tool.name, [])):
                    # New code-supplied/domain tools keep their historical default
                    # role on first registration. Later UI removals are never reset.
                    await con.execute('INSERT INTO registry_agent_tools VALUES($1,$2) ON CONFLICT DO NOTHING',role,tool.name)
            if role in BUILTINS:
                new = await con.fetchval('INSERT INTO registry_tool_defaults VALUES($1) ON CONFLICT DO NOTHING RETURNING agent_key', role)
                if new:
                    for tool in candidates:
                        await con.execute('INSERT INTO registry_agent_tools VALUES($1,$2) ON CONFLICT DO NOTHING', role, tool.name)


async def seed_catalog(pool):
    store = Store(pool, 0)
    directory = os.path.join(CONFIG.command_workdir, 'registry-catalogue')
    # Migration: installs seeded before capability tools became base tools still have their
    # rows in registry_tools. Drop them (FK cascades the per-agent bindings); register_tools no
    # longer seeds them, so they stay out. Idempotent — a no-op once they are gone.
    async with pool.acquire() as con:
        await con.execute('DELETE FROM registry_tools WHERE name = ANY($1::text[])', list(BASE_TOOL_NAMES))
    for role in (*BUILTINS, 'custom'):
        await register_tools(pool, role, candidate_tools(store, role, directory, 0)
                             + (tools.make_skill_tools(store, role, skillkit.visible_for(role)) if role != 'mainagent' else []), refresh=True)
    # The skill meta-tool can be assigned to probe-capable roles independently of
    # whether a particular installation currently contains api-recon.
    from langchain_core.tools import StructuredTool
    async def skill(name: str = '', reference: str = ''):
        """List or load assigned on-disk skills."""
        return {}
    # reporter receives only knowledge-only skills (enforced in Registry.bindings and _graph).
    for role in ('planner','worker','retester','custom','reporter'):
        await register_tools(pool, role, [StructuredTool.from_function(coroutine=skill, name='skill')])


def gated_server_keys(servers, wanted_skills, registry):
    """MCP servers locked behind skills the agent has not loaded yet.

    Skill frontmatter may declare a server by its registry key OR its display
    name (UI), so both are matched; the key is what attach() and unlock() use.
    """
    declared = {name for s in registry if s.name in wanted_skills for name in s.mcps}
    return {m['key'] for m in servers if m['key'] in declared or m.get('name') in declared}


def locked_mcp_names(tools, locked_server_keys):
    """Names of MCP tools whose server is still locked (schema not bound)."""
    return {t.name for t in tools
            if any(t.name.startswith(f'mcp__{key}__') for key in locked_server_keys)}


def _history_skill_calls(inputs):
    """Skill names previously loaded in a resumed conversation.

    Mirrors Weaver's seedUnlockFromHistory (deferred.go C2): each graph rebuild
    starts with a fresh gate, so replay past skill() calls to keep their MCP
    tools unlocked across Resume. inputs['messages'] holds the full history on
    resume (worker_resume_input), an empty list on a fresh run.
    """
    if not inputs:
        return
    for message in inputs.get('messages') or []:
        calls = getattr(message, 'tool_calls', None)
        if isinstance(message, dict):
            calls = message.get('tool_calls') if message.get('type') == 'ai' else None
        for call in calls or []:
            name = call.get('name') if isinstance(call, dict) else getattr(call, 'name', None)
            if name != 'skill':
                continue
            args = call.get('args') if isinstance(call, dict) else getattr(call, 'args', None)
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = None
            if isinstance(args, dict) and args.get('name'):
                yield args['name']


class _CheckpointModel(BaseChatModel):
    @property
    def _llm_type(self):
        return 'checkpoint-state-only'

    def bind_tools(self, *args, **kwargs):
        return self

    def _generate(self, *args, **kwargs):
        raise RuntimeError('checkpoint model cannot execute')


class RuntimeAgent:
    def __init__(self, store, key, system, candidates, model_factory, options, profile_override=None, browser_context=None, workdir=None):
        self.store, self.key, self.system = store, key, system
        self.candidates, self.options, self.profile_override = candidates, options, profile_override
        self.workdir = workdir
        self.model, self.model_error = None, None
        try:
            self.model = model_factory()
        except Exception as error:
            self.model_error = error  # a selected registry profile can replace an unset global model
        self.base = create_react_agent(_CheckpointModel(), candidates, prompt=system, **options)
        self._registered = False
        self.browser_context = browser_context
        self._browser = None

    async def settings(self):
        registry = Registry(self.store.pool)
        if not self._registered:
            await registry.seed()
            role = self.key if self.key in BUILTINS else 'custom'
            await register_tools(self.store.pool, role, self.candidates)
            self._registered = True
        cfg = await registry.get(self.key)
        if not cfg['enabled']:
            raise ValueError('agent is disabled')
        return cfg

    async def _graph(self, cfg, stack, inputs=None):
        profile = cfg['profile'] or self.profile_override
        model = get_profile_model(profile) if profile else self.model
        if model is None:
            raise self.model_error or ValueError('no model configured')
        # Base tools pass through regardless of binding (Weaver: no DB row → always available);
        # domain tools survive only if bound to this agent. skill is wired separately.
        selected = [t for t in self.candidates
                    if (t.name in BASE_TOOL_NAMES or t.name in cfg['tools']) and t.name != 'skill']
        # Custom tools live in one table (Weaver parity). kind='shell' rows are non-callable CLI
        # hints appended to run_command's description (copy the tool so the shared candidate keeps
        # its base text); command/script/http are callable and self-gate via Guard/scope.
        custom = cfg.get('custom_tools') or []
        shell_hints = [r for r in custom if r.get('kind') == 'shell']
        if shell_hints:
            from .tools.shell import compose_run_command_description
            desc = compose_run_command_description(shell_hints)
            selected = [t.model_copy(update={'description': desc}) if t.name == 'Bash' else t
                        for t in selected]
        # make_custom_tools skips kind='shell'; binding is restricted to probe-capable roles.
        if custom and self.workdir:
            selected += tools.make_custom_tools(self.store, None, self.workdir, custom)
        available_tools = []
        gate = DeferredGate([])
        if cfg['role'] in skillkit.KNOWLEDGE_ONLY_ROLES and 'skill' in cfg['tools']:
            # No MCP, no scripts: only knowledge skills (e.g. OWASP classification for reporter).
            knowledge = [s.name for s in skillkit.get_registry(CONFIG.skills_dir)
                         if s.name in cfg['skills'] and s.knowledge_only]
            selected += tools.make_skill_tools(self.store, self.key, knowledge)
        elif cfg['role'] not in ('reporter','goals','mainagent'):
            from .mcp_runtime import attach
            from .execution import actions_allowed
            wanted = set(cfg['skills']) if 'skill' in cfg['tools'] else set()
            if wanted:
                gate = DeferredGate(list(gated_server_keys(
                    cfg['mcp'], wanted, skillkit.get_registry(CONFIG.skills_dir))))
            gated_tools = []
            if actions_allowed():
                direct = [m for m in cfg['mcp'] if m['key'] not in gate.locked]
                gated = [m for m in cfg['mcp'] if m['key'] in gate.locked]
                workdir = (self.browser_context or {}).get('workdir')
                available_tools = await attach(stack, direct, gate=gate, browser=self._browser, workdir=workdir)
                gated_tools = await attach(stack, gated, gate=gate, browser=self._browser, workdir=workdir)
                selected += available_tools + gated_tools
            if 'skill' in cfg['tools']:
                key_of = {m.get('name'): m['key'] for m in cfg['mcp']}
                def unlock_and_reveal(server_keys):
                    keys = [key_of.get(k, k) for k in server_keys]
                    gate.unlock(keys)
                    return [t.name for t in gated_tools
                            if any(t.name.startswith(f'mcp__{key}__') for key in keys)]
                selected += tools.make_skill_tools(self.store, self.key, cfg['skills'], unlock=unlock_and_reveal)
                skills_by_name = {s.name: s for s in skillkit.get_registry(CONFIG.skills_dir)
                                  if s.name in cfg['skills']}
                for loaded in _history_skill_calls(inputs):
                    s = skills_by_name.get(loaded)
                    if s and s.mcps:
                        unlock_and_reveal(s.mcps)
        if len({t.name for t in selected}) != len(selected):
            raise ValueError('duplicate tool names after runtime assembly')
        body = cfg['prompt']
        default = BUILTINS.get(self.key)
        system = self.system
        if body != default:
            if default and system.startswith(default):
                system = body + system[len(default):]  # preserve Worker mandate and constraints
            elif self.key == 'planner':
                async with self.store.pool.acquire() as con:
                    goal = await con.fetchval('SELECT goal FROM explorations WHERE id=$1', self.store.exp_id)
                try:
                    system = body.format(goal=goal or '')
                except (KeyError, IndexError, ValueError):
                    system = body.replace('{goal}', goal or '')
            else:
                system = body + ('\n' + system if cfg['role'] == 'custom' else '')
        if self._browser:
            system += ('\nBrowser runtime: Playwright MCP and playwright-cli are installed. Browser profiles, '
                       'CLI sessions and artifacts belong to this intent. Use assigned browser MCP tools or '
                       'the Bash tool for playwright-cli; load the playwright-cli skill and its references when assigned. MCP and CLI have separate '
                       'cookies/DOM refs: keep one interface for an authentication flow or explicitly transfer '
                       'storage state. After Resume, navigate again and obtain fresh snapshot refs.')
        if available_tools:
            system += ('\n<available-deferred-tools>\n'
                       + ''.join(f'- {t.name}\n' for t in available_tools)
                       + '</available-deferred-tools>\n'
                       'These MCP tools are available now. Call them with a single "payload" '
                       'argument: a JSON string of their named arguments, e.g. {"url": "..."}. '
                       'Each tool\'s description lists its arguments. Prefer core tools when they suffice.')
        if 'skill' in cfg['tools']:
            assigned = [s for s in skillkit.get_registry(CONFIG.skills_dir) if s.name in cfg['skills']]
            if assigned:
                system += ('\nAssigned skills (load one with skill(name="<name>") to read its instructions; '
                           'loading a skill unlocks the MCP tools it provides):\n'
                           + ''.join(f'- {s.name}: {s.description}'
                                     + (f' (unlocks MCP: {", ".join(s.mcps)})' if s.mcps else '')
                                     + '\n' for s in assigned))
        hardened = tools.harden([tool.model_copy() for tool in selected], workdir=self.workdir)
        node = ToolNode(hardened, awrap_tool_call=intercept_tool_calls(self.store, self.key))

        async def resolve_model(state, runtime):
            # Bind every tool except the locked servers' MCP tools: those stay
            # unbound (names hidden) until the providing skill is loaded, at
            # which point their payload placeholders are bound. All bound MCP
            # tools carry only the tiny payload schema — real schemas never
            # enter the prompt (Weaver-style names-only).
            bound = [t for t in hardened if t.name not in locked_mcp_names(hardened, gate.locked)]
            return model.bind_tools(bound)

        return create_react_agent(resolve_model, node, prompt=system, **self.options)

    async def ainvoke(self, inputs, config=None, **kwargs):
        cfg = await self.settings()
        async with AsyncExitStack() as stack:
            if self.browser_context and CONFIG.browser_enabled:
                from .browser_runtime import BrowserRun
                self._browser = BrowserRun(self.store, **self.browser_context)
                self._browser.begin()
                stack.push_async_callback(self._browser.close)
            async with asyncio.timeout(cfg['run_seconds'] or None):
                graph = await self._graph(cfg, stack, inputs)
                config = dict(config or {})
                config['recursion_limit'] = recursion_limit(config.get('recursion_limit', 0), cfg['max_turns'])
                return await graph.ainvoke(inputs, config=config, **kwargs)

    async def aget_state(self, config, **kwargs):
        # Checkpoints do not depend on MCP connectivity or a model being online.
        return await self.base.aget_state(config, **kwargs)


def configured_agent(store, key, system, candidates, model_factory, *, browser_context=None, workdir=None, **options):
    if not isinstance(store, Store) or getattr(store, 'pool', None) is None:  # standalone builders/fakes keep their previous contract
        return create_react_agent(model_factory(), tools.harden(candidates, workdir=workdir), prompt=system, **options)
    return RuntimeAgent(store, key, system, candidates, model_factory, options, browser_context=browser_context, workdir=workdir)
