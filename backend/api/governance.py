"""The durable in-app notification channel."""
from typing import Literal

from fastapi import APIRouter, Depends, Request

from .graphs import AfterID, PageSize, no_store
from .interception import RuleEnabled, serialize
from .registry import authenticated

router = APIRouter(prefix='/api', dependencies=[Depends(authenticated), Depends(no_store)])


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
