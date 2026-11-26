from fastapi import APIRouter,Depends,Request
from pydantic import Field,StrictStr
from .registry import authenticated
from .graphs import no_store,AfterID,PageSize
from dream.registry import Input
from dream.operation_jobs import OperationJobs
from dream.storage import Store

router=APIRouter(prefix='/api',dependencies=[Depends(authenticated),Depends(no_store)])
class JobInput(Input):
    notes:str=Field(default='',max_length=4000)
    request_key:str|None=Field(default=None,min_length=1,max_length=128)
class CvssInput(Input):
    cvss_vector:StrictStr=Field(default='',max_length=200)
def jobs(request):return OperationJobs(request.app.state.pool)

@router.put('/tasks/{task_id}/findings/{finding_id}/cvss')
async def set_cvss(task_id:int,finding_id:int,request:Request,body:CvssInput):
    return await Store(request.app.state.pool,task_id).set_finding_cvss(finding_id,body.cvss_vector)

@router.post('/tasks/{task_id}/findings/{finding_id}/report',status_code=202)
async def report(task_id:int,finding_id:int,request:Request,body:JobInput=JobInput()):return await jobs(request).enqueue(task_id,'report',finding_id,**body.model_dump())

@router.post('/tasks/{task_id}/report-jobs',status_code=202)
async def task_report(task_id:int,request:Request,body:JobInput=JobInput()):return await jobs(request).enqueue(task_id,'report_task',**body.model_dump())

@router.post('/tasks/{task_id}/findings/{finding_id}/retests',status_code=202)
async def retest(task_id:int,finding_id:int,request:Request,body:JobInput=JobInput()):return await jobs(request).enqueue(task_id,'retest',finding_id,**body.model_dump())

@router.get('/tasks/{task_id}/jobs')
async def job_list(task_id:int,request:Request,after_id:AfterID=0,limit:PageSize=100):return await jobs(request).page(task_id,after_id=after_id,limit=limit)

@router.get('/tasks/{task_id}/jobs/{job_id}')
async def job_detail(task_id:int,job_id:int,request:Request):return await jobs(request).detail(task_id,job_id)

@router.post('/tasks/{task_id}/jobs/{job_id}/cancel',status_code=202)
async def job_cancel(task_id:int,job_id:int,request:Request):return await jobs(request).cancel(task_id,job_id)
