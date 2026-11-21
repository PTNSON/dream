"""Authenticated traffic browsing, exact-byte downloads, portable HAR export and manual resend."""
import json
import os
import tempfile
from pathlib import Path
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr

from .registry import authenticated, _TranscriptFile
from .graphs import no_store, AfterID, PageSize
from dream.application_reads import ApplicationReads
from dream.config import CONFIG
from dream.execution import require_actions
from dream.graph_reader import GraphNotFound, _ConnectionPool
from dream.proxy import proxy_httpx
from dream.recovery import verify_owner
from dream.registry import Input
from dream.scope import origin
from dream.storage import Store
from dream.traffic import raw_head, har_entry, validate_range, traffic_filter

router = APIRouter(prefix='/api', dependencies=[Depends(authenticated), Depends(no_store)])

_RESEND_HEAD = 40000


class DeleteHosts(Input):
    hosts: list[str] = Field(min_length=1, max_length=100)


class TrafficRefIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    traffic_id: StrictInt
    role: Literal['baseline', 'proof', 'verification', 'supporting'] = 'supporting'
    note: StrictStr = ''


class TraceRefIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    activity_id: StrictInt
    role: Literal['baseline', 'proof', 'verification', 'supporting'] = 'supporting'
    note: StrictStr = ''


class BindEvidence(Input):
    traffic_refs: list[TrafficRefIn] | None = None
    trace_refs: list[TraceRefIn] | None = None
    expected_version: int | None = Field(default=None, ge=0)


@router.get('/traffic')
async def page(request: Request, after_id: AfterID = 0, limit: PageSize = 100, q: str = '', host: str = '',
               contains: str = '', body_contains: str = '', method: str | None = None, status: str | None = None,
               resp_min: int | None = None, resp_max: int | None = None,
               page: int | None = None, sort: str = 'id', order: str = 'asc'):
    return await ApplicationReads(request.app.state.pool).traffic(after_id=after_id,limit=limit,q=q,host=host,
        contains=contains,body_contains=body_contains,method=method,status=status,resp_min=resp_min,
        resp_max=resp_max,page=page,sort=sort,order=order)


async def task_exists(pool, task_id):
    async with pool.acquire() as con:
        if not await con.fetchval('SELECT EXISTS(SELECT 1 FROM explorations WHERE id=$1 AND NOT conversation_only)', task_id):
            raise GraphNotFound('task not found')


@router.get('/traffic/hosts')
async def hosts(request: Request, task_id: int | None = None):
    if task_id is not None:
        await task_exists(request.app.state.pool,task_id)
    return {'hosts': await Store(request.app.state.pool,task_id).traffic_hosts()}


@router.delete('/traffic/hosts')
async def remove_hosts(body: DeleteHosts, request: Request, task_id: int | None = None):
    if task_id is not None:
        await task_exists(request.app.state.pool,task_id)
    return await Store(request.app.state.pool,task_id).delete_traffic_hosts(body.hosts)


