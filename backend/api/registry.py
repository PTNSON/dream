"""Authenticated System management API."""
from __future__ import annotations

import hmac
import os

import asyncpg
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import FileResponse

from dream.registry import Registry, Input, AgentInput, AgentConfig, PromptInput, BindingsInput, ProfileInput, MCPInput, TriggerInput, CustomToolInput, CustomToolBindingsInput
from dream.recovery import TaskBusy
from .skill_packages import router as skill_packages_router


def authenticated(authorization: str = Header(default='')):
    token = os.environ.get('DREAM_API_TOKEN', '')
    if not token:
        raise HTTPException(503, 'Set DREAM_API_TOKEN to enable agent management and execution APIs')
    if not hmac.compare_digest(authorization, 'Bearer ' + token):
        raise HTTPException(401, 'Authentication required', headers={'WWW-Authenticate': 'Bearer'})


router = APIRouter(prefix='/api', dependencies=[Depends(authenticated)])


def reg(request):
    return Registry(request.app.state.pool)


class EnabledInput(Input):
    enabled: bool


class _TranscriptFile(FileResponse):
    async def __call__(self, scope, receive, send):
        from pathlib import Path
        try:
            await super().__call__(scope, receive, send)
        finally:
            try:
                Path(self.path).unlink(missing_ok=True)
            except OSError:
                import logging
                logging.getLogger('dream.transcript').warning('Could not remove temporary history download')


@router.post('/agents', status_code=201)
async def create_agent(data: AgentInput, request: Request):
    return await reg(request).create(data)


@router.get('/agents/{key}')
async def agent(key: str, request: Request):
    return await reg(request).get(key)


@router.put('/agents/{key}/config')
async def agent_config(key: str, data: AgentConfig, request: Request):
    return await reg(request).configure(key, data)


@router.delete('/agents/{key}')
async def delete_agent(key: str, request: Request):
    await reg(request).delete(key)
    return {'deleted': True}


@router.put('/agents/{key}/prompt')
async def prompt(key: str, data: PromptInput, request: Request):
    return await reg(request).save_prompt(key, data)


@router.get('/agents/{key}/prompts')
async def prompts(key: str, request: Request):
    async with request.app.state.pool.acquire() as con:
        return [dict(r) for r in await con.fetch('SELECT revision,body,created_at FROM registry_prompts WHERE agent_key=$1 ORDER BY revision DESC', key)]


@router.post('/agents/{key}/prompt/reset')
async def reset_prompt(key: str, request: Request):
    from dream.registry import BUILTINS, CUSTOM_PROMPT
    cfg = await reg(request).get(key)
    return await reg(request).save_prompt(key, PromptInput(body=BUILTINS.get(key,CUSTOM_PROMPT), expected_revision=cfg['prompt_revision']))


@router.put('/agents/{key}/bindings')
async def bindings(key: str, data: BindingsInput, request: Request):
    return await reg(request).bindings(key, data)


@router.patch('/tools/{name}')
async def enable_tool(name: str, data: EnabledInput, request: Request):
    async with request.app.state.pool.acquire() as con:
        row = await con.fetchrow('UPDATE registry_tools SET enabled=$2 WHERE name=$1 RETURNING *', name, data.enabled)
    if not row:
        raise HTTPException(404, 'Tool not found')
    return dict(row)


@router.put('/custom-tools')
async def save_custom_tool(data: CustomToolInput, request: Request):
    return await reg(request).save_custom_tool(data)


@router.delete('/custom-tools/{key}')
async def delete_custom_tool(key: str, request: Request):
    await reg(request).delete_custom_tool(key)
    return {'deleted': True}


@router.put('/agents/{key}/custom-tools')
async def bind_custom_tools(key: str, data: CustomToolBindingsInput, request: Request):
    return await reg(request).bind_custom_tools(key, data)


router.include_router(skill_packages_router)


