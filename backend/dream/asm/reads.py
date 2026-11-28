"""Operator reads/actions for the Attack Surface page. Global (not scoped to one campaign);
IDs are returned as strings so JavaScript never rounds a bigint."""
from __future__ import annotations

from ..graph_reader import GraphNotFound
from ..storage.base import literal_contains, validate_id

HIGH_RISK = 70  # exposure_score at or above this counts as a high-risk surface
OPERATOR_STATUSES = ("ignored", "untested")
_ID_KEYS = ("id", "target_id", "exploration_id", "snapshot_id", "previous_snapshot_id")
_EXPOSURE_FILTERS = ("test_status", "asset_type")
# "All tasks" view: one row per endpoint. The representative row is the manual-scan row when there is
# one (else the newest campaign's); status is the furthest any campaign got (an operator ignore on the
# representative wins) and findings are summed over campaign rows only (manual rows only mirror them).
_MERGED = """(
  SELECT r.id, r.target_id, r.exploration_id, r.snapshot_id, r.identifier, r.method, r.asset_type, r.params,
         r.tech_stack, r.auth_required, r.exposure_score, r.risk_factors, r.source, r.hygiene, r.signals,
         r.created_at, r.updated_at, a.task_ids, a.findings_count,
         CASE WHEN r.test_status='ignored' THEN 'ignored'
              ELSE (ARRAY['untested','tested','queued','testing','exploited'])[a.progress] END AS test_status
  FROM (SELECT DISTINCT ON (identifier, method) * FROM asm_exposures WHERE target_id=$1
        ORDER BY identifier, method, (exploration_id IS NULL) DESC, id DESC) r
  JOIN (SELECT identifier, method,
               COALESCE(array_agg(DISTINCT exploration_id) FILTER (WHERE exploration_id IS NOT NULL), '{}') AS task_ids,
               COALESCE(sum(findings_count) FILTER (WHERE exploration_id IS NOT NULL), 0)::int AS findings_count,
               max(CASE test_status WHEN 'exploited' THEN 5 WHEN 'testing' THEN 4 WHEN 'queued' THEN 3
                                    WHEN 'tested' THEN 2 ELSE 1 END) AS progress
        FROM asm_exposures WHERE target_id=$1 GROUP BY identifier, method) a
    ON a.identifier=r.identifier AND a.method=r.method)"""


def _out(row) -> dict:
    record = dict(row)
    for key in _ID_KEYS:
        if record.get(key) is not None:
            record[key] = str(record[key])
    if "task_ids" in record:
        record["task_ids"] = sorted((str(i) for i in record["task_ids"] or ()), key=int)
    return record


