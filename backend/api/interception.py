"""Authenticated rule management and operator decisions."""
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from pydantic import Field, StrictBool

from dream.registry import Input
from dream.mcp_runtime import runtime_tool_name
from dream.storage.interception import Interception, RuleInput
from .registry import authenticated
from .graphs import AfterID, PageSize, no_store

router = APIRouter(prefix='/api/intercept', dependencies=[Depends(authenticated), Depends(no_store)])
RowId = Annotated[int, Path(ge=1, le=9223372036854775807)]


class RuleEnabled(Input):
    enabled: StrictBool


class ApprovalDecision(Input):
    action: Literal['allow', 'deny']


class ToolScope(Input):
    tools: list[Annotated[str, Field(min_length=1, max_length=200, pattern=r'^[A-Za-z0-9_-]+$')]] | None = Field(max_length=2000)


def storage(request: Request):
    return Interception(request.app.state.pool)


def serialize(row):
    return {key: str(value) if value is not None and key in ('id', 'task_id', 'rule_id') else value
            for key, value in row.items()}


@router.get('/scope')
async def get_scope(request: Request):
    async with request.app.state.pool.acquire() as con:
        tools = await con.fetchval('SELECT intercept_tools FROM system_governance WHERE singleton')
        builtins = await con.fetch('SELECT name FROM registry_tools WHERE enabled ORDER BY name')
        servers = await con.fetch('SELECT key,tools FROM registry_mcp WHERE enabled ORDER BY key')
    available = {r['name'] for r in builtins}
    from dream.agent_runtime import BASE_TOOL_NAMES
    available.update(BASE_TOOL_NAMES)  # base tools aren't catalog rows but are interceptable at runtime
    for server in servers:
        for tool in server['tools']:
            try:
                available.add(runtime_tool_name(server['key'], tool['name']))
            except ValueError:
                continue
    return {'tools': tools, 'available': sorted(available)}


@router.put('/scope')
async def save_scope(body: ToolScope, request: Request):
    names = sorted(set(body.tools)) if body.tools is not None else None
    async with request.app.state.pool.acquire() as con:
        await con.execute("""
            INSERT INTO system_governance (singleton, intercept_tools) VALUES (true,$1)
            ON CONFLICT (singleton) DO UPDATE SET intercept_tools=EXCLUDED.intercept_tools
        """, names)
    return {'tools': names}


@router.get('/rules')
async def list_rules(request: Request):
    return [serialize(row) for row in await storage(request).rules()]


@router.post('/rules', status_code=201)
async def create_rule(body: RuleInput, request: Request):
    return serialize(await storage(request).save_rule(body))


@router.put('/rules/{rule_id}')
async def update_rule(rule_id: RowId, body: RuleInput, request: Request):
    row = await storage(request).save_rule(body, rule_id)
    if row is None:
        raise HTTPException(404, 'Interception rule not found')
    return serialize(row)


@router.patch('/rules/{rule_id}')
async def toggle_rule(rule_id: RowId, body: RuleEnabled, request: Request):
    row = await storage(request).set_enabled(rule_id, body.enabled)
    if row is None:
        raise HTTPException(404, 'Interception rule not found')
    return serialize(row)


@router.delete('/rules/{rule_id}')
async def delete_rule(rule_id: RowId, request: Request):
    if await storage(request).delete_rule(rule_id) is None:
        raise HTTPException(404, 'Interception rule not found')
    return {'id': str(rule_id)}


@router.get('/approvals')
async def list_approvals(request: Request):
    return [serialize(row) for row in await storage(request).approvals()]


@router.get('/approvals/pending')
async def pending_approvals(request: Request):
    return [serialize(row) for row in await storage(request).approvals(pending_only=True)]


@router.get('/approvals/history')
async def approval_history(request: Request, before_id: AfterID | None = None, limit: PageSize = 20,
                           status: Literal['allowed', 'denied', 'timeout', 'cancelled'] | None = None,
                           q: str = Query(default='', max_length=200)):
    rows = await storage(request).history(status, q.strip(), before_id, limit + 1)
    return {'items': [serialize(row) for row in rows[:limit]],
            'next_before_id': str(rows[limit - 1]['id']) if len(rows) > limit else None}


@router.get('/approvals/{approval_id}')
async def approval_detail(approval_id: RowId, request: Request):
    row = await storage(request).approval(approval_id)
    if row is None:
        raise HTTPException(404, 'Approval record not found')
    return serialize(row)


@router.post('/approvals/{approval_id}/decide')
async def decide_approval(approval_id: RowId, body: ApprovalDecision, request: Request):
    row = await storage(request).decide(approval_id, body.action)
    if row is None:
        raise HTTPException(409, 'This approval is no longer pending. Refresh the records.')
    return serialize(row)