@router.get('/stats')
async def stats(request: Request):
    """Usage telemetry for the System UI: skill loads and tool/MCP call counts."""
    async with request.app.state.pool.acquire() as con:
        skills = await con.fetch(
            'SELECT skill_name, count(*) AS calls, count(DISTINCT exploration_id) AS tasks, '
            'max(created_at) AS last_call, array_agg(DISTINCT agent_key) AS callers '
            'FROM skill_usage GROUP BY skill_name')
        recent = await con.fetch(
            'SELECT skill_name, agent_key, exploration_id, created_at '
            'FROM skill_usage ORDER BY created_at DESC LIMIT 10')
        per_skill = await con.fetch(
            'SELECT skill_name, agent_key, exploration_id, created_at FROM ('
            'SELECT skill_name, agent_key, exploration_id, created_at, '
            'row_number() OVER (PARTITION BY skill_name ORDER BY created_at DESC) AS rn '
            'FROM skill_usage) ranked WHERE rn <= 5 ORDER BY created_at DESC')
        tools = await con.fetch(
            "SELECT name, count(*) AS calls, max(created_at) AS last_call "
            "FROM agent_events WHERE kind='tool_start' GROUP BY name")
    return {
        'skills': [dict(r) for r in skills],
        'recent_skill_calls': [dict(r) for r in recent],
        'skill_calls': [dict(r) for r in per_skill],
        'tools': [dict(r) for r in tools],
    }


@router.get('/system/catalog')
async def system_catalog(request: Request):
    """Configuration for the System UI, with names/presence of credentials only."""
    from dream.config import CONFIG
    from dream.skillkit import get_registry
    from urllib.parse import urlsplit, urlunsplit

    def credential(model, reference):
        fallback = {'openai': 'OPENAI_API_KEY', 'anthropic': 'ANTHROPIC_API_KEY',
                    'google_genai': 'GOOGLE_API_KEY'}.get(model.split(':')[0], '')
        key = reference or fallback
        return bool(key and os.environ.get(key))

    async with request.app.state.pool.acquire() as con:
        agents = [dict(r) for r in await con.fetch('SELECT * FROM registry_agents ORDER BY builtin DESC,key')]
        for table, column, target in [('registry_agent_tools','tool_name','tools'),
                                      ('registry_agent_skills','skill_name','skills'),
                                      ('registry_agent_custom_tools','tool_key','custom_tools'),
                                      ('registry_agent_mcp','server_key','mcp_keys')]:
            rows = await con.fetch(f'SELECT agent_key,{column} AS value FROM {table} ORDER BY {column}')
            for agent in agents:
                agent[target] = [r['value'] for r in rows if r['agent_key'] == agent['key']]
        profiles = [dict(r) for r in await con.fetch('SELECT * FROM registry_profiles ORDER BY key')]
        tools = [dict(r) for r in await con.fetch('SELECT * FROM registry_tools ORDER BY name')]
        servers = [dict(r) for r in await con.fetch('SELECT * FROM registry_mcp ORDER BY key')]
        custom_tools_catalog = [dict(r) for r in await con.fetch('SELECT * FROM registry_custom_tools ORDER BY key')]
    for profile in profiles:
        profile['credential_configured'] = credential(profile['model'], profile['api_key_env'])
    url = urlsplit(CONFIG.llm_base_url)
    clean_url = urlunsplit((url.scheme, url.netloc.split('@')[-1], url.path, '', ''))
    return {
        'agents': agents, 'profiles': profiles, 'tools': tools, 'mcp': servers,
        'custom_tools': custom_tools_catalog,
        'skills': [{'name': s.name, 'description': s.description} for s in get_registry(CONFIG.skills_dir)],
        'runtime': {'model': CONFIG.model, 'base_url': clean_url,
                    'api_key_env': 'DREAM_LLM_API_KEY' if CONFIG.llm_api_key else '',
                    'credential_configured': bool(CONFIG.llm_api_key) or credential(CONFIG.model, ''),
                    'max_tokens': CONFIG.max_output_tokens, 'retries': CONFIG.model_retries,
                    'reasoning_effort': CONFIG.reasoning_effort, 'browser_enabled': CONFIG.browser_enabled,
                    'workers': CONFIG.workers,
                    'command_enabled': CONFIG.command_enabled, 'command_mode': CONFIG.command_mode,
                    'command_timeout': CONFIG.command_timeout, 'command_workdir': CONFIG.command_workdir,
                    'proxy_enabled': CONFIG.proxy_enabled, 'proxy_port': CONFIG.proxy_port,
                    'evidence_enabled': CONFIG.evidence_enabled, 'websearch_enabled': CONFIG.websearch_enabled},
    }


