"""Authenticated System management and custom-agent conversation API."""
from __future__ import annotations

import asyncio
import hmac
import os
import uuid

import asyncpg
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import Field

from dream.registry import Registry, Input, AgentInput, AgentConfig, PromptInput, BindingsInput, ProfileInput, MCPInput, TriggerInput
from dream.conversations import create_conversation, run_conversation
from dream.recovery import TaskBusy


def authenticated(authorization: str = Header(default='')):
    token = os.environ.get('DREAM_API_TOKEN', '')
    if not token:
        raise HTTPException(503, 'Set DREAM_API_TOKEN to enable agent management and execution APIs')
    if not hmac.compare_digest(authorization, 'Bearer ' + token):
        raise HTTPException(401, 'Authentication required', headers={'WWW-Authenticate': 'Bearer'})


router = APIRouter(prefix='/api', dependencies=[Depends(authenticated)])


def reg(request):
    return Registry(request.app.state.pool)


class ConversationInput(Input):
    agent_key: str
    title: str = Field(min_length=1, max_length=200)
    task_id: int | None = Field(default=None, gt=0)
    profile_key: str | None = None


class MessageInput(Input):
    message: str = Field(min_length=1, max_length=100000)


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


async def _history_download(request, task_id, **filters):
    import tempfile
    from pathlib import Path
    from dream.transcript import write_transcript
    fd, name = tempfile.mkstemp(prefix='dream-history-', suffix='.jsonl')
    os.close(fd)
    try:
        await write_transcript(request.app.state.pool, task_id, name, **filters)
    except BaseException as error:
        Path(name).unlink(missing_ok=True)
        if isinstance(error, ValueError):
            raise HTTPException(404 if 'not found' in str(error) else 400, str(error)) from None
        raise
    # Materialize before HTTP headers: no DB connection/snapshot held for a slow
    # downloader; return validation errors normally and clean up on disconnect.
    return _TranscriptFile(name, media_type='application/x-ndjson; charset=utf-8',
        filename=f'task-{task_id}-agent-history.jsonl', headers={'Cache-Control':'no-store'})


@router.get('/tasks/{task_id}/agent-history.jsonl')
async def history_download(task_id: int, request: Request, intent_id: int | None = None,
                           session_id: int | None = None, after_event: int = 0):
    return await _history_download(request, task_id, intent_id=intent_id, session_id=session_id, after_id=after_event)


@router.get('/conversations/{cid}/agent-history.jsonl')
async def conversation_history_download(cid: uuid.UUID, request: Request, after_event: int = 0):
    async with request.app.state.pool.acquire() as con:
        task_id = await con.fetchval('SELECT exploration_id FROM registry_conversations WHERE id=$1', cid)
    if task_id is None:
        raise HTTPException(404, 'Conversation not found')
    return await _history_download(request, task_id, conversation_id=cid, after_id=after_event)


@router.get('/agents')
async def agents(request: Request):
    return await reg(request).agents()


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


@router.get('/tools')
async def tools(request: Request):
    async with request.app.state.pool.acquire() as con:
        return [dict(r) for r in await con.fetch('SELECT * FROM registry_tools ORDER BY name')]


@router.patch('/tools/{name}')
async def enable_tool(name: str, data: EnabledInput, request: Request):
    async with request.app.state.pool.acquire() as con:
        row = await con.fetchrow('UPDATE registry_tools SET enabled=$2 WHERE name=$1 RETURNING *', name, data.enabled)
    if not row:
        raise HTTPException(404, 'Tool not found')
    return dict(row)


@router.get('/skills')
async def skills():
    from dream.skillkit import get_registry
    from dream.config import CONFIG
    return [{'name': s.name, 'description': s.description} for s in get_registry(CONFIG.skills_dir)]


def _installed_skill(name):
    from dream.skillkit import get_registry
    from dream.config import CONFIG
    skill = next((s for s in get_registry(CONFIG.skills_dir) if s.name == name), None)
    if skill is None:
        raise HTTPException(404, 'Installed skill not found')
    return skill


def _skill_files(skill):
    from pathlib import Path
    root = Path(skill.directory).resolve()
    excluded = {'node_modules', '__pycache__', '.git', '.venv'}
    files = []
    # Walk top-down so bundled dependencies are not traversed at all.
    for directory, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in excluded and not d.startswith('.')
                         and not (Path(directory) / d).is_symlink())
        for name in sorted(names):
            path = Path(directory) / name
            if name.startswith('.') or path.is_symlink() or not path.is_file():
                continue
            files.append({'path': path.relative_to(root).as_posix(), 'size': path.stat().st_size})
            if len(files) >= 1000:
                return files
    return files


@router.get('/skills/{name}')
async def skill_detail(name: str):
    skill = _installed_skill(name)
    return {'name': skill.name, 'description': skill.description, 'files': _skill_files(skill)}