@router.get('/tasks/{task_id}/traffic/{evidence_id}/body')
async def body(task_id: int, evidence_id: int, request: Request, side: str = 'response',
               offset: int = 0, length: int = 8192, download: bool = False, raw: bool = False):
    validate_range(side,offset,length)
    store = Store(request.app.state.pool,task_id)
    row = await store.get_evidence(evidence_id)
    if row is None:
        raise GraphNotFound('traffic not found in this task')
    if download:
        data = await store.traffic_body_bytes(evidence_id,side)
        if raw:
            data = raw_head(row,side) + data
        suffix = 'http' if raw else 'bin'
        return Response(data,media_type='application/octet-stream',headers={
            'Content-Disposition': f'attachment; filename="traffic-{evidence_id}-{side}.{suffix}"',
            'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})
    sha = (row.get(side) or {}).get('capture',{}).get('sha256')
    if sha:
        return await store.traffic_blob(sha,offset,length)
    from dream.traffic import range_result
    data = await store.traffic_body_bytes(evidence_id,side)
    return range_result(data[offset:offset+length],len(data),offset)


@router.get('/tasks/{task_id}/findings/{finding_id}/evidence/{binding_id}/body')
async def snapshot_body(task_id: int, finding_id: int, binding_id: int, request: Request,
                        side: str = 'response', offset: int = 0, length: int = 8192):
    validate_range(side,offset,length)
    store = Store(request.app.state.pool,task_id)
    saved = await store.get_finding_evidence(finding_id,binding_id)
    content = saved['bindings'][0]['content']
    sha = (content.get(side) or {}).get('capture',{}).get('sha256')
    if not sha:
        from dream.traffic import range_result
        data = str((content.get(side) or {}).get('body') or '').encode()
        return range_result(data[offset:offset+length],len(data),offset)
    return await store.traffic_blob(sha,offset,length)


@router.post('/tasks/{task_id}/findings/{finding_id}/evidence')
async def bind_evidence(task_id: int, finding_id: int, request: Request, body: BindEvidence):
    """Bind stored traffic/activity records to a finding (roles: baseline/proof/verification/supporting)."""
    return await Store(request.app.state.pool,task_id).bind_finding_evidence(finding_id,
        [ref.model_dump() for ref in body.traffic_refs] if body.traffic_refs is not None else None,
        [ref.model_dump() for ref in body.trace_refs] if body.trace_refs is not None else None,
        expected_version=body.expected_version)


@router.delete('/tasks/{task_id}/findings/{finding_id}/evidence/{binding_id}')
async def unbind_evidence(task_id: int, finding_id: int, binding_id: int, request: Request):
    return await Store(request.app.state.pool,task_id).unbind_finding_evidence(finding_id,binding_id)


class ResendInput(Input):
    method: StrictStr = Field(pattern=r'^[A-Za-z]{1,32}$')
    url: StrictStr = Field(min_length=8, max_length=8000)
    headers: list[Annotated[list[StrictStr], Field(min_length=2, max_length=2)]] = Field(
        default_factory=list, max_length=200)
    body: StrictStr = Field(default='', max_length=200000)


@router.post('/tasks/{task_id}/traffic/resend')
async def resend(task_id: int, request: Request, body: ResendInput):
    """Send an edited request through Dream's own request path (scope-checked, recorded as traffic).

    Same send loop as the agent's http_request tool: every hop must stay inside the task scope,
    and the exchange is persisted as evidence so it shows up in the traffic table.
    """
    await task_exists(request.app.state.pool, task_id)
    store = Store(request.app.state.pool, task_id)
    require_actions()
    policy = await store.scope_policy()
    if not policy.allows_url(body.url):
        raise ValueError(f"URL '{body.url}' is outside the registered task scope (or the scope is empty).")
    purl, ca = proxy_httpx()
    client_kw = {"follow_redirects": False, "timeout": 20, "trust_env": False}
    if purl:
        client_kw["proxy"] = purl
        client_kw["verify"] = ca
    evidence_id = None
    try:
        async with httpx.AsyncClient(**client_kw) as client:
            req = client.build_request(body.method.upper(), body.url,
                                       headers=[tuple(pair) for pair in body.headers],
                                       content=body.body or None)
            for hop in range(21):
                if req.url.scheme not in ('http', 'https'):
                    raise ValueError("Only http/https requests can be resent.")
                if not policy.allows_url(str(req.url)):
                    raise ValueError(f"URL '{req.url}' is outside the registered task scope (or the scope is empty).")
                if origin(f"{req.url.scheme}://{req.headers['host']}") != origin(str(req.url)):
                    raise ValueError("Host header must match the request URL authority.")
                await verify_owner()
                require_actions()
                resp = await client.send(req, follow_redirects=False)
                if CONFIG.evidence_enabled and not purl:
                    evidence_id = await store.record_evidence(
                        method=req.method, url=str(req.url), status=resp.status_code,
                        request={"method": req.method, "url": str(req.url), "headers": dict(req.headers),
                                 "header_pairs": list(req.headers.multi_items()),
                                 "body": req.content.decode("utf-8", errors="replace")},
                        response={"status": resp.status_code, "headers": dict(resp.headers),
                                  "body_representation": "decoded",
                                  "header_pairs": list(resp.headers.multi_items()),
                                  "body": resp.text},
                        request_body=req.content, response_body=resp.content)
                if resp.next_request is None:
                    break
                req = resp.next_request
            else:
                raise ValueError("redirect limit exceeded (20)")
    except ValueError:
        raise
    except Exception as e:  # noqa: BLE001
        raise ValueError(str(e)) from e
    full = resp.text
    return {"evidence_id": evidence_id, "url": str(resp.url), "status": resp.status_code,
            "headers": dict(resp.headers), "body": full[:_RESEND_HEAD], "body_length": len(resp.content)}


@router.get('/traffic/export')
async def export(request: Request, task_id: int | None = None, host: str = '', q: str = '',
                 contains: str = '', body_contains: str = '', method: str | None = None,
                 status: str | None = None, resp_min: int | None = None, resp_max: int | None = None):
    """Spool under a consistent DB snapshot before sending headers to slow clients."""
    fd, name = tempfile.mkstemp(prefix='dream-traffic-',suffix='.har')
    os.close(fd)
    try:
        reader = ApplicationReads(request.app.state.pool)
        async with reader._snapshot(task_id) as con:
            store = Store(_ConnectionPool(con),task_id)
            where,args = traffic_filter(task_id,host=host,q=q,contains=contains,
                body_contains=body_contains,method=method,status=status,resp_min=resp_min,resp_max=resp_max)
            with open(name,'w',encoding='utf-8') as output:
                output.write('{"log":{"version":"1.2","creator":{"name":"Dream","version":"1"},"entries":[')
                first = True
                async for row in con.cursor('SELECT * FROM evidence WHERE ' + where + ' ORDER BY id',*args,prefetch=20):
                    flow = dict(row)
                    req = await store.traffic_body_bytes(flow['id'],'request',con=con)
                    resp = await store.traffic_body_bytes(flow['id'],'response',con=con)
                    if not first:
                        output.write(',')
                    json.dump(har_entry(flow,req,resp),output,ensure_ascii=False)
                    first = False
                output.write(']}}')
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise
    return _TranscriptFile(name,media_type='application/json',filename='dream-traffic.har',
                           headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})
