"""Complete operator read surfaces, using one consistent snapshot per request."""
from pathlib import Path

from .graph_reader import GraphReader, GraphNotFound, _ConnectionPool, _cursor_id, _limit, _nonnegative, _NODE_FIELDS, _node
from .storage import Store
from .storage.base import validate_id, literal_contains
from . import report


class ApplicationReads(GraphReader):
    async def agent_history(self, task_id, *, agent, node_id=None, after_id=0, before_id=None, latest=False, limit=100):
        """Logical UI transcript, across every physical run of the same agent role."""
        if agent not in ('planner','worker'):raise ValueError('invalid transcript agent')
        if agent=='worker':validate_id(node_id,'node_id')
        elif node_id is not None:raise ValueError('planner transcript does not take node_id')
        after_id=_cursor_id(after_id,'after_id');_limit(limit,'limit',100)
        if before_id is not None:before_id=_cursor_id(before_id,'before_id')
        agents=['goals','planner'] if agent=='planner' else ['worker']
        reverse=latest or before_id is not None
        scope='s.exploration_id=$1 AND s.agent=ANY($2::text[]) AND ($3::bigint IS NULL OR s.node_id=$3)'
        async with self._snapshot(task_id) as con:
            if agent=='worker' and not await con.fetchval("SELECT EXISTS(SELECT 1 FROM exploration_nodes WHERE exploration_id=$1 AND id=$2 AND kind='intent')",task_id,node_id):raise GraphNotFound('intent not found in this task')
            rows=await con.fetch("SELECT e.id,e.session_id,s.agent,s.phase,s.node_id,e.kind,e.run_id,e.parent_run_id,e.name,e.data,e.created_at,CASE WHEN e.kind IN ('tool_start','tool_end','tool_error') THEN COALESCE(e.name,t.name) END AS tool_name FROM agent_events e JOIN agent_sessions s ON s.id=e.session_id LEFT JOIN agent_events t ON t.session_id=e.session_id AND t.run_id=e.run_id AND t.kind='tool_start' WHERE "+scope+" AND e.id>$4 AND ($5::bigint IS NULL OR e.id<$5) ORDER BY e.id "+('DESC' if reverse else 'ASC')+" LIMIT $6",task_id,agents,node_id,after_id,before_id,limit+1)
            result=self._items(rows,limit,'events')
            if reverse:
                result['events'].reverse()
                result['has_older']=len(rows)>limit
                result['next_before_id']=result['events'][0]['id'] if result['events'] else None
                result['has_more']=False
            result['next_after_id']=result['events'][-1]['id'] if result['events'] else str(after_id)
            summary=dict(await con.fetchrow("SELECT count(*) AS runs,min(created_at) AS started_at,CASE WHEN bool_or(ended_at IS NULL AND state='running') THEN NULL ELSE max(ended_at) END AS ended_at,CASE WHEN bool_or(ended_at IS NULL AND state='running') THEN 'running' WHEN count(*)=0 THEN 'idle' ELSE (array_agg(state ORDER BY id DESC))[1] END AS state FROM agent_sessions s WHERE "+scope,task_id,agents,node_id))
            if node_id is not None:summary['state']=await con.fetchval('SELECT state FROM exploration_nodes WHERE exploration_id=$1 AND id=$2',task_id,node_id)
            from .overview_usage import normalize_usage
            totals=dict(input_tokens=0,output_tokens=0,cache_read_tokens=0,measured_calls=0)
            models=set()
            query="""SELECT body->'usage_metadata' AS normalized,body#>'{response_metadata,token_usage}' AS provider,body#>'{response_metadata,usage}' AS raw,
                COALESCE(NULLIF(body#>>'{response_metadata,model_name}',''),NULLIF(body#>>'{response_metadata,model}','')) AS model
                FROM agent_events e JOIN agent_sessions s ON s.id=e.session_id
                CROSS JOIN LATERAL jsonb_array_elements(CASE WHEN jsonb_typeof(e.data->'generations')='array' THEN e.data->'generations' ELSE '[]'::jsonb END) g(value)
                CROSS JOIN LATERAL (SELECT COALESCE(g.value->0->'data',g.value->0) AS body) message WHERE """+scope+" AND e.kind='model_response'"
            async for row in con.cursor(query,task_id,agents,node_id,prefetch=256):
                if row['model']:models.add(row['model'])
                usage=normalize_usage(row['normalized'],row['provider'],row['raw'])
                if usage:
                    totals['measured_calls']+=1
                    for key in ('input_tokens','output_tokens','cache_read_tokens'):totals[key]+=usage[key]
            summary['usage']=totals if totals['measured_calls'] else None
            summary['models']=sorted(models)
            result['summary']=summary
            return result

    async def sessions(self,task_id,*,after_id=0,limit=100,agent=None):
        _nonnegative(after_id,'after_id');_limit(limit,'limit')
        if agent not in (None,'goals','planner','worker','reporter','retester','custom','mainagent'):raise ValueError('invalid agent')
        async with self._snapshot(task_id) as con:
            rows=await con.fetch('SELECT id,agent,node_id,phase,state,log_complete,operation_job_id,created_at,ended_at FROM agent_sessions WHERE exploration_id=$1 AND id>$2 AND ($3::text IS NULL OR agent=$3) ORDER BY id LIMIT $4',task_id,after_id,agent,limit+1)
            return self._items(rows,limit,'sessions')

    async def session_events(self,task_id,session_id,*,after_id=0,limit=100,before_id=None,latest=False):
        validate_id(session_id,'session_id');after_id=_cursor_id(after_id,'after_id');_limit(limit,'limit',100)
        async with self._snapshot(task_id) as con:
            if not await con.fetchval('SELECT EXISTS(SELECT 1 FROM agent_sessions WHERE exploration_id=$1 AND id=$2)',task_id,session_id):raise GraphNotFound('session not found in this task')
            if before_id is not None:before_id=_cursor_id(before_id,'before_id')
            reverse=latest or before_id is not None
            rows=await con.fetch("SELECT e.id,e.session_id,e.kind,e.run_id,e.parent_run_id,e.name,e.data,e.created_at,CASE WHEN e.kind IN ('tool_start','tool_end','tool_error') THEN COALESCE(e.name,s.name) END AS tool_name FROM agent_events e LEFT JOIN agent_events s ON s.session_id=e.session_id AND s.run_id=e.run_id AND s.kind='tool_start' WHERE e.session_id=$1 AND e.id>$2 AND ($4::bigint IS NULL OR e.id<$4) ORDER BY e.id "+('DESC' if reverse else 'ASC')+" LIMIT $3",session_id,after_id,limit+1,before_id)
            result=self._items(rows,limit,'events')
            if reverse:
                result['events'].reverse()
                result['has_older']=len(rows)>limit
                result['next_before_id']=result['events'][0]['id'] if result['events'] else None
                result['next_after_id']=result['events'][-1]['id'] if result['events'] else None
                result['has_more']=False
            return result

    async def task_summary(self, task_id):
        async with self._snapshot(task_id) as con:
            rows=await con.fetch('SELECT e.id,e.updated_at,q.started_at,q.ended_at,q.workers FROM explorations e LEFT JOIN task_executions q ON q.exploration_id=e.id WHERE e.id=$1',task_id)
            return (await self._task_metrics(con,rows))[0]

    async def _task_metrics(self, con, rows):
        """Batch page metrics without loading transcripts or changing engine state."""
        items=[dict(row) for row in rows]
        ids=[row['id'] for row in items]
        if not ids:return items
        metrics=await con.fetch("""SELECT exploration_id,
            count(*) FILTER(WHERE kind='goal') AS goals_total,
            count(*) FILTER(WHERE kind='goal' AND state='met') AS goals_met,
            count(*) FILTER(WHERE kind='intent' AND state='running') AS in_flight,
            count(*) FILTER(WHERE kind='finding' AND state='confirmed') AS findings,
            count(*) FILTER(WHERE kind='finding' AND state='confirmed' AND lower(payload->>'severity')='critical') AS critical,
            count(*) FILTER(WHERE kind='finding' AND state='confirmed' AND lower(payload->>'severity')='high') AS high,
            count(*) FILTER(WHERE kind='finding' AND state='confirmed' AND lower(payload->>'severity')='medium') AS medium,
            count(*) FILTER(WHERE kind='finding' AND state='confirmed' AND lower(payload->>'severity')='low') AS low
            FROM exploration_nodes WHERE exploration_id=ANY($1::bigint[]) GROUP BY exploration_id""",ids)
        by_id={row['exploration_id']:dict(row) for row in metrics}
        sessions=await con.fetch("""SELECT s.exploration_id,
            max(v.created_at) AS recent_activity,count(*) FILTER(WHERE v.kind='tool_start') AS tool_calls
            FROM agent_sessions s LEFT JOIN agent_events v ON v.session_id=s.id
            WHERE s.exploration_id=ANY($1::bigint[]) GROUP BY s.exploration_id""",ids)
        # A worker has many events. Count live sessions independently of that join.
        live=await con.fetch("SELECT exploration_id,count(*) AS n FROM agent_sessions WHERE exploration_id=ANY($1::bigint[]) AND agent='worker' AND ended_at IS NULL AND state='running' GROUP BY exploration_id",ids)
        live_by_id={r['exploration_id']:r['n'] for r in live}
        for row in sessions:by_id.setdefault(row['exploration_id'],{}).update(dict(row))
        from .overview_usage import normalize_usage
        usage={}
        query="""SELECT s.exploration_id,v.id,
            body->'usage_metadata' AS normalized,body#>'{response_metadata,token_usage}' AS provider,
            body#>'{response_metadata,usage}' AS raw
            FROM agent_events v JOIN agent_sessions s ON s.id=v.session_id
            CROSS JOIN LATERAL jsonb_array_elements(CASE WHEN jsonb_typeof(v.data->'generations')='array' THEN v.data->'generations' ELSE '[]'::jsonb END) g(value)
            CROSS JOIN LATERAL (SELECT COALESCE(g.value->0->'data',g.value->0) AS body) message
            WHERE s.exploration_id=ANY($1::bigint[]) AND v.kind='model_response' ORDER BY v.id"""
        async for row in con.cursor(query,ids,prefetch=256):
            value=normalize_usage(row['normalized'],row['provider'],row['raw'])
            if value:
                totals=usage.setdefault(row['exploration_id'],dict(input_tokens=0,output_tokens=0,cache_read_tokens=0,measured_calls=0))
                for key in ('input_tokens','output_tokens','cache_read_tokens'):totals[key]+=value[key]
                totals['measured_calls']+=1
        for item in items:
            metric=by_id.get(item['id'],{})
            for key in ('goals_total','goals_met','in_flight','findings','critical','high','medium','low','tool_calls'):item[key]=metric.get(key,0)
            item['running_workers']=live_by_id.get(item['id'],0)
            item['recent_activity']=metric.get('recent_activity') or item.get('updated_at')
            item['usage']=usage.get(item['id'])
            item['id']=str(item['id'])
        return items

    async def tasks(self, *, after_id=0, limit=100, status=None, q='', state=None):
        _nonnegative(after_id,'after_id');_limit(limit,'limit')
        if len(q)>200:raise ValueError('q is too long')
        if state not in (None,'draft','ready','queued','running','pausing','paused','stopping','achieved','completed','stopped','cancelled','interrupted','failed','timeout','stalled'):raise ValueError('invalid task state')
        state_sql="CASE WHEN e.status<>'open' THEN e.status WHEN q.state='running' AND q.control_action='pause' THEN 'pausing' WHEN q.state='running' AND q.control_action='stop' THEN 'stopping' ELSE COALESCE(q.state,'ready') END"
        async with self._snapshot() as con:
            total=await con.fetchval("SELECT count(*) FROM explorations e LEFT JOIN task_executions q ON q.exploration_id=e.id WHERE NOT e.conversation_only AND ($1::text IS NULL OR e.status=$1) AND (e.goal ILIKE $2 OR e.description ILIKE $2) AND ($3::text IS NULL OR "+state_sql+"=$3)",status,literal_contains(q),state)
            rows=await con.fetch("SELECT e.id,e.goal,e.description,e.status,e.round_no,e.created_at,e.updated_at,q.started_at,q.ended_at,q.workers,q.state AS admission_state,"
                "CASE WHEN q.state='running' AND q.control_action='pause' THEN 'pausing' WHEN q.state='running' AND q.control_action='stop' THEN 'stopping' ELSE q.state END AS execution_state "
                "FROM explorations e LEFT JOIN task_executions q ON q.exploration_id=e.id WHERE NOT e.conversation_only AND ($1::bigint IS NULL OR e.id<$1) "
                "AND ($2::text IS NULL OR e.status=$2) AND (e.goal ILIKE $3 OR e.description ILIKE $3) AND ($5::text IS NULL OR "+state_sql+"=$5) ORDER BY e.id DESC LIMIT $4",
                after_id or None,status,literal_contains(q),limit+1,state)
            result=self._items(rows,limit,'tasks')
            result['tasks']=await self._task_metrics(con,rows[:limit])
            result['total']=total
            return result

    def _items(self, rows, limit, key='items'):
        items=[]
        for row in rows[:limit]:
            item=dict(row)
            for name in ('id','node_id','session_id','finding_id','source_id','operation_job_id'):
                if name in item and item[name] is not None:item[name]=str(item[name])
            items.append(item)
        return {key:items,'has_more':len(rows)>limit,'next_after_id':items[-1]['id'] if len(rows)>limit else None}

    async def nodes(self, task_id, *, kind=None, state=None, severity=None, q='', after_id=0, limit=100, before_id=None, latest=False):
        from .graph_reader import NODE_KINDS,_filters
        _filters(kind,NODE_KINDS,state,q);after_id=_cursor_id(after_id,'after_id');_limit(limit,'limit')
        if severity not in (None,'critical','high','medium','low','info'):raise ValueError('invalid severity')
        if before_id is not None:before_id=_cursor_id(before_id,'before_id')
        reverse=latest or before_id is not None
        async with self._snapshot(task_id) as con:
            rows=await con.fetch('SELECT '+_NODE_FIELDS+",n.payload->>'severity' AS severity FROM exploration_nodes n WHERE n.exploration_id=$1 AND n.id>$2 "
                "AND ($3::text IS NULL OR n.kind=$3) AND ($4::text IS NULL OR n.state=$4) AND ($5::text IS NULL OR n.payload->>'severity'=$5) "
                "AND (n.payload::text ILIKE $6 OR n.id::text ILIKE $6 OR COALESCE(n.owner,'') ILIKE $6) AND ($8::bigint IS NULL OR n.id<$8) ORDER BY n.id "+('DESC' if reverse else 'ASC')+" LIMIT $7",task_id,after_id,kind,state,severity,literal_contains(q),limit+1,before_id)
            return {'task_id':str(task_id),'nodes':[_node(r) for r in rows[:limit]],'has_more':len(rows)>limit,
                    'next_after_id':str(rows[limit-1]['id']) if len(rows)>limit and not reverse else None,
                    'next_before_id':str(rows[limit-1]['id']) if len(rows)>limit and reverse else None}

    async def traffic(self,task_id=None,*,after_id=0,limit=100,q='',node_id=None,method=None,status=None,**filters):
        _nonnegative(after_id,'after_id');_limit(limit,'limit')
        if len(q)>200:raise ValueError('q is too long')
        if node_id is not None:validate_id(node_id,'node_id')
        async with self._snapshot(task_id) as con:
            if node_id is not None and not await con.fetchval('SELECT EXISTS(SELECT 1 FROM exploration_nodes WHERE exploration_id=$1 AND id=$2)',task_id,node_id):raise GraphNotFound('node not found')
            return await Store(_ConnectionPool(con),task_id).traffic_page(after_id=after_id,limit=limit,q=q,
                node_id=node_id,method=method,status=status,**filters)

    async def traffic_detail(self,task_id,evidence_id):
        validate_id(evidence_id,'evidence_id')
        async with self._snapshot(task_id) as con:
            row=await con.fetchrow('SELECT id,node_id,method,url,status,request,response,created_at FROM evidence WHERE exploration_id=$1 AND id=$2',task_id,evidence_id)
            if not row:raise GraphNotFound('traffic not found in this task')
            return self._items([row],1)['items'][0]

    async def finding_evidence(self,task_id,finding_id,binding_id=None,*,after_position=-1,limit=50):
        validate_id(finding_id,'finding_id')
        async with self._snapshot(task_id) as con:
            if not await con.fetchval("SELECT EXISTS(SELECT 1 FROM exploration_nodes WHERE exploration_id=$1 AND id=$2 AND kind='finding')",task_id,finding_id):raise GraphNotFound('finding not found')
            # Core reader takes FOR SHARE; use a short read-committed transaction
            # on its own connection instead of nesting row locks in a read-only tx.
        try:
            result=await Store(self.pool,task_id).get_finding_evidence(finding_id,binding_id,after_position=after_position,limit=limit)
            result['finding_id']=str(result['finding_id'])
            for item in result['bindings']:
                item['id'],item['source_id']=str(item['id']),str(item['source_id'])
            return result
        except ValueError as error:
            if 'not found' in str(error):raise GraphNotFound(str(error)) from None
            raise

    async def retests(self,task_id,finding_id,*,after_id=0,limit=100):
        validate_id(finding_id,'finding_id');_nonnegative(after_id,'after_id');_limit(limit,'limit')
        async with self._snapshot(task_id) as con:
            if not await con.fetchval("SELECT EXISTS(SELECT 1 FROM exploration_nodes WHERE exploration_id=$1 AND id=$2 AND kind='finding')",task_id,finding_id):raise GraphNotFound('finding not found')
            rows=await con.fetch('SELECT * FROM finding_retests WHERE finding_id=$1 AND id>$2 ORDER BY id LIMIT $3',finding_id,after_id,limit+1)
            return self._items(rows,limit,'retests')

    async def report(self,task_id,format='json'):
        validate_id(task_id,'task_id')
        if format not in ('json','md','summary','reports'):raise ValueError('format must be json, md, summary, or reports')
        if format == 'summary':
            async with self._snapshot(task_id) as con:
                task = await con.fetchrow('SELECT id,goal FROM explorations WHERE id=$1', task_id)
                findings = await con.fetch(
                    "SELECT id,state,payload->>'severity' AS severity,payload->>'title' AS title,"
                    "payload->>'summary' AS summary,payload->>'detail' AS detail,"
                    "payload->>'poc' AS poc FROM exploration_nodes "
                    "WHERE exploration_id=$1 AND kind='finding' AND state='confirmed' ORDER BY id DESC", task_id)
                coverage = await Store(_ConnectionPool(con), task_id)._coverage(con)
            return report.render_summary(dict(task), coverage, [dict(finding) for finding in findings])
        # Report assembly intentionally reads full saved evidence snapshots and
        # therefore uses SHARE locks. One RR transaction gives a coherent export.
        async with self.pool.acquire() as con,con.transaction(isolation='repeatable_read'):
            if not await con.fetchval('SELECT EXISTS(SELECT 1 FROM explorations WHERE id=$1 AND NOT conversation_only)',task_id):raise GraphNotFound('task not found')
            data=await Store(_ConnectionPool(con),task_id).report_data()
        return data if format=='json' else report.render(data,format)

    async def artifact(self,task_id,path):
        from .config import CONFIG
        async with self._snapshot(task_id):pass
        base=Path(CONFIG.command_workdir).resolve()
        root=(base/f'exp{task_id}').resolve()
        if not root.is_relative_to(base):raise GraphNotFound('artifact directory is outside the workdir')
        candidate=(root/path).resolve()
        if not candidate.is_relative_to(root) or not candidate.is_file():raise GraphNotFound('artifact not found in this task')
        return candidate

    async def artifacts(self,task_id,*,limit=500):
        """Flat workspace listing for the operator file browser; the workdir may not exist yet."""
        validate_id(task_id,'task_id')
        async with self._snapshot(task_id):pass
        from datetime import datetime, timezone
        from .config import CONFIG
        base=Path(CONFIG.command_workdir).resolve()
        root=(base/f'exp{task_id}').resolve()
        items=[];truncated=False
        if root.is_dir() and root.is_relative_to(base):
            for entry in sorted(root.rglob('*')):
                if len(items)>=limit:truncated=True;break
                relative=entry.relative_to(root).as_posix()
                if not relative:continue
                info=entry.stat()
                items.append({'path':relative,'is_dir':entry.is_dir(),
                              'size':None if entry.is_dir() else info.st_size,
                              'modified_at':datetime.fromtimestamp(info.st_mtime,timezone.utc).isoformat()})
        return {'task_id':str(task_id),'root':root.name,'items':items,'truncated':truncated}
