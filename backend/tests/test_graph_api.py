"""Read-only graph contracts using isolated PostgreSQL; no models or target traffic."""
import asyncio
from contextlib import asynccontextmanager
import os
import unittest
from unittest.mock import patch

import asyncpg
from fastapi import FastAPI
import httpx

import test_task_manager as fixtures
from dream.graph_reader import GraphReader, GraphNotFound, _cursor, _parse_cursor
from dream.storage import Store


class GraphCursorTests(unittest.TestCase):
    def test_edge_cursor_validates_context_types_and_encoding(self):
        context={'view':'exploration','task_id':12}
        row={'src':9007199254740993,'dst':9007199254740994,'rel':'derived_from'}
        cursor=_cursor(context,row)
        self.assertEqual(_parse_cursor(cursor,context),(row['src'],row['dst'],row['rel']))
        for bad in ('!', 'x'*1001, 'e30', False):
            with self.assertRaises(ValueError): _parse_cursor(bad,context)
        with self.assertRaises(ValueError): _parse_cursor(cursor,dict(context,task_id=13))


@unittest.skipUnless(os.environ.get('DREAM_TEST_PG_DSN'),'set a dedicated DREAM_TEST_PG_DSN')
class GraphApiTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUpBase=fixtures.TaskManagerTests.asyncSetUp
    task=fixtures.TaskManagerTests.task
    sql=fixtures.TaskManagerTests.sql

    async def asyncSetUp(self):
        await self.asyncSetUpBase()
        self.a,self.b=await self.task(),await self.task()
        self.store=Store(self.pool,self.a); self.other=Store(self.pool,self.b)
        self.goal=await self.store.add_goal('inspect login')
        self.iid=await self.store.add_intent('login work',parent_ids=[self.goal])
        self.oiid=await self.other.add_intent('foreign work')
        await self.store.add_task_scope('url','https://api.example.test')
        await self.other.add_task_scope('url','https://api.example.test')
        self.fact=await self.store.record_fact(self.iid,'login response observed')
        self.reader=GraphReader(self.pool)

    async def exec(self,query,*args):
        async with self.pool.acquire() as con: return await con.execute(query,*args)

    async def all_graph(self,kind='exploration',task=None,**kwargs):
        read=lambda **page:self.reader.exploration(self.a if task is None else task,**page)
        nodes,edges={},{}
        after,cursor=0,None
        for _ in range(300):
            page=await read(after_id=after,node_limit=2,edge_cursor=cursor,edge_limit=1,**kwargs)
            for node in page['nodes']+page['edge_nodes']:nodes[node['id']]=node
            for edge in page['edges']:edges[(edge['src'],edge['dst'],edge['rel'])]=edge
            present={n['id'] for n in page['nodes']+page['edge_nodes']}
            self.assertTrue(all(e['src'] in present and e['dst'] in present for e in page['edges']))
            after=int(page['page']['nodes']['next_after_id']);cursor=page['page']['edges']['next_cursor']
            if not(page['page']['nodes']['has_more'] or page['page']['edges']['has_more']):
                self.assertEqual(len(nodes),page['total_nodes']);self.assertEqual(len(edges),page['total_edges'])
                return nodes,edges,page
        self.fail('pagination did not terminate')

    async def test_exploration_returns_all_pages_and_real_relations_without_payload_bloat(self):
        follow=await self.store.add_intent('follow-up',parent_ids=[self.fact])
        await self.store.prove_goal(self.goal,self.fact,'local test proof')
        nodes,edges,_=await self.all_graph()
        self.assertIn((str(self.goal),str(self.iid),'spawns'),edges)
        self.assertIn((str(self.iid),str(self.fact),'yields'),edges)
        self.assertIn((str(self.fact),str(follow),'derived_from'),edges)
        self.assertIn((str(self.fact),str(self.goal),'proves'),edges)
        self.assertNotIn(str(self.oiid),nodes)
        for node in nodes.values(): self.assertNotIn('payload',node)

    async def test_report_summary_shows_full_detail_and_only_lists_confirmed_findings_by_severity(self):
        from dream.application_reads import ApplicationReads

        await self.store.report_finding(self.iid, 'Low priority item', 'Short overview\n\nSecond paragraph', 'low', poc='fixture payload')
        await self.store.report_finding(self.iid, 'High priority item', 'Important observation. ' * 100, 'high')
        dismissed = await self.store.report_finding(self.iid, 'Dismissed item', 'Old observation', 'critical')
        await self.exec("UPDATE exploration_nodes SET state='dismissed' WHERE id=$1", dismissed)
        reads = ApplicationReads(self.pool)

        summary = await reads.report(self.a, 'summary')
        self.assertIn('**Confirmed findings:** 2', summary)
        self.assertLess(summary.index('High priority item'), summary.index('Low priority item'))
        self.assertNotIn('Dismissed item', summary)
        self.assertIn('**PoC:**\n\n```\nfixture payload\n```', summary)
        self.assertNotIn('## Facts', summary)
        self.assertIn(('Important observation. ' * 100).strip(), summary)   # detail is not truncated
        self.assertNotIn('…', summary)
        self.assertIn('Short overview', summary)
        self.assertNotIn('Second paragraph', summary)   # stops at the first line break
        from dream import report
        lead = report.render_summary({'id': 1, 'goal': ''}, {'tested': 0, 'in_scope': 0, 'pct': 0}, [
            {'id': 9, 'state': 'confirmed', 'severity': 'high', 'title': 'Metrics exposed',
             'detail': 'The endpoint is public. Anyone can harvest:\n- memory\n- routes'}])
        self.assertIn('Anyone can harvest... (see the finding for full details)', lead)
        self.assertNotIn('- memory', lead)
        self.assertIn('fixture payload', await reads.report(self.a, 'md'))

    async def test_node_focus_and_filters_are_task_local_and_cursors_reject_context_switch(self):
        page=await self.reader.exploration(self.a,node_id=self.iid,edge_limit=1)
        ids={n['id'] for n in page['nodes']}
        self.assertIn(str(self.goal),ids);self.assertIn(str(self.fact),ids)
        cursor=page['page']['edges']['next_cursor']
        for opts in ({'kind':'fact'},{'node_id':self.fact}):
            with self.assertRaises(ValueError):await self.reader.exploration(self.a,edge_cursor=cursor,**opts)
        with self.assertRaises(ValueError):await self.reader.exploration(self.b,edge_cursor=cursor)
        filtered=await self.reader.exploration(self.a,kind='fact')
        self.assertEqual({n['kind'] for n in filtered['nodes']},{'fact'})

    async def test_legacy_cross_task_edges_never_escape_task_graph_or_detail(self):
        await self.exec("INSERT INTO exploration_edges(exploration_id,src_id,dst_id,rel) VALUES($1,$2,$3,'spawns')",self.a,self.iid,self.oiid)
        page=await self.reader.exploration(self.a,node_id=self.iid)
        self.assertNotIn(str(self.oiid),{n['id'] for n in page['nodes']+page['edge_nodes']})
        with self.assertRaises(GraphNotFound):await self.reader.node_detail(self.a,self.oiid)
        with self.assertRaises(GraphNotFound):await self.reader.exploration(self.a,node_id=self.oiid)
        detail=await self.reader.node_detail(self.a,self.iid)
        self.assertEqual(detail['edge_count'],2)

    async def test_finding_detail_preserves_full_report_and_freshness(self):
        async with self.pool.acquire() as con:
            fid=await con.fetchval("INSERT INTO exploration_nodes(exploration_id,kind,state,payload,evidence_version,report_evidence_version) "
                                  "VALUES($1,'finding','confirmed',$2,2,1) RETURNING id",self.a,{'title':'local finding','report':'remediation '*20000})
        summary=await self.reader.exploration(self.a,kind='finding')
        self.assertEqual(summary['nodes'][0]['label'],'local finding')
        self.assertNotIn('payload',summary['nodes'][0])
        detail=await self.reader.node_detail(self.a,fid)
        self.assertEqual(detail['report_status'],'stale')
        self.assertEqual(len(detail['payload']['report']),len('remediation '*20000))

    async def test_history_is_paged_task_local_and_pairs_tool_names(self):
        async with self.pool.acquire() as con:
            sid=await con.fetchval("INSERT INTO agent_sessions(exploration_id,agent,node_id) VALUES($1,'worker',$2) RETURNING id",self.a,self.iid)
            await con.execute("INSERT INTO agent_events(session_id,kind,run_id,name,data) VALUES($1,'tool_start','same','local_echo',$2)",sid,{'input':{'value':'x'}})
            await con.execute("INSERT INTO agent_events(session_id,kind,run_id,data) VALUES($1,'tool_end','same',$2)",sid,{'output':'full\nUnicode \u2028 result'})
        first=await self.reader.history(self.a,self.iid,limit=1)
        self.assertTrue(first['has_more'])
        second=await self.reader.history(self.a,self.iid,after_id=int(first['next_after_id']))
        self.assertEqual(second['events'][0]['tool_name'],'local_echo')
        self.assertEqual(second['events'][0]['run_id'],first['events'][0]['run_id'])
        self.assertEqual(second['events'][0]['data']['output'],'full\nUnicode \u2028 result')
        self.assertEqual(len((await self.reader.history(self.a))['events']),2)
        with self.assertRaises(GraphNotFound):await self.reader.history(self.a,self.oiid)
        with self.assertRaises(GraphNotFound):await self.reader.history(self.a,self.fact)

    async def test_snapshot_remains_coherent_while_writer_commits(self):
        original=self.reader._snapshot;inserted=[]
        class Connection:
            def __init__(inner,con):inner.con=con
            def __getattr__(inner,name):return getattr(inner.con,name)
            async def fetchrow(inner,sql,*args):
                result=await inner.con.fetchrow(sql,*args)
                if 'count(*) FROM visible' in sql and not inserted:
                    inserted.append(await self.store.add_intent('arrived during graph snapshot'))
                return result
        @asynccontextmanager
        async def snapshot(task_id=None):
            async with original(task_id) as con:yield Connection(con)
        with patch.object(self.reader,'_snapshot',snapshot):
            page=await self.reader.exploration(self.a,node_limit=500)
        self.assertEqual(len(page['nodes']),page['total_nodes'])
        self.assertNotIn(str(inserted[0]),{n['id'] for n in page['nodes']})
        self.assertEqual((await self.reader.exploration(self.a))['total_nodes'],page['total_nodes']+1)

    async def test_reader_is_read_only_and_missing_conversation_tasks_are_not_exposed(self):
        async with self.reader._snapshot(self.a) as con:
            with self.assertRaises(asyncpg.ReadOnlySQLTransactionError):await con.execute('DELETE FROM exploration_nodes WHERE false')
        with self.assertRaises(GraphNotFound):await self.reader.exploration(9223372036854775807)
        await self.exec('UPDATE explorations SET conversation_only=true WHERE id=$1',self.b)
        with self.assertRaises(GraphNotFound):await self.reader.exploration(self.b)
        with self.assertRaises(GraphNotFound):await self.reader.history(self.b)

    async def test_more_than_100_nodes_edges_and_bigint_ids_roundtrip_without_loss(self):
        async with self.pool.acquire() as con:
            for i in range(105):
                iid=await con.fetchval("INSERT INTO exploration_nodes(exploration_id,kind,state,payload) VALUES($1,'intent','open',$2) RETURNING id",self.a,{'summary':f'page {i}'})
                await con.execute("INSERT INTO exploration_edges(exploration_id,src_id,dst_id,rel) VALUES($1,$2,$3,'spawns')",self.a,self.goal,iid)
            big=9007199254740993
            await con.execute("INSERT INTO exploration_nodes(id,exploration_id,kind,state,payload) VALUES($1,$2,'fact','confirmed',$3)",big,self.a,{'summary':'large ID'})
        nodes,edges,_=await self.all_graph()
        self.assertIn(str(big),nodes);self.assertGreater(len(edges),100)

    async def test_api_auth_validation_status_and_operator_only_contract(self):
        from api.graphs import router,not_found_handler
        from api.registry import conflict_handler
        app=FastAPI();app.state.pool=self.pool;app.include_router(router)
        app.add_exception_handler(ValueError,conflict_handler);app.add_exception_handler(GraphNotFound,not_found_handler)
        with patch.dict(os.environ,{'DREAM_API_TOKEN':'graph-local-test'}):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
                self.assertEqual((await client.get(f'/api/tasks/{self.a}/graph')).status_code,401)
                client.headers['Authorization']='Bearer graph-local-test'
                result=await client.get(f'/api/tasks/{self.a}/graph')
                self.assertEqual(result.status_code,200)
                self.assertEqual(result.headers['cache-control'],'no-store')
                self.assertEqual(result.json()['view'],'exploration')
                paths=[f'/api/tasks/{self.a}/graph',f'/api/tasks/{self.a}/nodes/{self.iid}',
                       f'/api/tasks/{self.a}/intents/{self.iid}/history',f'/api/tasks/{self.a}/history']
                for path in paths:self.assertEqual((await client.get(path)).status_code,200,path)
                self.assertEqual((await client.get(f'/api/tasks/{self.a}/nodes/{self.oiid}')).status_code,404)
                self.assertEqual((await client.get('/api/tasks/9223372036854775807/graph')).status_code,404)
                for suffix in ('?node_limit=0','?edge_limit=501','?after_id=-1','?node_id=0'):
                    self.assertEqual((await client.get(f'/api/tasks/{self.a}/graph'+suffix)).status_code,422)
                self.assertEqual((await client.get(f'/api/tasks/{self.a}/graph?kind=bad')).status_code,400)
                self.assertEqual((await client.get(f'/api/tasks/{self.a}/graph?edge_cursor=bad')).status_code,400)
                self.assertEqual((await client.post(f'/api/tasks/{self.a}/graph')).status_code,405)
                for gone in ('/api/assets/graph',f'/api/tasks/{self.a}/asset-graph',f'/api/tasks/{self.a}/assets'):
                    self.assertEqual((await client.get(gone)).status_code,404,gone)  # asset graph removed
