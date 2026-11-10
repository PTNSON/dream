"""Complete API reads, durable events/jobs, and an actual HTTP lifecycle/restart run."""
import asyncio
from contextlib import asynccontextmanager
from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from urllib.parse import parse_qsl,urlsplit,urlunsplit,urlencode
from unittest.mock import patch,AsyncMock

import asyncpg
import httpx
from fastapi import FastAPI
import test_task_manager as fixtures
from dream.storage import Store
from dream.storage.db import _SCHEMA,_init_connection
from dream.application_reads import ApplicationReads
from dream.events import EventReader
from dream.operation_jobs import OperationJobs
from dream.registry import Registry
from dream.recovery import TaskOwner,TaskBusy
from dream.task_manager import direct_admission


@unittest.skipUnless(os.environ.get('DREAM_TEST_PG_DSN'),'set dedicated DREAM_TEST_PG_DSN')
class ApplicationTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=fixtures.TaskManagerTests.asyncSetUp
    task=fixtures.TaskManagerTests.task
    sql=fixtures.TaskManagerTests.sql

    async def fixture_finding(self):
        tid=await self.task();store=Store(self.pool,tid)
        iid=await store.add_intent('test')
        eid=await store.record_evidence('GET','http://local.test/one',200,{'body':'request'},{'body':'response'},node_id=iid)
        fid=await store.report_finding(iid,'fixture finding',severity='low',traffic_refs=[{'traffic_id':eid,'role':'proof'}])
        return tid,store,iid,eid,fid

    async def test_full_read_routes_and_task_isolation(self):
        tid,store,iid,eid,fid=await self.fixture_finding();foreign=await self.task()
        reads=ApplicationReads(self.pool)
        page=await reads.traffic(tid,limit=1,q='one')
        self.assertEqual(page['traffic'][0]['id'],str(eid))
        self.assertEqual((await reads.traffic_detail(tid,eid))['response']['body'],'response')
        with self.assertRaises(ValueError):await reads.traffic_detail(foreign,eid)
        bindings=await reads.finding_evidence(tid,fid)
        detail=await reads.finding_evidence(tid,fid,int(bindings['bindings'][0]['id']))
        self.assertEqual(detail['bindings'][0]['content']['response']['body'],'response')
        self.assertEqual(len((await reads.nodes(tid,kind='finding',severity='low'))['nodes']),1)
        self.assertGreaterEqual(len((await reads.tasks())['tasks']),2)
        await store.update_finding_report(fid,'## Remediation\nFix fixture.',evidence_version=1)
        self.assertIn('Remediation',(await reads.report(tid,'md')))
        self.assertEqual((await reads.report(tid))['findings'][0]['report_status'],'current')

    async def test_report_export_does_not_drop_findings_after_1000(self):
        tid=await self.task()
        async with self.pool.acquire() as con:
            await con.executemany("INSERT INTO exploration_nodes(exploration_id,kind,state,payload) VALUES($1,'finding','confirmed',$2)",[(tid,{'title':f'finding {i}'}) for i in range(1003)])
        result=await ApplicationReads(self.pool).report(tid)
        self.assertEqual(len(result['findings']),1003)

    async def test_artifact_download_is_confined_to_task_directory(self):
        tid=await self.task()
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);directory=root/f'exp{tid}';directory.mkdir();(directory/'poc.txt').write_text('local PoC')
            (root/'outside.txt').write_text('outside')
            from dream import config
            with patch.object(config,'CONFIG',replace(config.CONFIG,command_workdir=temp)):
                self.assertEqual((await ApplicationReads(self.pool).artifact(tid,'poc.txt')).read_text(),'local PoC')
                with self.assertRaises(ValueError):await ApplicationReads(self.pool).artifact(tid,'../outside.txt')

    async def test_event_cursor_does_not_skip_a_late_committing_lower_id(self):
        tid=await self.task();reader=EventReader(self.pool);before=int((await reader.cursor(tid))['cursor'])
        async with self.pool.acquire() as slow:
            tx=slow.transaction();await tx.start()
            try:
                await slow.execute("INSERT INTO exploration_nodes(exploration_id,kind,state,payload) VALUES($1,'fact','confirmed',$2)",tid,{'summary':'slow commit'})
                await Store(self.pool,tid).record_fact(0,'fast commit')
                while_open=await reader.page(tid,after_id=before)
                self.assertEqual(while_open['events'],[])
                await tx.commit()
            except BaseException:
                await tx.rollback();raise
        after=await reader.page(tid,after_id=before)
        self.assertEqual(len(after['events']),2)
        self.assertEqual([e['data']['label'] for e in after['events']],['slow commit','fast commit'])
        self.assertEqual((await reader.page(tid,after_id=int(after['next_after_id'])))['events'],[])

    async def test_event_rollback_reconnect_scope_and_heartbeat_release_connections(self):
        tid=await self.task();other=await self.task();reader=EventReader(self.pool)
        cursor=int((await reader.cursor(tid))['cursor'])
        async with self.pool.acquire() as con:
            transaction=con.transaction();await transaction.start()
            await con.execute("INSERT INTO exploration_nodes(exploration_id,kind,state,payload) VALUES($1,'fact','confirmed',$2)",tid,{'summary':'rolled back'})
            await transaction.rollback()
        await Store(self.pool,other).record_fact(0,'foreign')
        self.assertEqual((await reader.page(tid,after_id=cursor))['events'],[])
        request=type('Request',(),{'is_disconnected':AsyncMock(return_value=False)})()
        stream=reader.stream(request,tid,after_id=cursor,poll_seconds=0.001,heartbeat_seconds=0.001)
        self.assertIn('connected',await anext(stream))
        self.assertIn('heartbeat',await asyncio.wait_for(anext(stream),2))
        await stream.aclose()
        await Store(self.pool,tid).record_fact(0,'reconnected')
        resumed=reader.stream(request,tid,after_id=cursor,poll_seconds=0.001)
        await anext(resumed);event=await asyncio.wait_for(anext(resumed),2)
        self.assertIn('reconnected',event)
        await resumed.aclose()

    async def test_operation_job_idempotency_success_failure_and_cancel(self):
        tid,store,iid,eid,fid=await self.fixture_finding();await Registry(self.pool).seed()
        jobs=OperationJobs(self.pool)
        one=await jobs.enqueue(tid,'report',fid,request_key='click-1')
        two=await jobs.enqueue(tid,'report',fid,request_key='click-1')
        self.assertEqual(one['id'],two['id']);self.assertFalse(two['created'])
        async def success(store,row):return {'ok':True}
        with patch.object(jobs,'execute',success):await jobs.run(int(one['id']))
        self.assertEqual((await jobs.detail(tid,int(one['id'])))['state'],'completed')
        fail=await jobs.enqueue(tid,'retest',fid)
        with patch.object(jobs,'execute',new=AsyncMock(side_effect=RuntimeError('scripted failure'))),self.assertLogs('dream.operation_jobs',level='ERROR'):
            await jobs.run(int(fail['id']))
        self.assertEqual((await jobs.detail(tid,int(fail['id'])))['state'],'failed')
        pending=await jobs.enqueue(tid,'report',fid)
        self.assertEqual((await jobs.cancel(tid,int(pending['id'])))['state'],'cancelled')
        other_finding=await store.report_finding(iid,'another fixture')
        batch=await jobs.enqueue(tid,'report_task')
        async def partial(store,finding_id,notes):
            if finding_id==fid:raise RuntimeError('first report failed')
            return 'saved'
        with patch('dream.reporter.synthesize_finding_report',side_effect=partial),self.assertLogs('dream.operation_jobs',level='ERROR'):
            await jobs.run(int(batch['id']))
        result=await jobs.detail(tid,int(batch['id']))
        self.assertEqual(result['state'],'failed')
        self.assertEqual(result['result']['saved_findings'],[str(other_finding)])
        self.assertEqual(result['result']['failed_findings'],[str(fid)])

    async def test_running_job_cancel_and_orphan_recovery_finalize_inconclusive(self):
        tid,store,iid,eid,fid=await self.fixture_finding();await Registry(self.pool).seed();jobs=OperationJobs(self.pool)
        row=await jobs.enqueue(tid,'retest',fid);entered=asyncio.Event()
        async def hold(store,row):entered.set();await asyncio.Event().wait()
        with patch.object(jobs,'execute',hold):
            run=asyncio.create_task(jobs.run(int(row['id'])))
            await entered.wait();await jobs.cancel(tid,int(row['id']));await asyncio.wait_for(run,5)
        self.assertEqual((await jobs.detail(tid,int(row['id'])))['state'],'cancelled')
        orphan=await jobs.enqueue(tid,'retest',fid)
        async with self.pool.acquire() as con:
            sid=await con.fetchval("INSERT INTO agent_sessions(exploration_id,node_id,agent,operation_job_id) VALUES($1,$2,'retester',$3) RETURNING id",tid,fid,int(orphan['id']))
            await con.execute("INSERT INTO finding_retests(finding_id,session_id,conclusion,detail,verification,finalized) VALUES($1,$2,'cannot_confirm','staged', $3,false)",fid,sid,{'requested_conclusion':'fixed'})
            await con.execute("UPDATE operation_jobs SET state='running',session_low_id=$2 WHERE id=$1",int(orphan['id']),sid-1)
        await jobs.run(int(orphan['id']))
        self.assertEqual((await jobs.detail(tid,int(orphan['id'])))['state'],'interrupted')
        verdict=(await store.list_retests(fid))[0]
        self.assertTrue(verdict['finalized']);self.assertEqual(verdict['conclusion'],'cannot_confirm')
        self.assertEqual((await store.get_finding(fid))['state'],'confirmed')

    async def test_cli_admission_uses_global_cap_and_is_not_reaped_as_dead(self):
        first,second=await self.task(),await self.task()
        from dream import task_manager
        with patch.object(task_manager,'CONFIG',replace(task_manager.CONFIG,max_tasks=1)):
            async with direct_admission(self.pool,first,1):
                await self.manager._reconcile()
                self.assertEqual((await self.queue.detail(first))['execution_state'],'running')
                with self.assertRaises(TaskBusy):
                    async with direct_admission(self.pool,second,1):pass
        async with self.pool.acquire() as con:await con.execute('INSERT INTO execution_limits(singleton,tasks,operations) VALUES(true,1,2)')
        with patch.object(task_manager,'CONFIG',replace(task_manager.CONFIG,max_tasks=4)):
            async with direct_admission(self.pool,first,1):
                with self.assertRaises(TaskBusy):
                    async with direct_admission(self.pool,second,1):pass

    async def test_active_goals_pause_normalizes_objective_and_resume_does_not_rerun_goals(self):
        from dream import main as cli
        from dream.task_process import run_admitted
        tid=await self.task(start=True);row=await self.manager._claim();entered=asyncio.Event()
        async def decompose(store,*args):entered.set();await asyncio.Event().wait()
        with patch.object(cli,'_decompose',decompose):
            running=asyncio.create_task(run_admitted(self.pool,tid,row['token'],execute=cli.execute_task))
            await entered.wait();await self.queue.control(tid,'pause')
            with self.assertRaises(asyncio.CancelledError):await asyncio.wait_for(running,5)
        await self.manager._reconcile()
        self.assertEqual((await self.queue.detail(tid))['execution_state'],'paused')
        self.assertEqual(await self.sql('SELECT phase FROM task_runtime WHERE exploration_id=$1',tid),'ready')
        self.assertEqual(await self.sql("SELECT count(*) FROM exploration_nodes WHERE exploration_id=$1 AND kind='goal'",tid),1)
        self.assertEqual((await self.queue.resume(tid))['mode'],'resume')

    async def test_cli_admission_connection_loss_cancels_and_releases_slot(self):
        from dream.task_manager import job_key
        tid=await self.task();entered=asyncio.Event()
        async def run():
            async with direct_admission(self.pool,tid,1):entered.set();await asyncio.Event().wait()
        running=asyncio.create_task(run());await entered.wait()
        async with self.pool.acquire() as con:
            key=await con.fetchval('SELECT hashtextextended($1,0)',job_key(tid))
            pid=await con.fetchval("SELECT pid FROM pg_locks WHERE locktype='advisory' AND classid=$1::bigint::oid AND objid=$2::bigint::oid AND granted",(key>>32)&0xffffffff,key&0xffffffff)
            await con.fetchval('SELECT pg_terminate_backend($1)',pid)
        with self.assertRaises(asyncio.CancelledError):await asyncio.wait_for(running,5)
        self.assertEqual((await self.queue.detail(tid))['execution_state'],'interrupted')


