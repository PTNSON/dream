"""Task-bound MainAgent and explicit source-context contracts for the frontend."""
from fastapi import APIRouter, Depends, Query, Request
from pydantic import Field, StrictInt, field_validator

from .registry import authenticated
from .graphs import no_store, AfterID
from dream.registry import Input
from dream.task_chat import TaskChat
from dream.storage import Store
from dream.graph_reader import GraphNotFound

router = APIRouter(prefix='/api/tasks',dependencies=[Depends(authenticated),Depends(no_store)])


class Conversation(Input):
    title: str = Field(default='MainAgent',min_length=1,max_length=200)


class Message(Input):
    conversation_id: StrictInt = Field(gt=0,le=9223372036854775807)
    message: str = Field(min_length=1,max_length=64000)
    request_key: str | None = Field(default=None,min_length=1,max_length=128)

    @field_validator('conversation_id',mode='before')
    @classmethod
    def conversation_key(cls,value):
        if isinstance(value,str) and value.isascii() and value.isdecimal() and len(value)<=19:
            return int(value)
        return value


@router.post('/{task_id}/chat/conversations',status_code=201)
async def create(task_id:int, body:Conversation, request:Request):
    return await TaskChat(request.app.state.pool).create(task_id,body.title)


@router.get('/{task_id}/chat/conversations')
async def conversations(task_id:int, request:Request, after_id:AfterID=0, limit:int=100):
    return await TaskChat(request.app.state.pool).conversations(task_id,after_id=after_id,limit=limit)


@router.post('/{task_id}/chat/messages',status_code=202)
async def send(task_id:int, body:Message, request:Request):
    return await TaskChat(request.app.state.pool).send(task_id,**body.model_dump())


@router.get('/{task_id}/chat/conversations/{conversation_id}/messages')
async def messages(task_id:int, conversation_id:int, request:Request, after_id:AfterID=0, limit:int=100):
    return await TaskChat(request.app.state.pool).history(task_id,conversation_id,after_id=after_id,limit=limit)


@router.get('/{task_id}/chat/status')
async def status(task_id:int, request:Request):
    return await TaskChat(request.app.state.pool).status(task_id)


@router.post('/{task_id}/chat/stop')
async def stop(task_id:int, request:Request):
    return await TaskChat(request.app.state.pool).cancel(task_id)


async def context_store(request, task_id):
    async with request.app.state.pool.acquire() as con:
        await TaskChat(request.app.state.pool)._task(con,task_id)
    return Store(request.app.state.pool,task_id)


def source_dto(result):
    if isinstance(result,list): return [source_dto(value) for value in result]
    if not isinstance(result,dict): return result
    # Convert metadata only. Original model/tool evidence payloads are untouched.
    item=dict(result)
    for key in ('id','finding_id','node_id','intent_id','source_task_id','exploration_id','activity_id','next_after_id','source_id','from_intent','exposure_id'):
        if item.get(key) is not None:item[key]=str(item[key])
    for key in ('nodes','steps','bindings','sources'):
        if key in item:item[key]=source_dto(item[key])
    for key in ('parents','yields'):
        if key in item:item[key]=[str(value) for value in item[key]]
    return item


@router.get('/{task_id}/context/sources')
async def sources(task_id:int, request:Request):
    store=await context_store(request,task_id)
    return {'task_id':str(task_id),'sources':source_dto(await store.source_tasks())}


@router.get('/{task_id}/context/results')
async def results(task_id:int, request:Request, kind:str='fact', after_id:AfterID=0, limit:int=20, q:str=''):
    store=await context_store(request,task_id)
    return source_dto(await store.context_nodes(kind,after_id=after_id,limit=limit,query=q))


@router.get('/{task_id}/context/nodes/{node_id}')
async def node(task_id:int, node_id:int, request:Request):
    store=await context_store(request,task_id)
    try:return source_dto(await store.context_node(node_id))
    except ValueError as error:raise GraphNotFound(str(error)) from None


@router.get('/{task_id}/context/findings/{finding_id}/evidence')
async def evidence(task_id:int, finding_id:int, request:Request, binding_id:int|None=None, after_position:int=-1, limit:int=50):
    store=await context_store(request,task_id)
    try:return source_dto(await store.context_evidence(finding_id,binding_id,after_position=after_position,limit=limit))
    except ValueError as error:
        if 'not found' in str(error):raise GraphNotFound(str(error)) from None
        raise


@router.get('/{task_id}/context/intents/{intent_id}/trace')
async def trace(task_id:int, intent_id:int, request:Request, after_id:AfterID=0, limit:int=20, q:str='', step_ids:list[int]|None=Query(default=None)):
    store=await context_store(request,task_id)
    try:return source_dto(await store.context_worker_trace(intent_id,after_id,limit,q,step_ids))
    except ValueError as error:raise GraphNotFound(str(error)) from None


@router.get('/{task_id}/context/intents/{intent_id}/output')
async def output(task_id:int, intent_id:int, request:Request):
    store=await context_store(request,task_id)
    try:return source_dto(await store.context_worker_output(intent_id))
    except ValueError as error:raise GraphNotFound(str(error)) from None


@router.get('/{task_id}/directives')
async def directives(task_id:int, request:Request, after_id:AfterID=0, limit:int=100):
    from dream.graph_reader import _limit
    _limit(limit,'limit',100)
    await context_store(request,task_id)
    async with request.app.state.pool.acquire() as con:
        rows=await con.fetch('SELECT * FROM task_directives WHERE exploration_id=$1 AND id>$2 ORDER BY id LIMIT $3',task_id,after_id,limit+1)
    return {'directives':[source_dto(dict(r)) for r in rows[:limit]],'has_more':len(rows)>limit,
            'next_after_id':str(rows[limit-1]['id']) if len(rows)>limit else None}
