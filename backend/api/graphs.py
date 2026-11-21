"""Authenticated operator graph APIs. Not registered as tools available to agents."""
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse

from .registry import authenticated
from dream.graph_reader import GraphReader, GraphNotFound

def no_store(response: Response):
    response.headers['Cache-Control'] = 'no-store'


router = APIRouter(prefix='/api', dependencies=[Depends(authenticated), Depends(no_store)])
PositiveID = Annotated[int, Query(gt=0, le=9223372036854775807)]
AfterID = Annotated[int, Query(ge=0, le=9223372036854775807)]
PageSize = Annotated[int, Query(ge=1, le=500)]


def reader(request): return GraphReader(request.app.state.pool)


def graph_page(after_id: AfterID = 0, node_limit: PageSize = 100, edge_cursor: Annotated[str | None, Query(max_length=1000)] = None, edge_limit: PageSize = 200):
    return dict(after_id=after_id, node_limit=node_limit, edge_cursor=edge_cursor, edge_limit=edge_limit)


async def not_found_handler(request, exc: GraphNotFound):
    return JSONResponse(status_code=404, content={'detail': str(exc)})


@router.get('/assets/graph')
async def global_assets(request: Request, page: Annotated[dict, Depends(graph_page)], type: str | None = None, q: Annotated[str, Query(max_length=200)] = ''):
    return await reader(request).assets(type=type, q=q, **page)


@router.get('/assets/list')
async def global_asset_list(request: Request, type: str | None = None, q: Annotated[str, Query(max_length=200)] = '',
                            after_id: AfterID = 0, limit: PageSize = 50):
    return await reader(request).asset_list(type=type, q=q, after_id=after_id, limit=limit)


@router.get('/assets/{asset_id}')
async def global_asset(asset_id: int, request: Request):
    return await reader(request).asset_detail(asset_id)


@router.get('/assets/{asset_id}/neighbors')
async def global_neighbors(asset_id: int, request: Request, direction: str = 'children', after_id: AfterID = 0, limit: PageSize = 100):
    return await reader(request).asset_neighbors(asset_id, direction=direction, after_id=after_id, limit=limit)


@router.get('/assets/{asset_id}/tasks')
async def global_asset_tasks(asset_id: int, request: Request, after_id: AfterID = 0, limit: PageSize = 100):
    return await reader(request).asset_tasks(asset_id, after_id=after_id, limit=limit)


@router.get('/tasks/{task_id}/asset-graph')
async def task_assets(task_id: int, request: Request, page: Annotated[dict, Depends(graph_page)], type: str | None = None, q: Annotated[str, Query(max_length=200)] = ''):
    return await reader(request).assets(task_id, type=type, q=q, **page)


@router.get('/tasks/{task_id}/assets')
async def task_asset_list(task_id: int, request: Request, type: str | None = None,
                          q: Annotated[str, Query(max_length=200)] = '', after_id: AfterID = 0, limit: PageSize = 50):
    return await reader(request).asset_list(task_id, type=type, q=q, after_id=after_id, limit=limit)


@router.get('/tasks/{task_id}/assets/{asset_id}')
async def task_asset(task_id: int, asset_id: int, request: Request):
    return await reader(request).asset_detail(asset_id, task_id)


@router.get('/tasks/{task_id}/assets/{asset_id}/neighbors')
async def task_neighbors(task_id: int, asset_id: int, request: Request, direction: str = 'children', after_id: AfterID = 0, limit: PageSize = 100):
    return await reader(request).asset_neighbors(asset_id, task_id, direction=direction, after_id=after_id, limit=limit)


@router.get('/tasks/{task_id}/assets/{asset_id}/references')
async def task_asset_references(task_id: int, asset_id: int, request: Request, kind: str | None = None, after_id: AfterID = 0, limit: PageSize = 100):
    return await reader(request).asset_references(task_id, asset_id, kind=kind, after_id=after_id, limit=limit)


@router.get('/tasks/{task_id}/graph')
async def task_graph(task_id: int, request: Request, page: Annotated[dict, Depends(graph_page)], kind: str | None = None, state: str | None = None,
                     q: Annotated[str, Query(max_length=200)] = '', node_id: PositiveID | None = None):
    return await reader(request).exploration(task_id, kind=kind, state=state, q=q, node_id=node_id, **page)


@router.get('/tasks/{task_id}/nodes/{node_id}')
async def task_node(task_id: int, node_id: int, request: Request):
    return await reader(request).node_detail(task_id, node_id)


@router.get('/tasks/{task_id}/intents/{intent_id}/history')
async def task_history(task_id: int, intent_id: int, request: Request, after_id: AfterID = 0, limit: Annotated[int, Query(ge=1, le=100)] = 100):
    return await reader(request).history(task_id, intent_id, after_id=after_id, limit=limit)


@router.get('/tasks/{task_id}/history')
async def all_task_history(task_id: int, request: Request, after_id: AfterID = 0, limit: Annotated[int, Query(ge=1, le=100)] = 100):
    return await reader(request).history(task_id, after_id=after_id, limit=limit)
