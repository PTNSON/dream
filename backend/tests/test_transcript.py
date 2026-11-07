"""Portable history exports: real PG snapshots, CLI and authenticated downloads."""
import asyncio
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
import uuid
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from unittest.mock import AsyncMock, patch

import asyncpg
import httpx
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import StructuredTool
from langgraph.prebuilt import create_react_agent

from dream import main as cli
from dream.agent_logging import invoke_agent
from dream.storage import Store
from dream.storage.db import _SCHEMA, _init_connection
from dream.transcript import json_line, transcript_lines, write_transcript
from test_agent_context import ContextChatModel


class TranscriptTests(unittest.IsolatedAsyncioTestCase):
    def test_embedded_line_breaks_unicode_and_invalid_types(self):
        value = {'message':'Tiếng Việt\nnext\r\n\u2028\u2029\x1b[31m', 'id':uuid.uuid4()}
        text = json_line(value)
        self.assertEqual(len(text.splitlines()),1)
        self.assertEqual(json.loads(text)['message'],value['message'])
        with self.assertRaises(TypeError): json_line({'bad':object()})

    async def test_atomic_file_preserves_previous_export_on_error_and_cancellation(self):
        from dream import transcript
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'history.jsonl'
            path.write_text('previous export',encoding='utf8')
            started = asyncio.Event()
            async def fail(*args,**kwargs):
                yield '{"partial":true}\n'
                raise RuntimeError('query interrupted')
            async def hang(*args,**kwargs):
                yield '{"partial":true}\n'
                started.set()
                await asyncio.Event().wait()
            with patch.object(transcript,'transcript_lines',fail):
                with self.assertRaises(RuntimeError): await write_transcript(None,1,path)
            self.assertEqual(path.read_text(),'previous export')
            with patch.object(transcript,'transcript_lines',hang):
                task = asyncio.create_task(write_transcript(None,1,path))
                await started.wait()
                task.cancel()
                with self.assertRaises(asyncio.CancelledError): await task
            self.assertEqual(path.read_text(),'previous export')
            self.assertEqual(list(Path(temp).iterdir()),[path])

    async def test_download_temp_file_removed_when_client_send_is_cancelled(self):
        from api.registry import _TranscriptFile
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'download.jsonl'
            path.write_text('{}\n')
            response = _TranscriptFile(path)
            async def send(_): raise asyncio.CancelledError()
            with self.assertRaises(asyncio.CancelledError):
                await asyncio.wait_for(response({'type':'http','method':'GET','headers':[],
                    'asgi':{'spec_version':'2.4'}},AsyncMock(),send),3)
            self.assertFalse(path.exists())

    async def test_invalid_cli_combinations_never_open_database(self):
        cases = [['--format','jsonl','--goal','x'],['--logs','1','--session','2'],
                 ['--logs','1','--format','jsonl','--session','0']]
        for args in cases:
            with patch('sys.argv',['dream',*args]),patch.object(cli,'create_pool',new=AsyncMock()) as pool,contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit): await cli.amain()
                pool.assert_not_awaited()


