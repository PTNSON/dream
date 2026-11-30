"""Dream dashboard and authenticated agent management/conversation API.

Lives inside backend/ so it reuses the `dream` package directly (create_pool and the
storage layer) — no duplicated query/coverage logic.

Run (from /app, i.e. the backend image root):
    python -m api.main                     # serves on 0.0.0.0:8000 (DREAM_API_PORT)
    uvicorn api.main:app --port 8000

Health endpoint:
    GET /api/health                 -> {"ok": true, "services": {...}}

Agent/profile/prompt/binding/MCP/trigger/conversation routes live in api.registry.
They require DREAM_API_TOKEN. Task creation/admission routes live in api.tasks;
Pause/Resume/Stop use durable DB commands. api.graphs exposes authenticated global/task
graphs, details and history. api.data, api.events and api.operations provide complete
read/export, durable SSE and manual Reporter/Retester job endpoints. UI and additional
Weaver-specific orchestration modes are separate work.
"""
from __future__ import annotations

import os
import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from dream.config import CONFIG
from dream.storage import create_pool

_pool = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _pool
    _pool = await create_pool(CONFIG.pg_dsn)  # reuses dream's pool (applies schema.sql)
    app.state.pool = _pool
    async with _pool.acquire() as con:
        await con.execute('INSERT INTO execution_limits(singleton,tasks,operations) VALUES(true,$1,$2) ON CONFLICT(singleton) DO UPDATE SET tasks=$1,operations=$2',CONFIG.max_tasks,CONFIG.max_operations)
    app.state.agent_runs = set()
    from dream.registry_jobs import service
    scheduler = asyncio.create_task(service(_pool)) if os.environ.get('DREAM_API_TOKEN') else None
    from dream.task_manager import service as task_service
    manager = asyncio.create_task(task_service(_pool, max_tasks=CONFIG.max_tasks)) if os.environ.get('DREAM_API_TOKEN') else None
    from dream.operation_jobs import service as operation_service
    operations = asyncio.create_task(operation_service(_pool)) if os.environ.get('DREAM_API_TOKEN') else None
    from dream.task_chat import service as chat_service
    app.state.chat_service_status = {'state':'starting' if os.environ.get('DREAM_API_TOKEN') else 'disabled'}
    chats = asyncio.create_task(chat_service(_pool, status=app.state.chat_service_status)) if os.environ.get('DREAM_API_TOKEN') else None
    app.state.chat_service = chats
    from dream.asm.schedule import service as asm_service
    app.state.asm_scans = {}
    asm_scans = asyncio.create_task(asm_service(_pool, app.state.asm_scans)) if os.environ.get('DREAM_API_TOKEN') else None
    app.state.background_services = {'tasks': manager, 'operations': operations, 'registry': scheduler,
                                      'asm_scheduler': asm_scans}
    try:
        yield
    finally:
        runs = [*app.state.agent_runs, *([scheduler] if scheduler else []), *([manager] if manager else []), *([operations] if operations else []), *([chats] if chats else []), *([asm_scans] if asm_scans else []), *[t for t in app.state.asm_scans.values() if not t.done()]]
        for run in runs:
            run.cancel()
        await asyncio.gather(*runs, return_exceptions=True)
        await _pool.close()
        _pool = None


app = FastAPI(title="Dream Dashboard API", lifespan=lifespan)
from .registry import router, conflict_handler
from dream.recovery import TaskBusy
import asyncpg
app.include_router(router)
from .tasks import router as task_router
app.include_router(task_router)
from .graphs import router as graph_router, not_found_handler
from dream.graph_reader import GraphNotFound
app.include_router(graph_router)
from .asm import router as asm_router
app.include_router(asm_router)
app.add_exception_handler(GraphNotFound, not_found_handler)
from .data import router as data_router
from .events import router as event_router
from .operations import router as operation_router
app.include_router(data_router)
from .traffic import router as traffic_router
app.include_router(traffic_router)
app.include_router(event_router)
app.include_router(operation_router)
from .task_chat import router as task_chat_router
app.include_router(task_chat_router)
from .interception import router as interception_router
app.include_router(interception_router)
from .governance import router as governance_router
app.include_router(governance_router)
from .findings import router as findings_router
app.include_router(findings_router)
app.add_exception_handler(ValueError, conflict_handler)
app.add_exception_handler(TaskBusy, conflict_handler)
app.add_exception_handler(asyncpg.PostgresError, conflict_handler)

# Dev-friendly CORS: the dashboard runs on a different origin (localhost:8386).
app.add_middleware(
    CORSMiddleware, allow_origins=["http://localhost:8386", "http://127.0.0.1:8386"],
    allow_methods=["GET","POST","PUT","PATCH","DELETE"], allow_headers=["Authorization","Content-Type","Last-Event-ID"]
)


@app.get("/api/health")
async def health(request: Request):
    status = getattr(request.app.state, 'chat_service_status', None)
    if status is None:
        return {'ok': True}
    state = status['state']
    runner = getattr(request.app.state, 'chat_service', None)
    if runner is not None and runner.done():
        state = 'stopped'
    services = {'mainagent': state}
    for name, task in getattr(request.app.state, 'background_services', {}).items():
        services[name] = 'disabled' if task is None else ('stopped' if task.done() else 'running')
    if hasattr(request.app.state, 'background_services'):
        try:
            async with asyncio.timeout(3):
                async with request.app.state.pool.acquire() as con:
                    await con.fetchval('SELECT 1')
            services['database'] = 'ready'
        except Exception:
            services['database'] = 'unavailable'
    ready = all(value in ('running', 'disabled', 'ready') for value in services.values())
    return JSONResponse({'ok':ready,'services':services},status_code=200 if ready else 503)


def main() -> None:
    import uvicorn

    port = int(os.environ.get("DREAM_API_PORT", "8000"))
    uvicorn.run(app, host="0.0.0.0", port=port, log_level="info", timeout_graceful_shutdown=30)


if __name__ == "__main__":
    main()