@router.put('/profiles')
async def profile(data: ProfileInput, request: Request):
    return await reg(request).profile(data)


@router.delete('/profiles/{key}')
async def delete_profile(key: str, request: Request):
    async with request.app.state.pool.acquire() as con:
        await con.execute('DELETE FROM registry_profiles WHERE key=$1', key)
    return {'deleted': True}


@router.put('/mcp')
async def server(data: MCPInput, request: Request):
    return await reg(request).mcp(data)


@router.delete('/mcp/{key}')
async def delete_server(key: str, request: Request):
    async with request.app.state.pool.acquire() as con:
        await con.execute('DELETE FROM registry_mcp WHERE key=$1', key)
    return {'deleted': True}


@router.post('/mcp/{key}/discover')
async def discover(key: str, request: Request):
    from dream.mcp_runtime import discover
    async with request.app.state.pool.acquire() as con:
        row = await con.fetchrow('SELECT * FROM registry_mcp WHERE key=$1 AND enabled', key)
    if not row:
        raise HTTPException(404, 'Enabled MCP server not found')
    try:
        tools = await discover(dict(row))
    except Exception:
        raise HTTPException(502, 'MCP discovery failed; check server configuration and credential environment references') from None
    async with request.app.state.pool.acquire() as con:
        await con.execute('UPDATE registry_mcp SET tools=$2 WHERE key=$1', key, tools)
    return tools


@router.get('/agents/{key}/triggers')
async def triggers(key: str, request: Request):
    async with request.app.state.pool.acquire() as con:
        return [dict(r) for r in await con.fetch('SELECT * FROM registry_triggers WHERE agent_key=$1 ORDER BY id', key)]


@router.post('/agents/{key}/triggers', status_code=201)
async def create_trigger(key: str, data: TriggerInput, request: Request):
    return await reg(request).trigger(key, data)


@router.put('/agents/{key}/triggers/{tid}')
async def update_trigger(key: str, tid: int, data: TriggerInput, request: Request):
    return await reg(request).trigger(key, data, tid)


@router.delete('/agents/{key}/triggers/{tid}')
async def delete_trigger(key: str, tid: int, request: Request):
    async with request.app.state.pool.acquire() as con:
        async with con.transaction():
            await con.fetch('SELECT id FROM registry_jobs WHERE trigger_id=$1 FOR UPDATE', tid)
            if await con.fetchval("SELECT EXISTS(SELECT 1 FROM registry_jobs WHERE trigger_id=$1 AND state='running')", tid):
                raise HTTPException(409, 'Trigger has running jobs')
            await con.execute('DELETE FROM registry_triggers WHERE id=$1 AND agent_key=$2', tid, key)
    return {'deleted': True}


async def conflict_handler(request, exc):
    from fastapi.responses import JSONResponse
    from dream.recovery import TaskControlConflict
    if isinstance(exc, TaskControlConflict):
        return JSONResponse(status_code=409, content={'detail':str(exc)})
    if isinstance(exc, TaskBusy):
        return JSONResponse(status_code=409, content={'detail':'This task is running in another process; retry when it is available'})
    if isinstance(exc, asyncpg.PostgresError):
        return JSONResponse(status_code=409, content={'detail':'Configuration conflicts with an existing or referenced record'})
    return JSONResponse(status_code=400, content={'detail':str(exc)})
