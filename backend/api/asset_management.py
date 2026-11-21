"""Authenticated company and task scope mutations."""
from fastapi import APIRouter, Depends, Request
from pydantic import Field, StrictInt, field_validator

from .registry import authenticated
from dream.graph_reader import GraphNotFound
from dream.registry import Input
from dream.storage import Store
from dream.storage.companies import CompanyService

router = APIRouter(prefix="/api", dependencies=[Depends(authenticated)])


class CompanyName(Input):
    name: str = Field(min_length=1, max_length=200)


class ScopeRuleInput(Input):
    kind: str
    value: str = Field(min_length=1, max_length=2000)
    reason: str = Field(default="", max_length=4000)


class AssetLink(Input):
    asset_id: StrictInt

    @field_validator('asset_id', mode='before')
    @classmethod
    def parse_id(cls, value):
        return int(value) if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 19 else value


class CompanyLink(Input):
    company_id: StrictInt

    @field_validator('company_id', mode='before')
    @classmethod
    def parse_id(cls, value):
        return int(value) if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 19 else value


class CompanyAssignment(Input):
    company_id: StrictInt | None = None

    @field_validator('company_id', mode='before')
    @classmethod
    def parse_id(cls, value):
        return int(value) if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 19 else value


async def task_store(request: Request, task_id: int) -> Store:
    async with request.app.state.pool.acquire() as con:
        exists = await con.fetchval(
            "SELECT EXISTS(SELECT 1 FROM explorations WHERE id=$1 AND NOT conversation_only)", task_id)
    if not exists:
        raise GraphNotFound("task not found")
    return Store(request.app.state.pool, task_id)


@router.get("/companies")
async def list_companies(request: Request):
    return await CompanyService(request.app.state.pool).list()


@router.post("/companies", status_code=201)
async def create_company(body: CompanyName, request: Request):
    return await CompanyService(request.app.state.pool).create(body.name)


@router.put("/companies/{company_id}")
async def rename_company(company_id: int, body: CompanyName, request: Request):
    return await CompanyService(request.app.state.pool).rename(company_id, body.name)


@router.delete("/companies/{company_id}")
async def delete_company(company_id: int, request: Request):
    await CompanyService(request.app.state.pool).delete(company_id)
    return {"deleted": True}


@router.post("/companies/{company_id}/scope", status_code=201)
async def add_company_scope(company_id: int, body: ScopeRuleInput, request: Request):
    return await CompanyService(request.app.state.pool).add_scope(company_id, body.kind, body.value)


@router.delete("/companies/{company_id}/scope/{scope_id}")
async def remove_company_scope(company_id: int, scope_id: int, request: Request):
    await CompanyService(request.app.state.pool).remove_scope(company_id, scope_id)
    return {"deleted": True}


@router.put("/assets/{asset_id}/company")
async def assign_asset_company(asset_id: int, body: CompanyAssignment, request: Request):
    await CompanyService(request.app.state.pool).assign_asset(asset_id, body.company_id)
    return {"updated": True}


@router.get("/tasks/{task_id}/scope")
async def list_task_scope(task_id: int, request: Request):
    return await (await task_store(request, task_id)).task_scope_rows()


@router.post("/tasks/{task_id}/scope", status_code=201)
async def add_task_scope(task_id: int, body: ScopeRuleInput, request: Request):
    store = await task_store(request, task_id)
    await store.add_task_scope(body.kind, body.value, body.reason)
    return await store.task_scope_rows()


@router.delete("/tasks/{task_id}/scope/{scope_id}")
async def remove_task_scope(task_id: int, scope_id: int, request: Request):
    await (await task_store(request, task_id)).remove_task_scope(scope_id)
    return {"deleted": True}


@router.post("/tasks/{task_id}/assets", status_code=201)
async def attach_asset(task_id: int, body: AssetLink, request: Request):
    await (await task_store(request, task_id)).attach_asset(body.asset_id)
    return {"attached": True}


@router.delete("/tasks/{task_id}/assets/{asset_id}")
async def detach_asset(task_id: int, asset_id: int, request: Request):
    await (await task_store(request, task_id)).detach_asset(asset_id)
    return {"detached": True}


@router.post("/tasks/{task_id}/companies", status_code=201)
async def attach_company(task_id: int, body: CompanyLink, request: Request):
    await (await task_store(request, task_id)).attach_company(body.company_id)
    return {"attached": True}


@router.delete("/tasks/{task_id}/companies/{company_id}")
async def detach_company(task_id: int, company_id: int, request: Request):
    await (await task_store(request, task_id)).detach_company(company_id)
    return {"detached": True}
