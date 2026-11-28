"""Cross-task Findings views over Dream's saved graph."""
from dataclasses import dataclass

from .graph_reader import GraphNotFound, GraphReader, _Params
from .storage.base import literal_contains, validate_id

SEVERITIES = ('critical', 'high', 'medium', 'low', 'info', 'unrated')


@dataclass(frozen=True)
class FindingFilters:
    q: str = ''
    severity: str | None = None
    state: str | None = None
    category: str | None = None
    task_id: int | None = None
    exposure_id: int | None = None
    unlinked: bool = False  # findings not linked to any attack-surface exposure


def _matching(filters: FindingFilters, params: _Params):
    clauses = []
    if filters.task_id is not None:
        clauses.append(f"task_id={params.add(filters.task_id, 'bigint')}")
    if filters.severity:
        clauses.append(f"severity={params.add(filters.severity, 'text')}")
    if filters.state:
        clauses.append(f"state={params.add(filters.state, 'text')}")
    if filters.category is not None:
        clauses.append(f"category={params.add(filters.category, 'text')}")
    if filters.exposure_id is not None:
        clauses.append(f"exposure_id={params.add(filters.exposure_id, 'bigint')}")
    elif filters.unlinked:
        clauses.append('exposure_id IS NULL')
    if filters.q:
        query = params.add(literal_contains(filters.q), 'text')
        clauses.append(f"""(
            f.title ILIKE {query} OR f.summary ILIKE {query} OR f.task_goal ILIKE {query}
            OR f.id::text ILIKE {query} OR f.category ILIKE {query}
            OR EXISTS (SELECT 1 FROM asm_exposures x WHERE x.id=f.exposure_id AND x.identifier ILIKE {query})
        )""")
    conditions = 'WHERE ' + ' AND '.join(clauses) if clauses else ''
    return f"""
        WITH findings AS (
            SELECT n.id, n.exploration_id AS task_id, e.goal AS task_goal, n.state, n.exposure_id,
                left(COALESCE(NULLIF(trim(n.payload->>'title'),''), 'Untitled finding'), 500) AS title,
                COALESCE(NULLIF(n.payload->>'detail',''), n.payload->>'description', '') AS summary,
                CASE WHEN lower(trim(n.payload->>'severity')) IN ('critical','high','medium','low','info')
                    THEN lower(trim(n.payload->>'severity')) ELSE 'unrated' END AS severity,
                left(COALESCE(NULLIF(trim(n.payload->>'vulnclass'),''), NULLIF(trim(n.payload->>'category'),''), ''), 200) AS category,
                n.created_at, n.updated_at
            FROM exploration_nodes n JOIN explorations e ON e.id=n.exploration_id
            WHERE n.kind='finding' AND NOT e.conversation_only
        ),
        matching AS (SELECT f.* FROM findings f {conditions})
    """


def _row(row):
    return {**dict(row), 'id': str(row['id']), 'task_id': str(row['task_id'])}


