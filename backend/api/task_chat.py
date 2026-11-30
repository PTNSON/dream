"""Task-bound MainAgent chat API for the frontend."""
from fastapi import APIRouter, Depends, Request
from pydantic import Field, StrictInt, field_validator

from .registry import authenticated
from .graphs import no_store, AfterID
from dream.registry import Input
from dream.task_chat import TaskChat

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


