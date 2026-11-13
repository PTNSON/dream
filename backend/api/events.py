from fastapi import APIRouter,Depends,Request,Header,Query
from fastapi.responses import StreamingResponse
from .registry import authenticated
from .graphs import AfterID,PageSize,no_store
from dream.events import EventReader

router=APIRouter(prefix='/api',dependencies=[Depends(authenticated),Depends(no_store)])

@router.get('/events/cursor')
async def global_cursor(request:Request):return await EventReader(request.app.state.pool).cursor()

@router.get('/tasks/{task_id}/events/cursor')
async def task_cursor(task_id:int,request:Request):return await EventReader(request.app.state.pool).cursor(task_id)

@router.get('/events/history')
async def global_history(request:Request,after_id:AfterID=0,before_id:AfterID|None=None,latest:bool=False,limit:PageSize=100):
    return await EventReader(request.app.state.pool).page(after_id=after_id,before_id=before_id,latest=latest,limit=limit)

@router.get('/tasks/{task_id}/events/history')
async def history(task_id:int,request:Request,after_id:AfterID=0,before_id:AfterID|None=None,latest:bool=False,limit:PageSize=100):
    return await EventReader(request.app.state.pool).page(task_id,after_id=after_id,before_id=before_id,latest=latest,limit=limit)

async def response(request,task_id,after_id,last):
    from dream.graph_reader import _nonnegative
    if last:
        try:after_id=int(last)
        except ValueError:raise ValueError('Last-Event-ID must be a nonnegative bigint') from None
    _nonnegative(after_id,'after_id')
    reader=EventReader(request.app.state.pool)
    await reader.page(task_id,after_id=after_id,limit=1) # Fail before sending HTTP headers.
    return StreamingResponse(reader.stream(request,task_id,after_id=after_id),media_type='text/event-stream',headers={'Cache-Control':'no-store','X-Accel-Buffering':'no'})

@router.get('/events')
async def global_stream(request:Request,after_id:AfterID=0,last_event_id:str=Header(default='')):return await response(request,None,after_id,last_event_id)

@router.get('/tasks/{task_id}/events')
async def stream(task_id:int,request:Request,after_id:AfterID=0,last_event_id:str=Header(default='')):return await response(request,task_id,after_id,last_event_id)
