"""Operator-only graph read models. No agent permissions, mutations or coverage changes."""
from __future__ import annotations

import base64
from contextlib import asynccontextmanager
import hashlib
import json

from .storage import Store
from .storage.base import literal_contains, validate_id
from .storage.report import finding_report_metadata

NODE_KINDS = ('begin', 'goal', 'intent', 'fact', 'finding', 'hint', 'digest')
_NODE_FIELDS = """n.id,n.kind,n.state,n.priority,n.owner,n.blocked_reason,n.created_at,n.updated_at,n.completed_at,
    left(COALESCE(NULLIF(n.payload->>'title',''),NULLIF(n.payload->>'summary',''),NULLIF(n.payload->>'text',''),n.kind),500) AS label"""


class GraphNotFound(ValueError):
    pass


class _Params:
    def __init__(self): self.values = []
    def add(self, value, cast):
        self.values.append(value)
        return f'${len(self.values)}::{cast}'


class _ConnectionPool:
    """Reuse existing Store readers within the same read-only snapshot."""
    def __init__(self, con): self.con = con
    @asynccontextmanager
    async def acquire(self): yield self.con


def _nonnegative(value, name):
    if type(value) is not int or not 0 <= value <= 9223372036854775807:
        raise ValueError(f'{name} must be a nonnegative PostgreSQL bigint')


def _cursor_id(value, name):
    # Cursors are handed back as JS-safe strings; accept them unchanged on the next page.
    if isinstance(value, str) and value.isdigit():
        value = int(value)
    _nonnegative(value, name)
    return value


def _limit(value, name, maximum=500):
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError(f'{name} must be an integer from 1 to {maximum}')


def _filters(kind, allowed, state, query):
    if kind is not None and kind not in allowed:
        raise ValueError('invalid graph node type')
    if state is not None and (not isinstance(state, str) or not 1 <= len(state) <= 80 or '\x00' in state):
        raise ValueError('state must contain 1..80 characters without NUL')
    if not isinstance(query, str) or len(query) > 200 or '\x00' in query:
        raise ValueError('q must contain at most 200 characters without NUL')


def _fingerprint(context):
    return hashlib.sha256(json.dumps(context, sort_keys=True).encode()).hexdigest()[:24]


def _cursor(context, row):
    raw = json.dumps({'v': 1, 'context': _fingerprint(context), 'key': [row['src'], row['dst'], row['rel']]}, separators=(',', ':'))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip('=')


def _parse_cursor(value, context):
    if value is None:
        return 0, 0, ''
    try:
        if not isinstance(value, str) or not 1 <= len(value) <= 1000:
            raise ValueError()
        raw = base64.b64decode(value + '=' * (-len(value) % 4), altchars=b'-_', validate=True)
        item = json.loads(raw)
        if item['v'] != 1 or item['context'] != _fingerprint(context) or len(item['key']) != 3:
            raise ValueError()
        src, dst, rel = item['key']
        validate_id(src, 'cursor source'); validate_id(dst, 'cursor destination')
        if not isinstance(rel, str) or not 1 <= len(rel) <= 200 or '\x00' in rel:
            raise ValueError()
        return src, dst, rel
    except (ValueError, KeyError, TypeError, UnicodeError):
        raise ValueError('invalid edge cursor or cursor belongs to another graph/filter') from None


def _node(row):
    result = dict(row)
    result['id'] = str(result['id'])
    result['key'] = 'node:' + result['id']
    return result


