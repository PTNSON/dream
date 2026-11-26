"""Authenticated task creation and persistent execution admission (no UI required)."""
from typing import Literal
from fastapi import APIRouter, Depends, Request
from pydantic import Field, StrictBool, StrictInt, field_validator

from .registry import authenticated
from dream.registry import Input
from dream.task_manager import TaskQueue
from dream.config import CONFIG

router = APIRouter(prefix='/api', dependencies=[Depends(authenticated)])


class CreateTask(Input):
    goal: str = Field(min_length=1, max_length=100000)
    description: str = Field(default='', max_length=100000)
    workers: StrictInt = Field(default=CONFIG.workers, ge=1, le=32)
    start: StrictBool = False
    seed_first_intent: StrictBool = False
    source_task_ids: list[StrictInt] = Field(default_factory=list, max_length=8)
    company_ids: list[StrictInt] = Field(default_factory=list, max_length=32)
    asset_mode: Literal['fresh', 'reuse'] = 'reuse'

    @field_validator('source_task_ids', 'company_ids', mode='before')
    @classmethod
    def source_ids(cls, values):
        if isinstance(values,list):
            return [int(value) if isinstance(value,str) and value.isascii() and value.isdecimal() and len(value)<=19 else value for value in values]
        return values


class StartTask(Input):
    workers: StrictInt | None = Field(default=None, ge=1, le=32)


class ControlTask(Input):
    reason: str = Field(default='', max_length=4000)


@router.post('/tasks', status_code=201)
async def create_task(body: CreateTask, request: Request):
    return await TaskQueue(request.app.state.pool).create(**body.model_dump())


@router.post('/tasks/{task_id}/start', status_code=202)
async def start_task(task_id: int, request: Request, body: StartTask = StartTask()):
    return await TaskQueue(request.app.state.pool).enqueue(task_id, **body.model_dump())


@router.get('/tasks/{task_id}/execution')
async def execution(task_id: int, request: Request):
    return await TaskQueue(request.app.state.pool).detail(task_id)


@router.delete('/tasks/{task_id}/queue')
async def dequeue(task_id: int, request: Request):
    return await TaskQueue(request.app.state.pool).cancel_queued(task_id)


@router.post('/tasks/{task_id}/pause', status_code=202)
async def pause_task(task_id: int, request: Request, body: ControlTask = ControlTask()):
    return await TaskQueue(request.app.state.pool).control(task_id, 'pause', body.reason)


@router.post('/tasks/{task_id}/resume', status_code=202)
async def resume_task(task_id: int, request: Request, body: StartTask = StartTask()):
    return await TaskQueue(request.app.state.pool).resume(task_id, **body.model_dump())


@router.post('/tasks/{task_id}/stop', status_code=202)
async def stop_task(task_id: int, request: Request, body: ControlTask = ControlTask()):
    return await TaskQueue(request.app.state.pool).control(task_id, 'stop', body.reason)
