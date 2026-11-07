"""Explicit, direct, read-only source context. Never contributes to local coverage."""
from contextlib import asynccontextmanager
from .base import validate_id, literal_contains

MAX_SOURCES = 8
TERMINAL_INTENTS = ('done', 'blocked', 'exhausted', 'stopped')


async def insert_sources(con, task_id, source_task_ids):
    if source_task_ids is None:
        return
    if not isinstance(source_task_ids, list) or len(source_task_ids) > MAX_SOURCES:
        raise ValueError('source_task_ids must contain at most 8 direct task IDs')
    ids = [validate_id(value, 'source_task_id') for value in source_task_ids]
    if len(set(ids)) != len(ids) or task_id in ids:
        raise ValueError('source task IDs must be distinct and cannot reference this task')
    rows = await con.fetch('SELECT id FROM explorations WHERE id=ANY($1::bigint[]) AND NOT conversation_only ORDER BY id FOR KEY SHARE', ids)
    if len(rows) != len(ids):
        raise ValueError('source task not found')
    await con.executemany('INSERT INTO task_sources(exploration_id,source_task_id,position) VALUES($1,$2,$3)',
                          [(task_id, source, index) for index, source in enumerate(ids)])


def provenance(item, owner, current):
    item = dict(item)
    if owner != current:
        item.update(source_task_id=owner, inherited=True, read_only=True)
    return item


class SourceContextMixin:
    async def source_tasks(self):
        async with self.pool.acquire() as con:
            return [dict(r) for r in await con.fetch(
                'SELECT e.id AS source_task_id,e.goal,e.description,e.status FROM task_sources s '
                'JOIN explorations e ON e.id=s.source_task_id WHERE s.exploration_id=$1 ORDER BY s.position', self.exp_id)]

    async def context_nodes(self, kind, *, after_id=0, limit=20, query=''):
        if kind not in ('fact', 'finding'):
            raise ValueError('context kind must be fact or finding')
        if type(after_id) is not int or not 0 <= after_id <= 9223372036854775807:
            raise ValueError('invalid after_id')
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError('limit must be between 1 and 100')
        if not isinstance(query, str) or len(query) > 200 or '\x00' in query:
            raise ValueError('query must contain at most 200 characters')
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                'SELECT n.id,n.exploration_id,n.kind,n.state,n.payload FROM exploration_nodes n '
                'WHERE (n.exploration_id=$1 OR n.exploration_id IN '
                '(SELECT source_task_id FROM task_sources WHERE exploration_id=$1)) '
                'AND n.kind=$2 AND n.id>$3 AND n.payload::text ILIKE $4 ORDER BY n.id LIMIT $5',
                self.exp_id, kind, after_id, literal_contains(query), limit+1)
        items = [provenance(r, r['exploration_id'], self.exp_id) for r in rows[:limit]]
        return {'nodes': items, 'has_more': len(rows)>limit,
                'next_after_id': items[-1]['id'] if len(rows)>limit else None}

    async def context_owner(self, node_id, *, kind=None):
        validate_id(node_id, 'node_id')
        async with self.pool.acquire() as con:
            row = await con.fetchrow(
                'SELECT exploration_id,kind,state FROM exploration_nodes n WHERE id=$2 '
                'AND (exploration_id=$1 OR (exploration_id IN '
                '(SELECT source_task_id FROM task_sources WHERE exploration_id=$1) '
                "AND (kind IN ('fact','finding') OR (kind='intent' AND state=ANY($3::text[])))))",
                self.exp_id, node_id, list(TERMINAL_INTENTS))
        if row is None or (kind and row['kind'] != kind):
            raise ValueError('node not found in this task or its direct sources')
        return row['exploration_id']

    async def context_node(self, node_id):
        from . import Store
        owner = await self.context_owner(node_id)
        node = await Store(self.pool, owner).node_detail(node_id)
        if node is None or (owner != self.exp_id and node['kind']=='intent' and node['state'] not in TERMINAL_INTENTS):
            raise ValueError('node not found')
        return provenance(node, owner, self.exp_id)

    async def context_evidence(self, finding_id, binding_id=None, *, after_position=-1, limit=50):
        from . import Store
        owner = await self.context_owner(finding_id, kind='finding')
        result = await Store(self.pool, owner).get_finding_evidence(
            finding_id, binding_id, after_position=after_position, limit=limit)
        return provenance(result, owner, self.exp_id)

    async def context_worker_output(self, intent_id):
        async with self._context_intent(intent_id) as (store, owner):
            result = await store.get_worker_output(intent_id)
        return provenance(result, owner, self.exp_id)

    async def context_worker_trace(self, intent_id, after_id=0, limit=20, query='', step_ids=None):
        async with self._context_intent(intent_id) as (store, owner):
            result = await store.get_worker_trace(intent_id, after_id, limit, query, step_ids)
        return provenance(result, owner, self.exp_id)

    @asynccontextmanager
    async def _context_intent(self, intent_id):
        from . import Store
        owner = await self.context_owner(intent_id, kind='intent')
        # Hold the terminal source row while reading; reopening cannot race the
        # check and expose an in-progress source worker to a child task.
        async with self.pool.acquire() as con, con.transaction():
            from ..graph_reader import _ConnectionPool
            if owner != self.exp_id and not await con.fetchval(
                "SELECT id FROM exploration_nodes WHERE id=$1 AND exploration_id=$2 AND kind='intent' AND state=ANY($3::text[]) FOR SHARE",
                intent_id, owner, list(TERMINAL_INTENTS)):
                raise ValueError('source intent is no longer terminal')
            yield Store(_ConnectionPool(con), owner), owner

    async def context_overview(self):
        result = await self.graph_overview()
        result['related_tasks'] = []
        for source in await self.source_tasks():
            async with self.pool.acquire() as con:
                facts = await con.fetch("SELECT id,kind,state,left(COALESCE(payload->>'summary',payload->>'title',''),500) AS summary FROM exploration_nodes WHERE exploration_id=$1 AND kind IN ('fact','finding') ORDER BY id DESC LIMIT 10", source['source_task_id'])
            result['related_tasks'].append({**source, 'read_only': True,
                'recent_results': [provenance(r, source['source_task_id'], self.exp_id) for r in facts]})
        return result
