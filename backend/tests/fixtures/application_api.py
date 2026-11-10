"""Actual uvicorn + production services; scripted models and a local loopback target only."""
import asyncio
import functools
import json
import logging
import os
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage,HumanMessage,ToolMessage
from langchain_core.outputs import ChatResult,ChatGeneration
from langchain_core.tools import StructuredTool
from dream import main as cli
from dream import agents,task_manager,task_process
from dream.engine import engine as engine_module
from dream.agent_logging import current_agent_session
from dream.recovery import current_owner
from dream.storage.db import _init_connection
import asyncpg
import uvicorn

TARGET=''

class ScriptedModel(BaseChatModel):
    role:str
    @property
    def _llm_type(self):return 'local-api-integration-fixture'
    def bind_tools(self,*args,**kwargs):return self
    def _generate(self,*args,**kwargs):raise RuntimeError('async fixture only')
    async def _agenerate(self,messages,**kwargs):
        session=current_agent_session();store=session.store
        done=AIMessage(content='local fixture completed')
        def call(name,args):return AIMessage(content='',tool_calls=[{'name':name,'args':args,'id':f'{name}-{len(messages)}'}])
        if self.role=='worker':
            if any('RECORD_ERROR_FIXTURE' in str(m.content) for m in messages):
                raise RuntimeError('scripted local model failure: no provider was contacted')
            response=done if any(isinstance(m,ToolMessage) or isinstance(m,HumanMessage) and m.content=='Continue execution.' for m in messages) else call('fixture_probe',{})
        elif self.role=='reporter':
            if any(isinstance(m,HumanMessage) and 'HOLD_FOR_RESTART' in str(m.content) for m in messages):await asyncio.Event().wait()
            last=next((m for m in reversed(messages) if isinstance(m,ToolMessage)),None)
            if last is None:response=call('get_finding_evidence',{'finding_id':session.node_id})
            elif last.name=='get_finding_evidence':
                value=json.loads(last.content) if isinstance(last.content,str) else last.content
                response=call('update_finding_report',{'finding_id':session.node_id,'evidence_version':value['version'],
                    'report_markdown':'## Local fixture finding\nReproduce: GET /issue.\nImpact: fixture marker disclosed.\nRemediation: remove the fixture disclosure.\n'})
            else:response=done
        else:
            if any(isinstance(m,HumanMessage) and 'HOLD_FOR_RESTART' in str(m.content) for m in messages):await asyncio.Event().wait()
            observations=await store.retest_observations(session.node_id,session.session_id)
            if not observations:response=call('http_request',{'method':'GET','url':TARGET+'/baseline'})
            elif len(observations)==1:response=call('http_request',{'method':'GET','url':TARGET+'/issue'})
            elif not any(isinstance(m,ToolMessage) and m.name=='conclude_retest' for m in messages):
                response=call('conclude_retest',{'conclusion':'reproducible','detail':'Local fixture issue marker reproduced with a successful control.',
                    'test_event_id':observations[-1]['id'],'control_event_id':observations[0]['id'],'authentication':'not_required',
                    'prerequisites_verified':True,'issue_observed':True})
            else:response=done
        # Synthetic usage verifies aggregation/recordings; it is never a provider bill.
        response.usage_metadata={'input_tokens':32,'output_tokens':8,'total_tokens':40,
                                 'input_token_details':{'cache_read':16}}
        return ChatResult(generations=[ChatGeneration(message=response)])


async def decompose(store,goal,desc):
    await store.add_goal(goal)
    await store.add_task_scope('url',TARGET)
    await store.add_intent('local fixture probe')


def domain(store,iid):
    async def fixture_probe():
        """Create local recorded evidence and a finding, then wait for API pause."""
        aid=await store.insert_asset('endpoint',{'url':TARGET+'/issue','method':'GET'},iid)
        eid=await store.record_evidence('GET',TARGET+'/issue',200,{'body':''},{'body':'fixture-vuln'},node_id=iid)
        await store.record_fact(iid,'local issue observation',asset_ids=[aid])
        await store.report_finding(iid,'local fixture issue',detail='recorded fixture disclosure',severity='low',asset_ids=[aid],traffic_refs=[{'traffic_id':eid,'role':'proof'}])
        from dream.config import CONFIG
        directory=Path(CONFIG.command_workdir)/f'exp{store.exp_id}';directory.mkdir(parents=True,exist_ok=True)
        (directory/'proof.txt').write_text('local fixture artifact',encoding='utf8')
        await asyncio.Event().wait()
    return [StructuredTool.from_function(coroutine=fixture_probe,name='fixture_probe')]


def planner(store,*args,**kwargs):
    async def run(*args,**kwargs):
        if not await store.has_active_intent():
            async with store.pool.acquire() as con:
                gid=await con.fetchval("SELECT id FROM exploration_nodes WHERE exploration_id=$1 AND kind='goal' AND state='open' ORDER BY id LIMIT 1",store.exp_id)
                fid=await con.fetchval("SELECT id FROM exploration_nodes WHERE exploration_id=$1 AND kind='fact' ORDER BY id LIMIT 1",store.exp_id)
            if gid and fid:await store.prove_goal(gid,fid,'local scripted proof')
        return {}
    return SimpleNamespace(ainvoke=run)


async def serve():
    global TARGET
    async def target(reader,writer):
        try:
            request=await reader.readuntil(b'\r\n\r\n')
            body=b'fixture-vuln' if b'/issue ' in request else b'baseline-ok'
            writer.write(b'HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: '+str(len(body)).encode()+b'\r\nConnection: close\r\n\r\n'+body)
            await writer.drain()
        finally:writer.close();await writer.wait_closed()
    server=await asyncio.start_server(target,'127.0.0.1',0)
    TARGET='http://127.0.0.1:'+str(server.sockets[0].getsockname()[1])
    from api.main import app
    # Child tasks use a fresh process in production. This fixture runs the exact
    # admitted runner in the API loop so its scripted models/local target stay local.
    async def spawn(manager,row):
        manager.fixture_runs=getattr(manager,'fixture_runs',[])
        manager.fixture_runs.append(asyncio.create_task(task_process.run_admitted(manager.pool,row['exploration_id'],row['token'])))
        # tick reconciliation needs a live job lock; run_admitted acquires it before
        # the next poll. Yield once so the runner starts immediately.
        await asyncio.sleep(0.05)
    async def close(manager):
        for run in getattr(manager,'fixture_runs',[]):run.cancel()
        await asyncio.gather(*getattr(manager,'fixture_runs',[]),return_exceptions=True)
    config=uvicorn.Config(app,host='127.0.0.1',port=0,log_level='error')
    http=uvicorn.Server(config)
    with patch.object(cli,'_decompose',decompose),patch.object(cli,'default_domain_tools',domain), \
         patch.object(engine_module.agents,'build_planner_agent',planner), \
         patch('dream.agents.worker.get_model',lambda:ScriptedModel(role='worker')), \
         patch('dream.agents.reporter.get_model',lambda:ScriptedModel(role='reporter')), \
         patch('dream.agents.retester.get_model',lambda:ScriptedModel(role='retester')), \
         patch.object(task_manager.TaskManager,'_spawn',spawn),patch.object(task_manager.TaskManager,'close_children',close):
        running=asyncio.create_task(http.serve())
        while not http.started:
            if running.done():await running
            await asyncio.sleep(0.02)
        print('READY '+str(http.servers[0].sockets[0].getsockname()[1]),flush=True)
        try:await running
        finally:
            http.should_exit=True;server.close();await server.wait_closed()


if __name__=='__main__':
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s: %(message)s')
    asyncio.run(serve())
