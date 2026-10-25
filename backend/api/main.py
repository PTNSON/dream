"""Dream Dashboard API — read-only HTTP layer over the Store, for the frontend.

Lives inside backend/ so it reuses the `dream` package directly (Store, graph_overview,
create_pool) — no duplicated query/coverage logic.

Run (from /app, i.e. the backend image root):
    python -m api.main                     # serves on 0.0.0.0:8000 (DREAM_API_PORT)
    uvicorn api.main:app --port 8000

Endpoints (all read-only):
    GET /api/health                 -> {"ok": true}
    GET /api/tasks                  -> [{id, goal, status, rounds, findings, created_at}]
    GET /api/dashboard?task=<id>    -> Dashboard (see frontend/src/lib/types.ts)
"""
from __future__ import annotations

import os
import re
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from dream.config import CONFIG
from dream.storage import Store, create_pool

_SEVERITIES = {"critical", "high", "medium", "low"}
_URL_RE = re.compile(r"https?://[^\s,\"']+")

_pool = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _pool
    _pool = await create_pool(CONFIG.pg_dsn)  # reuses dream's pool (applies schema.sql)
    try:
        yield
    finally:
        await _pool.close()
        _pool = None


app = FastAPI(title="Dream Dashboard API", lifespan=lifespan)

# Dev-friendly CORS: the dashboard runs on a different origin (localhost:8386).
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["GET"], allow_headers=["*"]
)


def _target_from_goal(goal: str) -> str | None:
    m = _URL_RE.search(goal or "")
    return m.group(0).rstrip(".") if m else None


@app.get("/api/health")
async def health() -> dict:
    return {"ok": True}


@app.get("/api/tasks")
async def tasks() -> list[dict]:
    async with _pool.acquire() as con:
        rows = await con.fetch(
            "SELECT e.id, e.goal, e.status, e.round_no, e.created_at, "
            "  (SELECT count(*) FROM exploration_nodes n "
            "   WHERE n.exploration_id=e.id AND n.kind='finding') AS findings "
            "FROM explorations e ORDER BY e.id DESC"
        )
    return [
        {
            "id": r["id"],
            "goal": r["goal"],
            "status": r["status"],
            "rounds": r["round_no"],
            "findings": r["findings"],
            "created_at": str(r["created_at"]),
        }
        for r in rows
    ]


@app.get("/api/dashboard")
async def dashboard(task: int | None = None) -> dict:
    async with _pool.acquire() as con:
        if task is None:
            task = await con.fetchval("SELECT id FROM explorations ORDER BY id DESC LIMIT 1")
            if task is None:
                raise HTTPException(status_code=404, detail="no tasks yet")
        trow = await con.fetchrow(
            "SELECT id, goal, status, round_no FROM explorations WHERE id=$1", task
        )
        if trow is None:
            raise HTTPException(status_code=404, detail=f"task {task} not found")
        frows = await con.fetch(
            "SELECT id, payload, created_at FROM exploration_nodes "
            "WHERE exploration_id=$1 AND kind='finding' ORDER BY id DESC",
            task,
        )
        facts_n = await con.fetchval(
            "SELECT count(*) FROM exploration_nodes WHERE exploration_id=$1 AND kind='fact'",
            task,
        )

    # Reuse the engine's own overview for coverage / asset count / running workers.
    overview = await Store(_pool, task).graph_overview()
    goal_target = _target_from_goal(trow["goal"])

    by_sev = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    findings = []
    for r in frows:
        p = r["payload"] or {}
        sev = str(p.get("severity", "")).strip().lower()
        if sev not in _SEVERITIES:
            sev = "low"  # bucket anything unlabelled so counts stay consistent
        by_sev[sev] += 1
        findings.append(
            {
                "id": r["id"],
                "title": p.get("title") or "(untitled)",
                "severity": sev,
                "detail": p.get("detail") or "",
                "target": goal_target,
                "created_at": str(r["created_at"]),
            }
        )

    return {
        "task": {
            "id": trow["id"],
            "goal": trow["goal"],
            "status": trow["status"],
            "rounds": trow["round_no"],
        },
        "stats": {
            "findings_total": len(findings),
            "by_severity": by_sev,
            "facts": facts_n,
            "assets": overview.get("assets_total", 0),
            "coverage": overview.get("coverage", {"in_scope": 0, "tested": 0, "pct": 0.0}),
            "workers_running": len(overview.get("running_intents", [])),
            "workers_total": CONFIG.workers,
        },
        "findings": findings,
    }


def main() -> None:
    import uvicorn

    port = int(os.environ.get("DREAM_API_PORT", "8000"))
    uvicorn.run(app, host="0.0.0.0", port=port, log_level="info")


if __name__ == "__main__":
    main()