@router.get('/skills/{name}/file')
async def skill_file(name: str, path: str = 'SKILL.md'):
    from pathlib import Path
    skill = _installed_skill(name)
    root = Path(skill.directory).resolve()
    file = (root / path).resolve()
    installed = {entry['path'] for entry in _skill_files(skill)}
    if Path(path).is_absolute() or root not in file.parents or path not in installed:
        raise HTTPException(400, 'Choose a file inside this installed skill')
    if file.stat().st_size > 200000:
        raise HTTPException(413, 'This file is too large to preview (200 KB maximum)')
    try:
        content = file.read_text(encoding='utf-8')
    except UnicodeDecodeError:
        raise HTTPException(415, 'Only text files can be previewed') from None
    return {'path': path, 'content': content}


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
                                      ('registry_agent_mcp','server_key','mcp_keys')]:
            rows = await con.fetch(f'SELECT agent_key,{column} AS value FROM {table} ORDER BY {column}')
            for agent in agents:
                agent[target] = [r['value'] for r in rows if r['agent_key'] == agent['key']]
        profiles = [dict(r) for r in await con.fetch('SELECT * FROM registry_profiles ORDER BY key')]
        tools = [dict(r) for r in await con.fetch('SELECT * FROM registry_tools ORDER BY name')]
        servers = [dict(r) for r in await con.fetch('SELECT * FROM registry_mcp ORDER BY key')]
    for profile in profiles:
        profile['credential_configured'] = credential(profile['model'], profile['api_key_env'])
    url = urlsplit(CONFIG.llm_base_url)
    clean_url = urlunsplit((url.scheme, url.netloc.split('@')[-1], url.path, '', ''))
    return {
        'agents': agents, 'profiles': profiles, 'tools': tools, 'mcp': servers,
        'skills': [{'name': s.name, 'description': s.description} for s in get_registry(CONFIG.skills_dir)],
        'runtime': {'model': CONFIG.model, 'base_url': clean_url,
                    'api_key_env': 'DREAM_LLM_API_KEY' if CONFIG.llm_api_key else '',
                    'credential_configured': bool(CONFIG.llm_api_key) or credential(CONFIG.model, ''),
                    'max_tokens': CONFIG.max_output_tokens, 'retries': CONFIG.model_retries,
                    'reasoning_effort': CONFIG.reasoning_effort, 'browser_enabled': CONFIG.browser_enabled},
    }


@router.get('/profiles')
async def profiles(request: Request):
    async with request.app.state.pool.acquire() as con:
        return [dict(r) for r in await con.fetch('SELECT * FROM registry_profiles ORDER BY key')]


@router.put('/profiles')
async def profile(data: ProfileInput, request: Request):
    return await reg(request).profile(data)


@router.delete('/profiles/{key}')
async def delete_profile(key: str, request: Request):
    async with request.app.state.pool.acquire() as con:
        await con.execute('DELETE FROM registry_profiles WHERE key=$1', key)
    return {'deleted': True}


@router.get('/mcp')
async def servers(request: Request):
    async with request.app.state.pool.acquire() as con:
        return [dict(r) for r in await con.fetch('SELECT * FROM registry_mcp ORDER BY key')]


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


@router.get('/conversations')
async def conversations(request: Request):
    async with request.app.state.pool.acquire() as con:
        return [dict(r) for r in await con.fetch('SELECT * FROM registry_conversations ORDER BY updated_at DESC LIMIT 100')]


@router.post('/conversations', status_code=201)
async def conversation(data: ConversationInput, request: Request):
    return await create_conversation(request.app.state.pool, data.agent_key, data.title, data.task_id, data.profile_key)


@router.get('/conversations/{cid}')
async def get_conversation(cid: uuid.UUID, request: Request):
    async with request.app.state.pool.acquire() as con:
        row = await con.fetchrow('SELECT * FROM registry_conversations WHERE id=$1', cid)
    if not row:
        raise HTTPException(404, 'Conversation not found')
    return dict(row)


@router.post('/conversations/{cid}/messages')
async def message(cid: uuid.UUID, data: MessageInput, request: Request):
    run = asyncio.create_task(run_conversation(request.app.state.pool, cid, data.message))
    request.app.state.agent_runs.add(run)
    def done(task):
        request.app.state.agent_runs.discard(task)
        if not task.cancelled():
            task.exception()  # consume errors even when the HTTP caller disconnected
    run.add_done_callback(done)
    return await asyncio.shield(run)


@router.get('/conversations/{cid}/events')
async def events(cid: uuid.UUID, request: Request, after: int = 0, limit: int = 100):
    if after < 0 or not 1 <= limit <= 100:
        raise HTTPException(422, 'Invalid cursor or limit')
    async with request.app.state.pool.acquire() as con:
        exists = await con.fetchval('SELECT EXISTS(SELECT 1 FROM registry_conversations WHERE id=$1)', cid)
        if not exists:
            raise HTTPException(404, 'Conversation not found')
        rows = await con.fetch('SELECT e.*,s.phase,s.state AS session_state FROM agent_events e '
            'JOIN agent_sessions s ON s.id=e.session_id WHERE s.phase=$1 AND e.id>$2 ORDER BY e.id LIMIT $3',
            f'conversation:{cid}', after, limit+1)
    return {'events': [dict(r) for r in rows[:limit]], 'has_more':len(rows)>limit,
            'next_after':rows[limit-1]['id'] if len(rows)>limit else None}


@router.delete('/conversations/{cid}')
async def delete_conversation(cid: uuid.UUID, request: Request):
    async with request.app.state.pool.acquire() as con:
        row = await con.fetchrow("DELETE FROM registry_conversations WHERE id=$1 AND state<>'running' RETURNING id", cid)
    if not row:
        raise HTTPException(409, 'Conversation is running or not found')
    return {'deleted': True}


@router.get('/jobs')
async def jobs(request: Request, after: int = 0, limit: int = 100):
    if after < 0 or not 1 <= limit <= 100:
        raise HTTPException(422, 'Invalid cursor or limit')
    async with request.app.state.pool.acquire() as con:
        rows = await con.fetch('SELECT j.*,t.agent_key,e.event,e.exploration_id FROM registry_jobs j '
            'JOIN registry_triggers t ON t.id=j.trigger_id JOIN registry_events e ON e.id=j.event_id '
            'WHERE j.id>$1 ORDER BY j.id LIMIT $2', after,limit+1)
    return {'jobs':[dict(r) for r in rows[:limit]],'has_more':len(rows)>limit,
            'next_after':rows[limit-1]['id'] if len(rows)>limit else None}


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
