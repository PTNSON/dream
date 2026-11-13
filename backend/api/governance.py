"""Operator-managed asset deny rules and the durable in-app notification channel."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request

from dream.storage.asset_blocking import AssetBlockInput, list_blocks
from .graphs import AfterID, PageSize, no_store
from .interception import RowId, RuleEnabled, serialize
from .registry import authenticated

router = APIRouter(prefix='/api', dependencies=[Depends(authenticated), Depends(no_store)])


def found(row):
    if row is None:
        raise HTTPException(404, 'Asset blocking rule not found')
    return serialize(row)


@router.get('/asset-blocks')
async def blocks(request: Request):
    async with request.app.state.pool.acquire() as con:
        return [serialize(row) for row in await list_blocks(con)]


@router.post('/asset-blocks', status_code=201)
async def create_block(body: AssetBlockInput, request: Request):
    async with request.app.state.pool.acquire() as con:
        row = await con.fetchrow("""
            INSERT INTO asset_block_rules (kind,pattern,note,enabled) VALUES ($1,$2,$3,$4) RETURNING *
        """, body.kind, body.pattern, body.note, body.enabled)
    return serialize(row)


@router.put('/asset-blocks/{rule_id}')
async def edit_block(rule_id: RowId, body: AssetBlockInput, request: Request):
    async with request.app.state.pool.acquire() as con:
        row = await con.fetchrow("""
            UPDATE asset_block_rules SET kind=$2,pattern=$3,note=$4,enabled=$5 WHERE id=$1 RETURNING *
        """, rule_id, body.kind, body.pattern, body.note, body.enabled)
    return found(row)


@router.patch('/asset-blocks/{rule_id}')
async def enable_block(rule_id: RowId, body: RuleEnabled, request: Request):
    async with request.app.state.pool.acquire() as con:
        row = await con.fetchrow(
            'UPDATE asset_block_rules SET enabled=$2 WHERE id=$1 RETURNING *', rule_id, body.enabled,
        )
    return found(row)


@router.delete('/asset-blocks/{rule_id}')
async def delete_block(rule_id: RowId, request: Request):
    async with request.app.state.pool.acquire() as con:
        row = await con.fetchrow('DELETE FROM asset_block_rules WHERE id=$1 RETURNING id', rule_id)
    return found(row)


@router.get('/notifications/settings')
async def notification_settings(request: Request):
    async with request.app.state.pool.acquire() as con:
        stats = await con.fetchrow("""
            SELECT count(*) AS total, count(*) FILTER (WHERE delivered_at >= date_trunc('day', now(), 'Asia/Ho_Chi_Minh')) AS today,
                max(delivered_at) AS last_delivery,
                COALESCE((SELECT notifications_enabled FROM system_governance WHERE singleton),true) AS enabled
            FROM notification_deliveries
        """)
    return dict(stats)


@router.put('/notifications/settings')
async def set_notifications(body: RuleEnabled, request: Request):
    async with request.app.state.pool.acquire() as con:
        await con.execute("""
            INSERT INTO system_governance (singleton, notifications_enabled) VALUES (true,$1)
            ON CONFLICT (singleton) DO UPDATE SET notifications_enabled=EXCLUDED.notifications_enabled
        """, body.enabled)
    return {'enabled': body.enabled}


@router.get('/notifications/deliveries')
async def deliveries(request: Request, before_id: AfterID | None = None, limit: PageSize = 50,
                     event: Literal['finding.created', 'task.completed', 'task.timeout'] | None = None):
    async with request.app.state.pool.acquire() as con:
        rows = await con.fetch("""
            SELECT d.id, d.delivered_at, e.exploration_id AS task_id, e.event, e.data
            FROM notification_deliveries d JOIN registry_events e ON e.id=d.id
            WHERE ($1::bigint IS NULL OR d.id<$1)
                AND ($3::text IS NULL OR e.event=$3)
            ORDER BY d.id DESC LIMIT $2
        """, before_id, limit + 1, event)
    return {'items': [serialize(row) for row in rows[:limit]],
            'next_before_id': str(rows[limit - 1]['id']) if len(rows) > limit else None}
