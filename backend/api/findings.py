"""Authenticated cross-task Findings pages."""
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request

from dream.findings_read import FindingFilters, FindingsRead
from .graphs import PositiveID, no_store
from .registry import authenticated

router = APIRouter(prefix='/api/findings', dependencies=[Depends(authenticated), Depends(no_store)])
Page = Annotated[int, Query(ge=1, le=1000000)]
Limit = Annotated[int, Query(ge=1, le=100)]
FindingID = Annotated[int, Path(gt=0, le=9223372036854775807)]
Severity = Literal['critical', 'high', 'medium', 'low', 'info', 'unrated']


def filters(q: Annotated[str, Query(max_length=200)] = '', severity: Severity | None = None,
            state: Literal['confirmed', 'dismissed'] | None = None,
            category: Annotated[str | None, Query(max_length=200)] = None,
            task_id: PositiveID | None = None, asset_id: PositiveID | None = None, unlinked: bool = False):
    if '\x00' in q or (category is not None and '\x00' in category):
        raise HTTPException(422, 'Finding filters cannot contain NUL characters')
    return FindingFilters(q.strip(), severity, state, category, task_id, asset_id, unlinked)


def reader(request: Request):
    return FindingsRead(request.app.state.pool)


Filtered = Annotated[FindingFilters, Depends(filters)]


@router.get('')
async def findings(request: Request, where: Filtered, page: Page = 1, limit: Limit = 20,
                   order: Literal['severity', 'latest'] = 'severity'):
    return await reader(request).rows(where, page=page, limit=limit, order=order)


@router.get('/meta')
async def metadata(request: Request):
    return await reader(request).metadata()


@router.get('/groups')
async def groups(request: Request, where: Filtered, page: Page = 1, limit: Limit = 10):
    return await reader(request).groups(where, page=page, limit=limit)


@router.get('/asset-tree')
async def asset_tree(request: Request, where: Filtered):
    return await reader(request).asset_tree(where)


@router.get('/export')
async def export_findings(request: Request, where: Filtered, order: Literal['severity', 'latest'] = 'severity'):
    result = await reader(request).rows(where, limit=5000, order=order, export=True)
    if result['has_more']:
        raise HTTPException(413, 'Narrow the filters to export up to 5,000 findings at a time.')
    return result


@router.get('/{finding_id}')
async def finding(request: Request, finding_id: FindingID):
    return await reader(request).detail(finding_id)