@unittest.skipUnless(os.environ.get('DREAM_TEST_PG_DSN'),'set a dedicated DREAM_TEST_PG_DSN')
class TranscriptPostgresTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.schema = 'dream_transcript_test_'+uuid.uuid4().hex
        self.admin = await asyncpg.connect(os.environ['DREAM_TEST_PG_DSN'])
        self.addAsyncCleanup(self.admin.close)
        await self.admin.execute(f'CREATE SCHEMA "{self.schema}"')
        self.addAsyncCleanup(self.admin.execute,f'DROP SCHEMA "{self.schema}" CASCADE')
        self.pool = await asyncpg.create_pool(os.environ['DREAM_TEST_PG_DSN'],init=_init_connection,min_size=2,max_size=4,
            server_settings={'search_path':f'"{self.schema}",pg_catalog'})
        self.addAsyncCleanup(self.pool.close)
        async with self.pool.acquire() as con: await con.execute(_SCHEMA)
        self.store = await Store.create_task(self.pool,'transcript fixture')
        self.iid = await self.store.add_intent('local work')

    async def records(self,**kwargs):
        return [json.loads(line) async for line in transcript_lines(self.pool,self.store.exp_id,**kwargs)]

    async def test_actual_tool_calls_outputs_and_model_ids_are_preserved(self):
        value = 'Dữ liệu\nresponse\u2028'+('x'*120000)
        async def echo(value: str):
            """Return local fixture data."""
            return value
        model = ContextChatModel(responses=[AIMessage(content='',tool_calls=[{'name':'local_echo','args':{'value':value},'id':'model-call-id'}]),AIMessage(content='Visible final response')])
        agent = create_react_agent(model,[StructuredTool.from_function(coroutine=echo,name='local_echo')])
        await invoke_agent(agent,{'messages':[HumanMessage('use fixture')]},store=self.store,role='worker',node_id=self.iid)
        records = await self.records(batch_size=1)
        events = [r for r in records if r['record_type']=='event']
        start = next(r for r in events if r['kind']=='tool_start')
        end = next(r for r in events if r['kind']=='tool_end')
        self.assertEqual(start['tool_name'],'local_echo')
        self.assertEqual(end['tool_name'],'local_echo')
        self.assertEqual(start['run_id'],end['run_id'])
        self.assertEqual(start['data']['input']['value'],value)
        self.assertIn('model-call-id',json.dumps(end['data']))
        self.assertEqual(end['data']['output']['data']['content'],value)
        self.assertTrue(records[-1]['export_complete'])
        self.assertEqual(records[-1]['event_records'],len(events))
        self.assertEqual([r['id'] for r in events],sorted(r['id'] for r in events))

    async def test_snapshot_is_coherent_and_does_not_block_live_writers(self):
        sid = await self.store.start_agent_session('worker',self.iid)
        await self.store.append_agent_event(sid,'tool_start','tool',None,'local_echo',{'input':{'value':1}})
        stream = transcript_lines(self.pool,self.store.exp_id,batch_size=1)
        self.addAsyncCleanup(stream.aclose)
        header = json.loads(await anext(stream))
        async def finish():
            await self.store.append_agent_event(sid,'tool_end','tool',None,None,{'output':'late response'})
            await self.store.finish_agent_session(sid,'completed',True,{})
        await asyncio.wait_for(finish(),3)
        snapshot = [json.loads(line) async for line in stream]
        self.assertEqual(next(r for r in snapshot if r['record_type']=='session')['state'],'running')
        self.assertTrue(all(r['id']<=header['through_event_id'] for r in snapshot if r['record_type']=='event'))
        self.assertFalse(any(r.get('kind')=='tool_end' for r in snapshot))
        self.assertEqual(snapshot[-1]['running_sessions'],1)
        fresh = await self.records()
        self.assertTrue(any(r.get('kind')=='tool_end' for r in fresh))
        self.assertEqual(fresh[-1]['running_sessions'],0)

    async def test_more_than_100_sessions_and_events_are_not_truncated(self):
        async with self.pool.acquire() as con:
            ids = [r['id'] for r in await con.fetch("INSERT INTO agent_sessions(exploration_id,agent,state,ended_at) SELECT $1,'planner','completed',now() FROM generate_series(1,121) RETURNING id",self.store.exp_id)]
            await con.executemany("INSERT INTO agent_events(session_id,kind,run_id,data) VALUES($1,'session_start','session','{}')",[(sid,) for sid in ids])
            await con.executemany("INSERT INTO agent_events(session_id,kind,run_id,data) VALUES($1,'session_end','session','{}')",[(sid,) for sid in ids])
        data = await self.records(batch_size=3)
        self.assertEqual(data[-1]['session_records'],121)
        self.assertEqual(data[-1]['event_records'],242)

    async def test_task_intent_session_and_cursor_filters_do_not_leak_other_tasks(self):
        first = await self.store.start_agent_session('worker',self.iid)
        eid = await self.store.append_agent_event(first,'tool_start','call',None,'known_tool',{'input':{}})
        await self.store.append_agent_event(first,'tool_error','call',None,None,{'type':'ValueError','message':'local failure'})
        await self.store.finish_agent_session(first,'error',False,{})
        second = await self.store.start_agent_session('planner')
        await self.store.append_agent_event(second,'model_request','model',None,None,{'messages':['other session']})
        other = await Store.create_task(self.pool,'foreign task')
        foreign_iid = await other.add_intent('foreign')
        foreign = await other.start_agent_session('worker',foreign_iid)
        await other.append_agent_event(foreign,'tool_start','foreign',None,'foreign_tool',{'input':{}})
        data = await self.records(intent_id=self.iid,session_id=first,after_id=eid)
        events = [r for r in data if r['record_type']=='event']
        self.assertTrue(all(r['session_id']==first and r['id']>eid for r in events))
        self.assertEqual(next(r for r in events if r['kind']=='tool_error')['tool_name'],'known_tool')
        self.assertEqual(data[-1]['incomplete_sessions'],1)
        for options in ({'intent_id':foreign_iid},{'session_id':foreign},{'intent_id':self.iid,'session_id':second}):
            with self.assertRaisesRegex(ValueError,'not found'): await self.records(**options)
        self.assertNotIn('foreign_tool',str(await self.records()))

    async def test_empty_unknown_and_invalid_filters_and_early_close_release_connection(self):
        data = await self.records()
        self.assertEqual([r['record_type'] for r in data],['export','export_end'])
        self.assertEqual(data[-1]['event_records'],0)
        for opts in ({'batch_size':0},{'after_id':-1},{'session_id':True},{'conversation_id':'not-a-uuid'}):
            with self.assertRaises(ValueError): await self.records(**opts)
        with self.assertRaisesRegex(ValueError,'task not found'):
            _ = [line async for line in transcript_lines(self.pool,9223372036854775807)]
        stream = transcript_lines(self.pool,self.store.exp_id)
        await anext(stream)
        await stream.aclose()
        async with self.pool.acquire() as con:
            self.assertFalse(con.is_in_transaction())
            self.assertEqual(await con.fetchval('SELECT 1'),1)

    async def test_cli_subprocess_exports_utf8_complete_file_without_model(self):
        sid = await self.store.start_agent_session('worker',self.iid)
        await self.store.append_agent_event(sid,'tool_start','local',None,'local_tool',{'input':{'text':'Tiếng Việt'}})
        await self.store.finish_agent_session(sid,'completed',True,{})
        parts = urlsplit(os.environ['DREAM_TEST_PG_DSN'])
        query = dict(parse_qsl(parts.query)); query['options']=f'-csearch_path={self.schema},pg_catalog'
        env = dict(os.environ,DREAM_PG_DSN=urlunsplit(parts._replace(query=urlencode(query))),DREAM_MODEL='invalid:must-not-call',
                   DREAM_TRACE='0',PYTHONDONTWRITEBYTECODE='1',PYTHONIOENCODING='utf-8')
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'history with spaces.jsonl'
            proc = await asyncio.create_subprocess_exec(sys.executable,'-B','-m','dream.main','--logs',str(self.store.exp_id),
                '--session',str(sid),'--format','jsonl','--limit','1','--out',str(path),env=env,
                cwd=str(Path(__file__).resolve().parents[1]),stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
            try: out,err = await asyncio.wait_for(proc.communicate(),30)
            finally:
                if proc.returncode is None: proc.kill(); await proc.wait()
            self.assertEqual(proc.returncode,0,err.decode('utf8'))
            self.assertEqual(out,b'')
            records = [json.loads(line) for line in path.read_text(encoding='utf8').splitlines()]
            self.assertTrue(records[-1]['export_complete'])
            self.assertEqual(records[-1]['event_records'],2)
            self.assertIn('Tiếng Việt',path.read_text(encoding='utf8'))

    async def test_api_download_is_authenticated_utf8_scoped_and_cleans_temp_files(self):
        from api.main import app
        from dream.registry import Registry, AgentInput
        from dream.conversations import create_conversation
        registry = Registry(self.pool)
        await registry.seed()
        await registry.create(AgentInput(key='history-agent',name='History agent'))
        c = await create_conversation(self.pool,'history-agent','History',self.store.exp_id)
        sid = await self.store.start_agent_session('custom',phase=f"conversation:{c['id']}")
        await self.store.append_agent_event(sid,'model_response','model',None,None,{'text':'Hội thoại'})
        await self.store.finish_agent_session(sid,'completed',True,{})
        extra = await self.store.start_agent_session('planner')
        await self.store.append_agent_event(extra,'model_response','extra',None,None,{'text':'not this conversation'})
        app.state.pool = self.pool
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://fixture') as client:
            with patch.dict(os.environ,{'DREAM_API_TOKEN':'fixture-token'}),tempfile.TemporaryDirectory() as temp,patch('tempfile.tempdir',temp):
                url = f"/api/conversations/{c['id']}/agent-history.jsonl"
                self.assertEqual((await client.get(url)).status_code,401)
                client.headers['Authorization']='Bearer fixture-token'
                response = await client.get(url)
                self.assertEqual(response.status_code,200,response.text)
                records = [json.loads(line) for line in response.text.splitlines()]
                self.assertTrue(records[-1]['export_complete'])
                self.assertEqual(next(r for r in records if r['record_type']=='session')['agent_key'],'history-agent')
                self.assertNotIn('not this conversation',response.text)
                self.assertEqual(response.headers['cache-control'],'no-store')
                self.assertIn('attachment',response.headers['content-disposition'])
                self.assertFalse(list(Path(temp).iterdir()))
                response = await client.get(f'/api/tasks/{self.store.exp_id}/agent-history.jsonl',params={'session_id':sid})
                self.assertEqual(response.status_code,200,response.text)
                self.assertEqual((await client.get('/api/tasks/9223372036854775807/agent-history.jsonl')).status_code,404)
                self.assertFalse(list(Path(temp).iterdir()))