class GraphReader:
    def __init__(self, pool): self.pool = pool

    @asynccontextmanager
    async def _snapshot(self, task_id=None):
        if task_id is not None:
            validate_id(task_id, 'task_id')
        async with self.pool.acquire() as con, con.transaction(isolation='repeatable_read', readonly=True):
            if task_id is not None and not await con.fetchval('SELECT EXISTS(SELECT 1 FROM explorations WHERE id=$1 AND NOT conversation_only)', task_id):
                raise GraphNotFound('task not found')
            yield con

    async def _page(self, con, cte, params, context, *, after_id, node_limit, edge_cursor, edge_limit):
        _nonnegative(after_id, 'after_id'); _limit(node_limit, 'node_limit'); _limit(edge_limit, 'edge_limit')
        src, dst, rel = _parse_cursor(edge_cursor, context)
        # Counts, primary pages and supplemental endpoint nodes share one RR snapshot.
        totals = await con.fetchrow(cte + ' SELECT (SELECT count(*) FROM visible) AS nodes,(SELECT count(*) FROM links) AS edges', *params.values)
        base = list(params.values)
        node_rows = await con.fetch(cte + f' SELECT * FROM visible WHERE id>${len(base)+1}::bigint ORDER BY id LIMIT ${len(base)+2}', *base, after_id, node_limit + 1)
        edge_rows = await con.fetch(cte + f' SELECT * FROM links WHERE (src,dst,rel)>(${len(base)+1}::bigint,${len(base)+2}::bigint,${len(base)+3}::text) '
                                   f'ORDER BY src,dst,rel LIMIT ${len(base)+4}', *base, src, dst, rel, edge_limit + 1)
        nodes, edges = node_rows[:node_limit], edge_rows[:edge_limit]
        main_ids = {r['id'] for r in nodes}
        missing = sorted({r[k] for r in edges for k in ('src', 'dst')} - main_ids)
        endpoints = await con.fetch(cte + f' SELECT * FROM visible WHERE id=ANY(${len(base)+1}::bigint[]) ORDER BY id', *base, missing) if missing else []
        return {'schema_version': 1, 'view': context['view'], 'task_id': str(context['task_id']) if context.get('task_id') is not None else None,
                'snapshot_at': await con.fetchval('SELECT transaction_timestamp()'),
                'nodes': [_node(r) for r in nodes], 'edge_nodes': [_node(r) for r in endpoints],
                'edges': [{'src': str(r['src']), 'dst': str(r['dst']), 'rel': r['rel']} for r in edges],
                'total_nodes': totals['nodes'], 'total_edges': totals['edges'],
                'filters': {k: v for k, v in context.items() if k not in ('view', 'task_id')},
                'page': {'nodes': {'after_id': str(after_id), 'limit': node_limit, 'has_more': len(node_rows) > node_limit,
                                   'next_after_id': str(nodes[-1]['id']) if nodes else str(after_id)},
                         'edges': {'limit': edge_limit, 'has_more': len(edge_rows) > edge_limit,
                                   'next_cursor': _cursor(context, edges[-1]) if edges else edge_cursor}}}

    async def exploration(self, task_id, *, kind=None, state=None, q='', node_id=None,
                          after_id=0, node_limit=100, edge_cursor=None, edge_limit=200):
        _filters(kind, NODE_KINDS, state, q)
        if node_id is not None: validate_id(node_id, 'node_id')
        async with self._snapshot(task_id) as con:
            if node_id is not None and not await con.fetchval('SELECT EXISTS(SELECT 1 FROM exploration_nodes WHERE exploration_id=$1 AND id=$2)', task_id, node_id):
                raise GraphNotFound('node not found in this task')
            p = _Params(); task = p.add(task_id, 'bigint')
            terms = [f'n.exploration_id={task}']
            if kind: terms.append('n.kind=' + p.add(kind, 'text'))
            if state: terms.append('n.state=' + p.add(state, 'text'))
            if q: terms.append('n.payload::text ILIKE ' + p.add(literal_contains(q), 'text'))
            focus = ''
            if node_id is not None:
                nid = p.add(node_id, 'bigint')
                # One-hop focus, retaining only edges fully owned by this task.
                focus = f" AND (n.id={nid} OR n.id IN (SELECT e.src_id FROM exploration_edges e JOIN exploration_nodes d ON d.id=e.dst_id AND d.exploration_id={task} WHERE e.exploration_id={task} AND e.dst_id={nid}) OR n.id IN (SELECT e.dst_id FROM exploration_edges e JOIN exploration_nodes s ON s.id=e.src_id AND s.exploration_id={task} WHERE e.exploration_id={task} AND e.src_id={nid}))"
            cte = 'WITH visible AS (SELECT ' + _NODE_FIELDS + ' FROM exploration_nodes n WHERE ' + ' AND '.join(terms) + focus + '), '
            cte += f'links AS (SELECT e.src_id AS src,e.dst_id AS dst,e.rel FROM exploration_edges e JOIN visible s ON s.id=e.src_id JOIN visible d ON d.id=e.dst_id WHERE e.exploration_id={task})'
            context = {'view': 'exploration', 'task_id': task_id, 'kind': kind, 'state': state, 'q': q, 'node_id': node_id}
            return await self._page(con, cte, p, context, after_id=after_id, node_limit=node_limit, edge_cursor=edge_cursor, edge_limit=edge_limit)

    async def node_detail(self, task_id, node_id):
        validate_id(node_id, 'node_id')
        async with self._snapshot(task_id) as con:
            detail = await Store(_ConnectionPool(con), task_id).node_detail(node_id)
            if detail is None: raise GraphNotFound('node not found in this task')
            extra = await con.fetchrow('SELECT priority,created_at,updated_at,completed_at,evidence_version,report_evidence_version FROM exploration_nodes WHERE exploration_id=$1 AND id=$2', task_id, node_id)
            detail.update(dict(extra))
            if detail['kind'] == 'finding':
                payload = detail['payload'] if isinstance(detail['payload'], dict) else {}
                detail.update(finding_report_metadata(payload.get('report'), extra['evidence_version'], extra['report_evidence_version']))
            for key in ('parents', 'yields'): detail[key] = [str(i) for i in detail[key]]
            if detail['exposure_id'] is not None: detail['exposure_id'] = str(detail['exposure_id'])
            if detail['from_intent'] is not None: detail['from_intent'] = str(detail['from_intent'])
            detail['id'], detail['task_id'] = str(node_id), str(task_id)
            detail['edge_count'] = await con.fetchval('SELECT count(*) FROM exploration_edges e JOIN exploration_nodes s ON s.id=e.src_id AND s.exploration_id=$1 JOIN exploration_nodes d ON d.id=e.dst_id AND d.exploration_id=$1 WHERE e.exploration_id=$1 AND (e.src_id=$2 OR e.dst_id=$2)', task_id, node_id)
            return detail

    async def history(self, task_id, intent_id=None, *, after_id=0, limit=100):
        if intent_id is not None: validate_id(intent_id, 'intent_id')
        _nonnegative(after_id, 'after_id'); _limit(limit, 'limit', 100)
        async with self._snapshot(task_id) as con:
            if intent_id is not None and not await con.fetchval("SELECT EXISTS(SELECT 1 FROM exploration_nodes WHERE exploration_id=$1 AND id=$2 AND kind='intent')", task_id, intent_id):
                raise GraphNotFound('intent not found in this task')
            # Preserve recorded model/tool payloads; no inferred provider thinking.
            page = await Store(_ConnectionPool(con), task_id).read_agent_events(intent_id=intent_id, after_id=after_id, limit=limit)
            sessions = list({event['session_id'] for event in page['events']})
            runs = list({event['run_id'] for event in page['events']})
            starts = await con.fetch("SELECT e.session_id,e.run_id,e.name FROM agent_events e JOIN agent_sessions s ON s.id=e.session_id "
                                     "WHERE s.exploration_id=$1 AND e.kind='tool_start' AND e.session_id=ANY($2::bigint[]) AND e.run_id=ANY($3::text[])", task_id, sessions, runs) if sessions else []
            names = {(r['session_id'], r['run_id']): r['name'] for r in starts}
            for event in page['events']:
                if event['kind'] in ('tool_start', 'tool_end', 'tool_error'):
                    event['tool_name'] = event['name'] or names.get((event['session_id'], event['run_id']))
                event['id'], event['session_id'] = str(event['id']), str(event['session_id'])
                if event['node_id'] is not None: event['node_id'] = str(event['node_id'])
            for session in page['sessions']:
                session['id'] = str(session['id'])
                if session['node_id'] is not None: session['node_id'] = str(session['node_id'])
            page['task_id'], page['next_after_id'] = str(task_id), str(page['next_after_id'])
            return page