@unittest.skipUnless(os.environ.get('DREAM_TEST_PG_DSN'),'set dedicated DREAM_TEST_PG_DSN')
class HttpLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import uuid
        self.schema='dream_http_api_test_'+uuid.uuid4().hex
        self.admin=await asyncpg.connect(os.environ['DREAM_TEST_PG_DSN'])
        self.addAsyncCleanup(self.admin.close)
        await self.admin.execute(f'CREATE SCHEMA "{self.schema}"')
        self.addAsyncCleanup(self.admin.execute,f'DROP SCHEMA "{self.schema}" CASCADE')
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        parts=urlsplit(os.environ['DREAM_TEST_PG_DSN']);query=dict(parse_qsl(parts.query));query['options']=f'-csearch_path={self.schema},pg_catalog'
        self.env=dict(os.environ,DREAM_PG_DSN=urlunsplit(parts._replace(query=urlencode(query))),DREAM_API_TOKEN='http-local-fixture',DREAM_MODEL='invalid:no-provider',
            DREAM_PROXY='0',DREAM_AUTO_REPORT='0',DREAM_WORKDIR=str(Path(self.temp.name)/'work'),DREAM_OUT_DIR=str(Path(self.temp.name)/'out'),
            DREAM_DEBOUNCE='0',DREAM_HEARTBEAT=getattr(self,'heartbeat_seconds','0.1'),DREAM_STAGNATION_ROUNDS='0',
            DREAM_DEADLINE=getattr(self,'deadline_seconds','120'),PYTHONDONTWRITEBYTECODE='1')
        self.processes=[];self.addAsyncCleanup(self.cleanup)
        await self.start()

    async def start(self):
        options={'creationflags':subprocess.CREATE_NO_WINDOW} if os.name=='nt' else {'start_new_session':True}
        log=Path(self.temp.name)/f'api-{len(self.processes)}.log'
        stderr=log.open('wb');self.addCleanup(stderr.close)
        proc=await asyncio.create_subprocess_exec(sys.executable,'-B',str(Path(__file__).parent/'fixtures/application_api.py'),env=self.env,
            stdout=asyncio.subprocess.PIPE,stderr=stderr,**options)
        self.processes.append(proc)
        async with asyncio.timeout(25):
            while True:
                line=await proc.stdout.readline()
                if not line:raise AssertionError('API failed: '+log.read_text(errors='replace')[-5000:])
                if line.startswith(b'READY '):
                    port=int(line.decode().split()[1]);break
        self.client=httpx.AsyncClient(base_url=f'http://127.0.0.1:{port}',headers={'Authorization':'Bearer http-local-fixture'},timeout=20)
        self.addAsyncCleanup(self.client.aclose)

    async def cleanup(self):
        for proc in self.processes:
            if proc.returncode is None:proc.kill()
            await proc.wait()

    async def until(self,path,predicate):
        async with asyncio.timeout(25):
            while True:
                response=await self.client.get(path)
                self.assertEqual(response.status_code,200,response.text)
                if predicate(response.json()):return response.json()
                await asyncio.sleep(0.1)

    async def post(self,path,body=None):
        response=await self.client.post(path,json=body or {})
        self.assertIn(response.status_code,(200,201,202),response.text)
        return response.json()

    async def test_complete_http_task_evidence_events_report_retest_and_backend_restart(self):
        created=await self.post('/api/tasks',{'goal':'verify local fixture','start':True,'workers':1});tid=created['id']
        findings=await self.until(f'/api/tasks/{tid}/nodes?kind=finding',lambda p:len(p['nodes'])==1)
        fid=findings['nodes'][0]['id']
        await self.post(f'/api/tasks/{tid}/pause')
        await self.until(f'/api/tasks/{tid}/execution',lambda p:p['execution_state']=='paused')
        traffic=(await self.client.get(f'/api/tasks/{tid}/traffic')).json();self.assertTrue(traffic['traffic'])
        evidence=(await self.client.get(f'/api/tasks/{tid}/findings/{fid}/evidence')).json();self.assertEqual(len(evidence['bindings']),1)
        binding=evidence['bindings'][0]['id']
        detail=await self.client.get(f'/api/tasks/{tid}/findings/{fid}/evidence/{binding}')
        self.assertEqual(detail.json()['bindings'][0]['content']['response']['body'],'fixture-vuln')
        artifact=await self.client.get(f'/api/tasks/{tid}/artifacts/proof.txt')
        self.assertEqual(artifact.text,'local fixture artifact')
        cursor=(await self.client.get(f'/api/tasks/{tid}/events/cursor')).json()['cursor']
        await self.post(f'/api/tasks/{tid}/resume')
        await self.until(f'/api/tasks/{tid}/execution',lambda p:p['status']=='achieved')
        report=await self.post(f'/api/tasks/{tid}/findings/{fid}/report',{'request_key':'report-click'})
        await self.until(f'/api/tasks/{tid}/jobs/{report["id"]}',lambda p:p['state'] in ('completed','failed'))
        result=(await self.client.get(f'/api/tasks/{tid}/jobs/{report["id"]}')).json()
        self.assertEqual(result['state'],'completed',result)
        sessions=(await self.client.get(f'/api/tasks/{tid}/sessions?agent=reporter')).json()['sessions']
        self.assertTrue(sessions)
        session_log=await self.client.get(f'/api/tasks/{tid}/sessions/{sessions[0]["id"]}/events')
        self.assertTrue(session_log.json()['events'])
        markdown=await self.client.get(f'/api/tasks/{tid}/report?format=md&download=true')
        self.assertEqual(markdown.status_code,200);self.assertIn('Remediation',markdown.text)
        batch=await self.post(f'/api/tasks/{tid}/report-jobs')
        await self.until(f'/api/tasks/{tid}/jobs/{batch["id"]}',lambda p:p['state']=='completed')
        retest=await self.post(f'/api/tasks/{tid}/findings/{fid}/retests',{'notes':'local authorized control and probe'})
        done=await self.until(f'/api/tasks/{tid}/jobs/{retest["id"]}',lambda p:p['state'] in ('completed','failed'))
        self.assertEqual(done['state'],'completed',done)
        verdict=(await self.client.get(f'/api/tasks/{tid}/findings/{fid}/retests')).json()['retests'][0]
        self.assertEqual(verdict['conclusion'],'reproducible',verdict)
        events=(await self.client.get(f'/api/tasks/{tid}/events/history?after_id={cursor}&limit=500')).json()
        self.assertTrue(any(e['kind']=='operation_jobs.update' for e in events['events']))
        # Disconnect a real SSE response, then resume with Last-Event-ID.
        async with self.client.stream('GET',f'/api/tasks/{tid}/events?after_id={cursor}') as stream:
            async for line in stream.aiter_lines():
                if line.startswith('id: '):last=line[4:];break
        async with self.client.stream('GET',f'/api/tasks/{tid}/events?after_id=0',headers={'Last-Event-ID':last}) as stream:
            async for line in stream.aiter_lines():
                if line.startswith('id: '):self.assertGreater(int(line[4:]),int(last));break
        held=await self.post(f'/api/tasks/{tid}/findings/{fid}/report',{'notes':'HOLD_FOR_RESTART'})
        await self.until(f'/api/tasks/{tid}/jobs/{held["id"]}',lambda p:p['state']=='running' and bool(p['session_ids']))
        self.processes[-1].kill();await self.processes[-1].wait();await self.client.aclose()
        await self.start()
        recovered=await self.until(f'/api/tasks/{tid}/jobs/{held["id"]}',lambda p:p['state']=='interrupted')
        self.assertIn('Previous process',recovered['error'])
        again=await self.post(f'/api/tasks/{tid}/findings/{fid}/report')
        await self.until(f'/api/tasks/{tid}/jobs/{again["id"]}',lambda p:p['state']=='completed')
        replay=await self.client.get(f'/api/tasks/{tid}/events/history?after_id={last}')
        self.assertTrue(replay.json()['events'])
        held_retest=await self.post(f'/api/tasks/{tid}/findings/{fid}/retests',{'notes':'HOLD_FOR_RESTART'})
        await self.until(f'/api/tasks/{tid}/jobs/{held_retest["id"]}',lambda p:p['state']=='running' and bool(p['session_ids']))
        self.processes[-1].kill();await self.processes[-1].wait();await self.client.aclose()
        await self.start()
        await self.until(f'/api/tasks/{tid}/jobs/{held_retest["id"]}',lambda p:p['state']=='interrupted')
        after_restart=(await self.client.get(f'/api/tasks/{tid}/findings/{fid}/retests')).json()['retests']
        self.assertEqual(after_restart[-1]['conclusion'],'cannot_confirm')
        self.assertTrue(after_restart[-1]['finalized'])
        stopped=await self.post('/api/tasks',{'goal':'second local fixture','start':True,'workers':1});second=stopped['id']
        await self.until(f'/api/tasks/{second}/nodes?kind=finding',lambda p:len(p['nodes'])==1)
        await self.post(f'/api/tasks/{second}/stop')
        await self.until(f'/api/tasks/{second}/execution',lambda p:p['execution_state']=='stopped')