class FindingsRead(GraphReader):
    async def metadata(self):
        base = _matching(FindingFilters(), _Params())
        async with self._snapshot() as con:
            counts = await con.fetch(base + ' SELECT state,severity,count(*) AS count FROM matching GROUP BY state,severity')
            tasks = await con.fetch(base + """
                SELECT task_id::text AS id, left(task_goal,500) AS goal, count(*) AS count FROM matching
                GROUP BY task_id,task_goal ORDER BY task_id DESC
            """)
            categories = await con.fetch(base + ' SELECT DISTINCT category FROM matching ORDER BY category')
        severity = dict.fromkeys(SEVERITIES, 0)
        state = dict.fromkeys(('confirmed', 'dismissed'), 0)
        for row in counts:
            severity[row['severity']] += row['count']
            state[row['state']] += row['count']
        return {'total': sum(state.values()), 'severity': severity, 'state': state,
                'tasks': [dict(row) for row in tasks], 'categories': [row['category'] for row in categories]}

    async def rows(self, filters, *, page=1, limit=20, order='severity', export=False):
        params = _Params()
        base = _matching(filters, params)
        order_by = 'created_at DESC,id DESC'
        if order == 'severity':
            order_by = """CASE severity WHEN 'critical' THEN 1 WHEN 'high' THEN 2 WHEN 'medium' THEN 3
                WHEN 'low' THEN 4 WHEN 'info' THEN 5 ELSE 6 END, """ + order_by
        async with self._snapshot() as con:
            total = await con.fetchval(base + ' SELECT count(*) FROM matching', *params.values)
            if export and total > limit:
                return {'total': total, 'items': [], 'page': 1, 'has_more': True}
            page = min(page, max(1, (total + limit - 1) // limit))
            end = params.add(limit, 'int')
            offset = params.add((page - 1) * limit, 'bigint')
            rows = await con.fetch(base + f"""
                SELECT p.id, p.task_id, left(p.task_goal,500) AS task_goal, p.state, p.title,
                    left(p.summary,700) AS summary, p.severity, p.category, p.created_at, p.updated_at,
                    CASE WHEN x.id IS NULL THEN NULL ELSE jsonb_build_object('id', x.id::text, 'identifier', x.identifier, 'method', x.method, 'asset_type', x.asset_type, 'exposure_score', x.exposure_score, 'test_status', x.test_status) END AS exposure
                FROM (
                    SELECT *, row_number() OVER (ORDER BY {order_by}) AS position FROM matching
                    ORDER BY position LIMIT {end} OFFSET {offset}
                ) p
                LEFT JOIN asm_exposures x ON x.id=p.exposure_id
                ORDER BY p.position
            """, *params.values)
        return {'total': total, 'items': [_row(row) for row in rows], 'page': page, 'has_more': page * limit < total}

    async def groups(self, filters, *, page=1, limit=10):
        params = _Params()
        base = _matching(filters, params)
        async with self._snapshot() as con:
            total = await con.fetchval(base + ' SELECT count(DISTINCT task_id) FROM matching', *params.values)
            page = min(page, max(1, (total + limit - 1) // limit))
            end = params.add(limit, 'int')
            offset = params.add((page - 1) * limit, 'bigint')
            rows = await con.fetch(base + f"""
                SELECT task_id::text AS id, left(task_goal,500) AS goal, count(*) AS count,
                    count(*) FILTER (WHERE severity='critical') AS critical,
                    count(*) FILTER (WHERE severity='high') AS high,
                    max(created_at) AS last_finding
                FROM matching GROUP BY task_id,task_goal ORDER BY last_finding DESC,task_id DESC
                LIMIT {end} OFFSET {offset}
            """, *params.values)
        return {'total': total, 'page': page, 'items': [dict(row) for row in rows], 'has_more': page * limit < total}

    async def detail(self, finding_id):
        validate_id(finding_id, 'finding_id')
        async with self._snapshot() as con:
            row = await con.fetchrow("""
                SELECT e.id, e.goal FROM exploration_nodes n JOIN explorations e ON e.id=n.exploration_id
                WHERE n.id=$1 AND n.kind='finding' AND NOT e.conversation_only
            """, finding_id)
            if row is None:
                raise GraphNotFound('finding not found')
            exposure = await con.fetchval(
                "SELECT CASE WHEN x.id IS NULL THEN NULL ELSE jsonb_build_object('id', x.id::text, 'identifier', x.identifier, 'method', x.method, 'asset_type', x.asset_type, 'exposure_score', x.exposure_score, 'test_status', x.test_status) END FROM exploration_nodes n LEFT JOIN asm_exposures x ON x.id=n.exposure_id "
                "WHERE n.id=$1", finding_id)
        detail = await self.node_detail(row['id'], finding_id)
        recorded = detail.get('payload')
        fields = ('title', 'detail', 'description', 'severity', 'report', 'category', 'vulnclass', 'remediation', 'poc')
        payload = {key: recorded[key] for key in fields if isinstance(recorded.get(key), str)} if isinstance(recorded, dict) else {}
        return {**detail, 'payload': payload, 'task_goal': row['goal'], 'exposure': exposure}
