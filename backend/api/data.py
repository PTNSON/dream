from typing import Annotated
from fastapi import APIRouter,Depends,Request,Query
from fastapi.responses import Response,FileResponse
from .registry import authenticated
from .graphs import no_store,AfterID,PageSize
from dream.application_reads import ApplicationReads

router=APIRouter(prefix='/api',dependencies=[Depends(authenticated),Depends(no_store)])
def read(request):return ApplicationReads(request.app.state.pool)

@router.get('/tasks/{task_id}/agent-history')
async def agent_history(task_id:int,request:Request,agent:str,node_id:int|None=None,after_id:AfterID=0,before_id:AfterID|None=None,latest:bool=False,limit:Annotated[int,Query(ge=1,le=100)]=100):
    return await read(request).agent_history(task_id,agent=agent,node_id=node_id,after_id=after_id,before_id=before_id,latest=latest,limit=limit)

@router.get('/tasks/{task_id}/summary')
async def task_summary(task_id:int,request:Request):return await read(request).task_summary(task_id)

@router.get('/tasks/{task_id}/sessions')
async def sessions(task_id:int,request:Request,after_id:AfterID=0,limit:PageSize=100,agent:str|None=None):return await read(request).sessions(task_id,after_id=after_id,limit=limit,agent=agent)

@router.get('/tasks/{task_id}/sessions/{session_id}/events')
async def session_events(task_id:int,session_id:int,request:Request,after_id:AfterID=0,limit:Annotated[int,Query(ge=1,le=100)]=100,before_id:AfterID|None=None,latest:bool=False):return await read(request).session_events(task_id,session_id,after_id=after_id,limit=limit,before_id=before_id,latest=latest)

@router.get('/task-list')
async def tasks(request:Request,after_id:AfterID=0,limit:PageSize=100,status:str|None=None,q:str='',state:str|None=None):
    return await read(request).tasks(after_id=after_id,limit=limit,status=status,q=q,state=state)

@router.get('/tasks/{task_id}/nodes')
async def nodes(task_id:int,request:Request,after_id:AfterID=0,limit:PageSize=100,kind:str|None=None,state:str|None=None,severity:str|None=None,q:str='',before_id:AfterID|None=None,latest:bool=False):
    return await read(request).nodes(task_id,after_id=after_id,limit=limit,kind=kind,state=state,severity=severity,q=q,before_id=before_id,latest=latest)

@router.get('/tasks/{task_id}/traffic')
async def traffic(task_id:int,request:Request,after_id:AfterID=0,limit:PageSize=100,q:str='',node_id:int|None=None,method:str|None=None,status:str|None=None,
                  host:str='',contains:str='',body_contains:str='',resp_min:int|None=None,resp_max:int|None=None,
                  page:int|None=None,sort:str='id',order:str='asc'):
    return await read(request).traffic(task_id,after_id=after_id,limit=limit,q=q,node_id=node_id,method=method,status=status,
        host=host,contains=contains,body_contains=body_contains,resp_min=resp_min,resp_max=resp_max,page=page,sort=sort,order=order)

@router.get('/tasks/{task_id}/traffic/{evidence_id}')
async def traffic_detail(task_id:int,evidence_id:int,request:Request):return await read(request).traffic_detail(task_id,evidence_id)

@router.get('/tasks/{task_id}/findings/{finding_id}/evidence')
async def finding_evidence(task_id:int,finding_id:int,request:Request,after_position:Annotated[int,Query(ge=-1,le=2147483647)]=-1,limit:Annotated[int,Query(ge=1,le=100)]=50):
    return await read(request).finding_evidence(task_id,finding_id,after_position=after_position,limit=limit)

@router.get('/tasks/{task_id}/findings/{finding_id}/evidence/{binding_id}')
async def finding_binding(task_id:int,finding_id:int,binding_id:int,request:Request):return await read(request).finding_evidence(task_id,finding_id,binding_id)

@router.get('/tasks/{task_id}/findings/{finding_id}/retests')
async def retests(task_id:int,finding_id:int,request:Request,after_id:AfterID=0,limit:PageSize=100):return await read(request).retests(task_id,finding_id,after_id=after_id,limit=limit)

@router.get('/tasks/{task_id}/report')
async def report(task_id:int,request:Request,format:str='json',download:bool=False):
    data=await read(request).report(task_id,format)
    if format=='json' and not download:return data
    from fastapi.encoders import jsonable_encoder
    import json
    content=json.dumps(jsonable_encoder(data),ensure_ascii=False) if format=='json' else data
    headers={'Cache-Control':'no-store'}
    if download:
        filename = ({'summary':f'report-{task_id}-summary.md','reports':f'report-{task_id}-detailed.md'}).get(format, f'report-{task_id}.{format}')
        headers['Content-Disposition'] = f'attachment; filename="{filename}"'
    return Response(content,media_type='application/json' if format=='json' else 'text/markdown',headers=headers)

@router.get('/tasks/{task_id}/artifacts')
async def artifacts(task_id:int,request:Request):return await read(request).artifacts(task_id)

@router.get('/tasks/{task_id}/artifacts/{path:path}')
async def artifact(task_id:int,path:str,request:Request):return FileResponse(await read(request).artifact(task_id,path),filename=path.rsplit('/',1)[-1],headers={'Cache-Control':'no-store'})