class AsmReader:
    def __init__(self, pool):
        self.pool = pool

    async def targets(self) -> list[dict]:
        async with self.pool.acquire() as con:
            rows = await con.fetch(f"""
                SELECT t.*,
                  (SELECT count(*) FROM asm_exposures x WHERE x.target_id=t.id) AS exposures,
                  (SELECT count(*) FROM asm_exposures x WHERE x.target_id=t.id AND x.exposure_score>={HIGH_RISK}) AS high_risk,
                  (SELECT count(*) FROM explorations e WHERE e.asm_target_id=t.id) AS campaigns,
                  (SELECT row_to_json(s) FROM (SELECT id::text, status, profile, finished_at FROM asm_snapshots
                     WHERE target_id=t.id ORDER BY id DESC LIMIT 1) s) AS last_snapshot
                FROM asm_targets t ORDER BY t.updated_at DESC, t.id DESC""")
        return [_out(r) for r in rows]

    async def target(self, target_id: int) -> dict:
        validate_id(target_id, "target_id")
        async with self.pool.acquire() as con:
            row = await con.fetchrow("SELECT * FROM asm_targets WHERE id=$1", target_id)
        if row is None:
            raise GraphNotFound("target not found")
        return _out(row)

    async def summary(self, target_id: int) -> dict:
        """The four KPIs. An endpoint seen by several campaigns counts once; findings are counted on
        campaign rows only (the manual-scan row mirrors them, see dream_asm_mirror_status)."""
        await self.target(target_id)
        async with self.pool.acquire() as con:
            row = await con.fetchrow(f"""
                SELECT count(DISTINCT (identifier, method)) FILTER (WHERE test_status<>'ignored') AS exposed,
                  count(DISTINCT (identifier, method)) FILTER (WHERE test_status<>'ignored'
                                                               AND exposure_score>={HIGH_RISK}) AS high_risk,
                  count(DISTINCT (identifier, method)) FILTER (WHERE test_status='exploited') AS exploited,
                  COALESCE(sum(findings_count) FILTER (WHERE exploration_id IS NOT NULL), 0) AS findings_linked
                FROM asm_exposures WHERE target_id=$1""", target_id)
            new_drifts = await con.fetchval(
                "SELECT count(*) FROM asm_drifts WHERE target_id=$1 AND change='added' AND snapshot_id="
                "(SELECT max(id) FROM asm_snapshots WHERE target_id=$1 AND status IN ('completed','partial'))",
                target_id)
        return {"exposed_endpoints": row["exposed"], "high_risk": row["high_risk"], "exploited": row["exploited"],
                "findings_linked": row["findings_linked"], "new_drifts": new_drifts, "high_risk_threshold": HIGH_RISK}

    async def exposures(self, target_id: int, *, task_id: int | None = None, test_status: str | None = None,
                        asset_type: str | None = None, min_score: int = 0, tech: str | None = None,
                        q: str = "", limit: int = 100, offset: int = 0, has_signal: bool = False) -> dict:
        validate_id(target_id, "target_id")
        if task_id is not None:
            validate_id(task_id, "task_id")
        where, args = ["x.target_id=$1", "x.exposure_score >= $2"], [target_id, min_score]

        def add(clause, value):
            args.append(value)
            where.append(clause.format(n=len(args)))
        if task_id is not None:
            add("x.exploration_id=${n}", task_id)
        if test_status:
            add("x.test_status=${n}", test_status)
        if asset_type:
            add("x.asset_type=${n}", asset_type)
        if tech:
            add("x.tech_stack ? ${n}", tech)
        if q:
            add("x.identifier ILIKE ${n}", literal_contains(q))
        if has_signal:
            where.append("x.signals <> '[]'::jsonb")
        sql_where = " AND ".join(where)
        # One task: its own rows. All tasks: one merged row per endpoint.
        source = ("(SELECT *, ARRAY[exploration_id] AS task_ids FROM asm_exposures)" if task_id is not None
                  else _MERGED)
        async with self.pool.acquire() as con:
            total = await con.fetchval(f"SELECT count(*) FROM {source} x WHERE {sql_where}", *args)
            rows = await con.fetch(
                f"SELECT x.*, e.goal AS campaign_goal FROM {source} x "
                f"LEFT JOIN explorations e ON e.id=x.exploration_id WHERE {sql_where} "
                f"ORDER BY x.exposure_score DESC, x.id LIMIT ${len(args) + 1} OFFSET ${len(args) + 2}",
                *args, limit, offset)
            techs = [r["t"] for r in await con.fetch(
                "SELECT DISTINCT jsonb_array_elements_text(tech_stack) AS t FROM asm_exposures "
                "WHERE target_id=$1 ORDER BY 1", target_id)]
            tasks = [
                {"id": str(r["id"]), "goal": r["goal"] or ""}
                for r in await con.fetch(
                    "SELECT DISTINCT e.id, e.goal FROM asm_exposures x "
                    "JOIN explorations e ON e.id=x.exploration_id "
                    "WHERE x.target_id=$1 ORDER BY e.id DESC",
                    target_id,
                )
            ]
        return {"exposures": [_out(r) for r in rows], "total": total, "tech": techs, "tasks": tasks}

    async def snapshots(self, target_id: int, limit: int = 20) -> list[dict]:
        await self.target(target_id)
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT id, target_id, exploration_id, profile, status, error, started_at, finished_at, "
                "jsonb_array_length(surface) AS surface_size, "
                "(SELECT count(*) FROM asm_drifts d WHERE d.snapshot_id=s.id) AS drifts "
                "FROM asm_snapshots s WHERE target_id=$1 ORDER BY id DESC LIMIT $2", target_id, limit)
        return [_out(r) for r in rows]

    async def drifts(self, target_id: int, snapshot_id: int | None = None) -> list[dict]:
        await self.target(target_id)
        if snapshot_id is not None:
            validate_id(snapshot_id, "snapshot_id")
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT * FROM asm_drifts WHERE target_id=$1 AND snapshot_id = COALESCE($2::bigint, "
                "(SELECT max(snapshot_id) FROM asm_drifts WHERE target_id=$1)) ORDER BY change, identifier, method",
                target_id, snapshot_id)
        return [_out(r) for r in rows]

    async def set_status(self, exposure_id: int, status: str) -> dict:
        """Operator override: ignore an exposure (planner skips it) or put it back to untested."""
        validate_id(exposure_id, "exposure_id")
        if status not in OPERATOR_STATUSES:
            raise ValueError(f"operators may set test_status to {' or '.join(OPERATOR_STATUSES)}")
        async with self.pool.acquire() as con:
            row = await con.fetchrow(
                "UPDATE asm_exposures SET test_status=$2, updated_at=now() WHERE id=$1 RETURNING *",
                exposure_id, status)
        if row is None:
            raise GraphNotFound("exposure not found")
        return _out(row)

    async def delete_target(self, target_id: int) -> None:
        """Refused while campaigns use the target: revoke its scope instead, so history survives."""
        validate_id(target_id, "target_id")
        async with self.pool.acquire() as con, con.transaction():
            if await con.fetchval("SELECT NOT EXISTS(SELECT 1 FROM asm_targets WHERE id=$1 FOR UPDATE)", target_id):
                raise GraphNotFound("target not found")
            if await con.fetchval("SELECT EXISTS(SELECT 1 FROM explorations WHERE asm_target_id=$1)", target_id):
                raise ValueError("target is used by campaigns; revoke its scope instead of deleting it")
            await con.execute("DELETE FROM asm_targets WHERE id=$1", target_id)
