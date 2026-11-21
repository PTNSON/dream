"""Operator-only graph read models. No agent permissions, mutations or coverage changes."""
from __future__ import annotations

import base64
from contextlib import asynccontextmanager
import hashlib
import json

from .storage import Store
from .storage.base import literal_contains, validate_id
from .storage.report import finding_report_metadata

ASSET_TYPES = ('root_domain', 'subdomain', 'ip', 'service', 'endpoint')
NODE_KINDS = ('begin', 'goal', 'intent', 'fact', 'finding', 'hint', 'digest')
_NODE_FIELDS = """n.id,n.kind,n.state,n.priority,n.owner,n.blocked_reason,n.created_at,n.updated_at,n.completed_at,
    left(COALESCE(NULLIF(n.payload->>'title',''),NULLIF(n.payload->>'summary',''),NULLIF(n.payload->>'text',''),n.kind),500) AS label"""
_ASSET_FIELDS = '''a.id,a.type,a.key,a.payload,a.company_id,a.company_source,
    (SELECT name FROM companies WHERE id=a.company_id) AS company_name,a.created_at,a.last_seen'''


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


def _asset(row, policy=None):
    result = dict(row)
    data = result.pop('payload') or {}
    result['id'] = str(result['id'])
    result['canonical_key'] = result.pop('key')
    result['key'] = 'asset:' + result['id']
    result['label'] = str(data.get('url') or data.get('domain') or data.get('ip') or result['canonical_key'])[:500]
    if policy is not None:
        targeted, concluded = result.pop('targeted'), result.pop('concluded')
        result['in_scope'] = result.pop('scope_match')
        result['coverage_eligible'] = targeted
        result['tested'] = result['coverage_eligible'] and concluded
        result['context_only'] = not result['direct']
    else:
        result['context_only'] = not result['matches_filter']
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

    async def _page(self, con, cte, params, context, *, after_id, node_limit, edge_cursor, edge_limit, asset=False, policy=None):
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
        render = (lambda row: _asset(row, policy)) if asset else _node
        return {'schema_version': 1, 'view': context['view'], 'task_id': str(context['task_id']) if context.get('task_id') is not None else None,
                'snapshot_at': await con.fetchval('SELECT transaction_timestamp()'),
                'nodes': [render(r) for r in nodes], 'edge_nodes': [render(r) for r in endpoints],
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

    def _asset_cte(self, p, task_id, atype, query, targets=None):
        terms = []
        if atype: terms.append('a.type=' + p.add(atype, 'text'))
        if query: terms.append('a.key ILIKE ' + p.add(literal_contains(query), 'text'))
        match = ' AND '.join(terms) or 'true'
        if task_id is None:
            if not atype and not query:
                return ('WITH visible AS (SELECT ' + _ASSET_FIELDS + ',true AS matches_filter FROM assets a), '
                        'links AS (SELECT parent_id AS src,child_id AS dst,rel FROM asset_edges)')
            return ('WITH RECURSIVE seeds AS (SELECT a.id FROM assets a WHERE ' + match + '), '
                    'tree(id) AS (SELECT id FROM seeds UNION SELECT e.parent_id FROM asset_edges e JOIN tree t ON t.id=e.child_id), '
                    'visible AS (SELECT ' + _ASSET_FIELDS + ',EXISTS(SELECT 1 FROM seeds s WHERE s.id=a.id) AS matches_filter '
                    'FROM assets a JOIN tree t ON t.id=a.id), '
                    'links AS (SELECT e.parent_id AS src,e.child_id AS dst,e.rel FROM asset_edges e JOIN visible s ON s.id=e.parent_id JOIN visible d ON d.id=e.child_id)')
        task = p.add(task_id, 'bigint')
        target_ids = p.add([r['id'] for r in (targets or [])], 'bigint[]')
        scope_ids = p.add([r['id'] for r in (targets or []) if r['in_scope']], 'bigint[]')
        inherited_ids = p.add([r['id'] for r in (targets or []) if r['inherited']], 'bigint[]')
        return (f'WITH RECURSIVE anchored AS (SELECT ea.asset_id AS id, '
                f"bool_or(n.kind='fact') AS concluded,count(*) FILTER(WHERE n.kind='intent') AS intent_count, "
                "count(*) FILTER(WHERE n.kind='fact') AS fact_count,count(*) FILTER(WHERE n.kind='finding') AS finding_count "
                f'FROM exploration_anchors ea JOIN exploration_nodes n ON n.id=ea.node_id WHERE n.exploration_id={task} GROUP BY ea.asset_id), '
                f'associated AS (SELECT unnest({target_ids}) AS id), '
                f'seeds AS (SELECT a.id FROM assets a JOIN associated t ON t.id=a.id WHERE {match}), '
                'tree(id) AS (SELECT id FROM seeds UNION SELECT e.parent_id FROM asset_edges e JOIN tree t ON t.id=e.child_id), '
                'visible AS (SELECT ' + _ASSET_FIELDS + ',EXISTS(SELECT 1 FROM associated s WHERE s.id=a.id) AS direct, '
                'EXISTS(SELECT 1 FROM seeds s WHERE s.id=a.id) AS matches_filter, '
                f'(a.id=ANY({target_ids})) AS targeted,(a.id=ANY({scope_ids})) AS scope_match, '
                f'(a.id=ANY({inherited_ids})) AS inherited,COALESCE(r.concluded,false) AS concluded, '
                'COALESCE(r.intent_count,0) AS intent_count,COALESCE(r.fact_count,0) AS fact_count,COALESCE(r.finding_count,0) AS finding_count '
                'FROM assets a JOIN tree t ON t.id=a.id LEFT JOIN anchored r ON r.id=a.id), '
                'links AS (SELECT e.parent_id AS src,e.child_id AS dst,e.rel FROM asset_edges e JOIN visible s ON s.id=e.parent_id JOIN visible d ON d.id=e.child_id)')

    async def assets(self, task_id=None, *, type=None, q='', after_id=0, node_limit=100, edge_cursor=None, edge_limit=200):
        _filters(type, ASSET_TYPES, None, q)
        async with self._snapshot(task_id) as con:
            store = Store(_ConnectionPool(con), task_id) if task_id is not None else None
            targets = await store._target_assets(con) if store else None
            p = _Params(); cte = self._asset_cte(p, task_id, type, q, targets)
            policy = await store._scope_policy(con) if store else None
            context = {'view': 'task_assets' if store else 'global_assets', 'task_id': task_id, 'type': type, 'q': q}
            result = await self._page(con, cte, p, context, after_id=after_id, node_limit=node_limit, edge_cursor=edge_cursor, edge_limit=edge_limit, asset=True, policy=policy)
            result['edge_direction'] = 'parent_to_child'
            if store: result['coverage'] = await store._coverage(con)
            return result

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
            for key in ('parents', 'yields', 'asset_ids'): detail[key] = [str(i) for i in detail[key]]
            if detail['from_intent'] is not None: detail['from_intent'] = str(detail['from_intent'])
            detail['id'], detail['task_id'] = str(node_id), str(task_id)
            detail['edge_count'] = await con.fetchval('SELECT count(*) FROM exploration_edges e JOIN exploration_nodes s ON s.id=e.src_id AND s.exploration_id=$1 JOIN exploration_nodes d ON d.id=e.dst_id AND d.exploration_id=$1 WHERE e.exploration_id=$1 AND (e.src_id=$2 OR e.dst_id=$2)', task_id, node_id)
            return detail

    async def asset_detail(self, asset_id, task_id=None):
        validate_id(asset_id, 'asset_id')
        async with self._snapshot(task_id) as con:
            store = Store(_ConnectionPool(con), task_id) if task_id is not None else None
            p = _Params(); cte = self._asset_cte(p, task_id, None, '', await store._target_assets(con) if store else None)
            row = await con.fetchrow(cte + f' SELECT * FROM visible WHERE id=${len(p.values)+1}', *p.values, asset_id)
            if row is None: raise GraphNotFound('asset not found in this graph')
            policy = await Store(_ConnectionPool(con), task_id)._scope_policy(con) if task_id is not None else None
            result = _asset(row, policy); result['payload'] = row['payload']; result['task_id'] = str(task_id) if task_id is not None else None
            counts = await con.fetchrow(cte + f' SELECT count(*) FILTER(WHERE dst=${len(p.values)+1}) AS parents,count(*) FILTER(WHERE src=${len(p.values)+1}) AS children FROM links', *p.values, asset_id)
            result.update(dict(counts))
            return result

    async def asset_list(self, task_id=None, *, type=None, q='', after_id=0, limit=50):
        _filters(type, ASSET_TYPES, None, q)
        _nonnegative(after_id, 'after_id')
        _limit(limit, 'limit')
        async with self._snapshot(task_id) as con:
            params = _Params()
            where = []
            targets = {}
            if task_id is not None:
                targets = {asset['id']: asset for asset in await Store(_ConnectionPool(con), task_id)._target_assets(con)}
                where.append('a.id=ANY(' + params.add(list(targets), 'bigint[]') + ')')

            counts_sql = 'SELECT a.type, count(*) AS count FROM assets a'
            if where:
                counts_sql += ' WHERE ' + ' AND '.join(where)
            counts = {row['type']: row['count'] for row in
                      await con.fetch(counts_sql + ' GROUP BY a.type', *params.values)}

            if type:
                where.append('a.type=' + params.add(type, 'text'))
            if q:
                where.append('a.key ILIKE ' + params.add(literal_contains(q), 'text'))
            match = ' AND '.join(where) or 'true'
            total = await con.fetchval('SELECT count(*) FROM assets a WHERE ' + match, *params.values)
            cursor = params.add(after_id, 'bigint')
            size = params.add(limit + 1, 'int')
            link_field = 'false'
            if task_id is not None:
                task = params.add(task_id, 'bigint')
                link_field = ('EXISTS(SELECT 1 FROM task_scope ts WHERE ts.asset_id=a.id '
                              f"AND ts.exploration_id={task} AND ts.source='manual')")
            rows = await con.fetch(
                f'SELECT {_ASSET_FIELDS},true AS matches_filter,{link_field} AS manually_linked '
                f'FROM assets a WHERE {match} AND a.id>{cursor} ORDER BY a.id LIMIT {size}',
                *params.values)
            items = []
            for row in rows[:limit]:
                item = _asset(row)
                payload = row['payload'] or {}
                item['fields'] = {key: payload[key] for key in (
                    'method', 'port', 'status_code', 'title', 'ip', 'icp', 'protocol'
                ) if key in payload and isinstance(payload[key], (str, int))}
                if item['company_id'] is not None:
                    item['company_id'] = str(item['company_id'])
                if task_id is not None:
                    target = targets[row['id']]
                    item.update(in_scope=target['in_scope'], tested=target['tested'])
                items.append(item)
            return {'assets': items, 'counts': counts, 'total': total,
                    'next_after_id': items[-1]['id'] if len(rows) > limit else None}

    async def asset_neighbors(self, asset_id, task_id=None, *, direction='children', after_id=0, limit=100):
        validate_id(asset_id, 'asset_id'); _nonnegative(after_id, 'after_id'); _limit(limit, 'limit')
        if direction not in ('children', 'parents'): raise ValueError('direction must be children or parents')
        async with self._snapshot(task_id) as con:
            store = Store(_ConnectionPool(con), task_id) if task_id is not None else None
            p = _Params(); cte = self._asset_cte(p, task_id, None, '', await store._target_assets(con) if store else None)
            center = await con.fetchrow(cte + f' SELECT * FROM visible WHERE id=${len(p.values)+1}', *p.values, asset_id)
            if center is None: raise GraphNotFound('asset not found in this graph')
            source, target = ('src', 'dst') if direction == 'children' else ('dst', 'src')
            rows = await con.fetch(cte + f' SELECT v.*,l.src,l.dst,l.rel FROM links l JOIN visible v ON v.id=l.{target} '
                f'WHERE l.{source}=${len(p.values)+1} AND v.id>${len(p.values)+2} ORDER BY v.id LIMIT ${len(p.values)+3}', *p.values, asset_id, after_id, limit + 1)
            policy = await Store(_ConnectionPool(con), task_id)._scope_policy(con) if task_id is not None else None
            nodes, edges = [], []
            for row in rows[:limit]:
                item = dict(row)
                edges.append({'src': str(item.pop('src')), 'dst': str(item.pop('dst')), 'rel': item.pop('rel')})
                nodes.append(_asset(item, policy))
            return {'task_id': str(task_id) if task_id is not None else None, 'center': _asset(center, policy), 'direction': direction,
                    'nodes': nodes, 'edges': edges, 'has_more': len(rows) > limit,
                    'next_after_id': str(rows[limit-1]['id']) if len(rows) > limit else None}

    async def asset_tasks(self, asset_id, *, after_id=0, limit=100):
        validate_id(asset_id, 'asset_id'); _nonnegative(after_id, 'after_id'); _limit(limit, 'limit')
        async with self._snapshot() as con:
            if not await con.fetchval('SELECT EXISTS(SELECT 1 FROM assets WHERE id=$1)', asset_id):
                raise GraphNotFound('asset not found')
            rows = await con.fetch(
                'WITH refs AS (SELECT n.exploration_id AS id,true AS anchored,false AS scoped FROM exploration_anchors ea '
                'JOIN exploration_nodes n ON n.id=ea.node_id WHERE ea.asset_id=$1 UNION ALL '
                'SELECT exploration_id,false,true FROM task_scope WHERE asset_id=$1), '
                'grouped AS (SELECT id,bool_or(anchored) AS anchored,bool_or(scoped) AS in_task_scope FROM refs GROUP BY id) '
                'SELECT e.id,e.goal,e.status,g.anchored,g.in_task_scope FROM grouped g JOIN explorations e ON e.id=g.id '
                'WHERE e.id>$2 AND NOT e.conversation_only ORDER BY e.id LIMIT $3', asset_id, after_id, limit + 1)
            items = [{**dict(row), 'id': str(row['id'])} for row in rows[:limit]]
            return {'asset_id': str(asset_id), 'tasks': items, 'has_more': len(rows) > limit,
                    'next_after_id': str(rows[limit-1]['id']) if len(rows) > limit else None}

    async def asset_references(self, task_id, asset_id, *, kind=None, after_id=0, limit=100):
        validate_id(asset_id, 'asset_id'); _nonnegative(after_id, 'after_id'); _limit(limit, 'limit')
        _filters(kind, NODE_KINDS, None, '')
        async with self._snapshot(task_id) as con:
            store = Store(_ConnectionPool(con), task_id)
            p = _Params(); cte = self._asset_cte(p, task_id, None, '', await store._target_assets(con))
            if not await con.fetchval(cte + f' SELECT EXISTS(SELECT 1 FROM visible WHERE id=${len(p.values)+1})', *p.values, asset_id):
                raise GraphNotFound('asset not found in this task graph')
            rows = await con.fetch('SELECT ' + _NODE_FIELDS + ' FROM exploration_anchors ea JOIN exploration_nodes n ON n.id=ea.node_id '
                                   'WHERE n.exploration_id=$1 AND ea.asset_id=$2 AND ($3::text IS NULL OR n.kind=$3) AND n.id>$4 ORDER BY n.id LIMIT $5', task_id, asset_id, kind, after_id, limit + 1)
            return {'task_id': str(task_id), 'asset_id': str(asset_id), 'nodes': [_node(r) for r in rows[:limit]],
                    'has_more': len(rows) > limit, 'next_after_id': str(rows[limit-1]['id']) if len(rows) > limit else None}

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
