"""Authenticated Web Attack Surface (ASM) API: targets, manual scans, exposures, snapshots, drifts."""
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import Field

from .graphs import no_store
from .registry import authenticated
from dream.asm.profiles import list_profiles, load_profile
from dream.asm.reads import AsmReader
from dream.asm.schedule import INTERVAL_RANGE, start_manual_scan
from dream.registry import Input
from dream.scope import origin
from dream.storage import Store

router = APIRouter(prefix='/api/asm', dependencies=[Depends(authenticated), Depends(no_store)])


class ScopeRuleInput(Input):
    kind: str = Field(min_length=1, max_length=40)
    value: str = Field(min_length=1, max_length=2000)


class TargetCreate(Input):
    name: str = Field(min_length=1, max_length=200)
    base_url: str = Field(min_length=1, max_length=2000)
    scope_rules: list[ScopeRuleInput] | None = Field(default=None, max_length=100)
    profile: str = 'quick-web-surface'


class TargetUpdate(Input):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    scope_rules: list[ScopeRuleInput] | None = Field(default=None, max_length=100)  # [] revokes
    profile: str | None = None
    scan_interval_minutes: int | None = Field(default=None, ge=0, le=INTERVAL_RANGE[1])  # 0 = off


class ScanRequest(Input):
    profile: str | None = None


class ExposureStatus(Input):
    test_status: Literal['ignored', 'untested']  # = OPERATOR_STATUSES


def reader(request: Request) -> AsmReader:
    return AsmReader(request.app.state.pool)


def _rules(items):
    return None if items is None else [item.model_dump() for item in items]


@router.get('/profiles')
async def profiles():
    return [{'key': p.key, 'name': p.name, 'description': p.description, 'max_requests': p.max_requests,
             'probe_discovered': p.probe_discovered, 'probes': len(p.probes)} for p in list_profiles()]


@router.get('/targets')
async def targets(request: Request):
    return await reader(request).targets()


@router.post('/targets', status_code=201)
async def create_target(body: TargetCreate, request: Request):
    load_profile(body.profile)
    base = origin(body.base_url)
    async with request.app.state.pool.acquire() as con:
        if await con.fetchval('SELECT EXISTS(SELECT 1 FROM asm_targets WHERE base_url=$1)', base):
            raise ValueError(f'a target for {base} already exists; edit it instead')
    target_id = await Store(request.app.state.pool, None).upsert_asm_target(
        body.name, base, _rules(body.scope_rules), body.profile)
    return await reader(request).target(target_id)


@router.get('/targets/{target_id}')
async def target(target_id: int, request: Request):
    return await reader(request).target(target_id)


@router.put('/targets/{target_id}')
async def update_target(target_id: int, body: TargetUpdate, request: Request):
    await reader(request).target(target_id)
    if body.profile is not None:
        load_profile(body.profile)
    if body.scope_rules is not None:
        await Store(request.app.state.pool, None).set_asm_target_scope(target_id, _rules(body.scope_rules))
    if body.name is not None or body.profile is not None:
        async with request.app.state.pool.acquire() as con:
            await con.execute('UPDATE asm_targets SET name=COALESCE($2,name), profile=COALESCE($3,profile), '
                              'updated_at=now() WHERE id=$1', target_id, body.name, body.profile)
    if body.scan_interval_minutes is not None:
        minutes = body.scan_interval_minutes or None
        if minutes is not None and minutes < INTERVAL_RANGE[0]:
            raise ValueError(f'scan_interval_minutes must be 0 (off) or between {INTERVAL_RANGE[0]} and {INTERVAL_RANGE[1]}')
        async with request.app.state.pool.acquire() as con:
            await con.execute('UPDATE asm_targets SET scan_interval_minutes=$2, next_scan_at=CASE WHEN $2::int IS NULL '
                              'THEN NULL ELSE now() + make_interval(mins => $2::int) END, updated_at=now() WHERE id=$1',
                              target_id, minutes)
    return await reader(request).target(target_id)


@router.delete('/targets/{target_id}')
async def delete_target(target_id: int, request: Request):
    await reader(request).delete_target(target_id)
    return {'deleted': str(target_id)}  # JSON, not 204: the UI proxy always parses a body


@router.get('/targets/{target_id}/summary')
async def summary(target_id: int, request: Request):
    return await reader(request).summary(target_id)


@router.get('/targets/{target_id}/snapshots')
async def snapshots(target_id: int, request: Request, limit: int = Query(20, ge=1, le=100)):
    return await reader(request).snapshots(target_id, limit)


@router.get('/targets/{target_id}/drifts')
async def drifts(target_id: int, request: Request, snapshot_id: int | None = Query(None, gt=0)):
    return await reader(request).drifts(target_id, snapshot_id)


@router.post('/targets/{target_id}/scans', status_code=202)
async def scan(target_id: int, request: Request, body: ScanRequest | None = None):
    """Start a manual scan in the background; poll /snapshots for its outcome."""
    record = await reader(request).target(target_id)
    running = getattr(request.app.state, 'asm_scans', None)
    if running is None:
        running = request.app.state.asm_scans = {}
    return start_manual_scan(request.app.state.pool, running, {**record, 'id': target_id},
                             body.profile if body else None)


@router.get('/exposures')
async def exposures(request: Request, target_id: int = Query(..., gt=0), task_id: int | None = Query(None, gt=0),
                    test_status: str | None = Query(None, max_length=20), asset_type: str | None = Query(None, max_length=20),
                    min_score: int = Query(0, ge=0, le=100), tech: str | None = Query(None, max_length=100),
                    q: str = Query('', max_length=200), limit: int = Query(100, ge=1, le=500),
                    offset: int = Query(0, ge=0, le=100000), has_signal: bool = Query(False)):
    return await reader(request).exposures(target_id, task_id=task_id, test_status=test_status,
                                           asset_type=asset_type, min_score=min_score, tech=tech, q=q,
                                           limit=limit, offset=offset, has_signal=has_signal)


@router.patch('/exposures/{exposure_id}')
async def set_exposure_status(exposure_id: int, body: ExposureStatus, request: Request):
    return await reader(request).set_status(exposure_id, body.test_status)
