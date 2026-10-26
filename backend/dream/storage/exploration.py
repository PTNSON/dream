"""ExplorationMixin — the per-task progress graph.

goal / intent / fact / finding nodes + spawns / derived_from / yields / proves edges,
plus the frontier (atomic claim), activity trace, and the shared planner todolist.
"""
from __future__ import annotations

import re
from typing import Optional
from urllib.parse import urlparse

from .base import scrub


def _asset_host(a: dict) -> str:
    """Extract the host of an asset (for scope matching), per asset type."""
    p = a.get("payload") or {}
    t = a.get("type")
    if t in ("root_domain", "subdomain"):
        return (p.get("domain") or a.get("key") or "").strip().lower()
    if t == "ip":
        return (p.get("ip") or a.get("key") or "").strip().lower()
    if t in ("service", "endpoint"):
        url = p.get("url") or ((a.get("key") or "").split("|")[0])
        return (urlparse(url if "://" in url else "http://" + url).hostname or "").lower()
    return ""


class ExplorationMixin:
    # ---- goals ------------------------------------------------------------

    async def add_goal(self, text: str, vulnclass: str = "") -> int:
        async with self.pool.acquire() as con:
            return await con.fetchval(
                "INSERT INTO exploration_nodes(exploration_id, kind, payload, state) "
                "VALUES($1,'goal',$2,'open') RETURNING id",
                self.exp_id, {"text": text, "vulnclass": vulnclass},
            )

    async def prove_goal(self, goal_id: int, evidence_id: Optional[int], reason: str) -> bool:
        async with self.pool.acquire() as con:
            res = await con.execute(
                "UPDATE exploration_nodes SET state='met', completed_at=now() "
                "WHERE id=$1 AND exploration_id=$2 AND kind='goal' AND state='open'",
                goal_id, self.exp_id,
            )
            if evidence_id:
                await self._add_edge(con, evidence_id, goal_id, "proves")
        return res.endswith("1")

    async def has_open_goal(self) -> bool:
        async with self.pool.acquire() as con:
            return await con.fetchval(
                "SELECT EXISTS(SELECT 1 FROM exploration_nodes "
                "WHERE exploration_id=$1 AND kind='goal' AND state='open')",
                self.exp_id,
            )

    # ---- intents (frontier) ----------------------------------------------

    async def add_intent(self, summary: str, asset_ids: Optional[list[int]] = None,
                         parent_ids: Optional[list[int]] = None, priority: int = 0) -> int:
        async with self.pool.acquire() as con:
            async with con.transaction():
                nid = await con.fetchval(
                    "INSERT INTO exploration_nodes(exploration_id, kind, payload, state, priority) "
                    "VALUES($1,'intent',$2,'open',$3) RETURNING id",
                    self.exp_id, {"summary": summary, "asset_ids": asset_ids or []}, priority,
                )
                for pid in parent_ids or []:
                    kind = await con.fetchval(
                        "SELECT kind FROM exploration_nodes WHERE id=$1 AND exploration_id=$2",
                        pid, self.exp_id,
                    )
                    if kind == "fact":
                        await self._add_edge(con, nid, pid, "derived_from")
                    elif kind in ("goal", "intent", "begin"):
                        await self._add_edge(con, pid, nid, "spawns")
                for aid in asset_ids or []:
                    await self._anchor(con, nid, aid)
        return nid

    async def frontier(self, limit: int = 20) -> list[dict]:
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT id, payload FROM exploration_nodes "
                "WHERE exploration_id=$1 AND kind='intent' AND state='open' "
                "ORDER BY priority DESC, id ASC LIMIT $2",
                self.exp_id, limit,
            )
        return [dict(r) for r in rows]

    async def claim_next(self, owner: str) -> Optional[dict]:
        """Atomically claim ONE open intent (open->running). Race-proof across workers."""
        async with self.pool.acquire() as con:
            row = await con.fetchrow(
                """UPDATE exploration_nodes SET state='running', owner=$2
                   WHERE id = (
                     SELECT id FROM exploration_nodes
                     WHERE exploration_id=$1 AND kind='intent' AND state='open'
                     ORDER BY priority DESC, id ASC
                     FOR UPDATE SKIP LOCKED LIMIT 1
                   )
                   RETURNING id, payload""",
                self.exp_id, owner,
            )
        return dict(row) if row else None

    async def cas_intent_state(self, intent_id: int, expected: str, new: str,
                               blocked_reason: str = "") -> bool:
        terminal = new in ("done", "blocked", "exhausted", "stopped")
        async with self.pool.acquire() as con:
            res = await con.execute(
                "UPDATE exploration_nodes SET state=$1, blocked_reason=$5, "
                "completed_at = CASE WHEN $6 THEN now() ELSE NULL END "
                "WHERE id=$2 AND exploration_id=$3 AND kind='intent' AND state=$4",
                new, intent_id, self.exp_id, expected, (blocked_reason or None), terminal,
            )
        return res.endswith("1")

    async def has_active_intent(self) -> bool:
        async with self.pool.acquire() as con:
            return await con.fetchval(
                "SELECT EXISTS(SELECT 1 FROM exploration_nodes "
                "WHERE exploration_id=$1 AND kind='intent' AND state IN ('open','running'))",
                self.exp_id,
            )

    # ---- facts / findings (worker write-back) -----------------------------

    async def record_fact(self, intent_id: int, summary: str, detail: str = "",
                          confidence: str = "observed", evidence: str = "") -> int:
        async with self.pool.acquire() as con:
            async with con.transaction():
                nid = await con.fetchval(
                    "INSERT INTO exploration_nodes(exploration_id, kind, payload, state) "
                    "VALUES($1,'fact',$2,'confirmed') RETURNING id",
                    self.exp_id,
                    scrub({"summary": summary, "detail": detail, "confidence": confidence, "evidence": evidence}),
                )
                if intent_id:
                    await self._add_edge(con, intent_id, nid, "yields")
        return nid

    async def report_finding(self, intent_id: int, title: str, detail: str = "",
                            severity: str = "", poc: str = "") -> int:
        async with self.pool.acquire() as con:
            async with con.transaction():
                nid = await con.fetchval(
                    "INSERT INTO exploration_nodes(exploration_id, kind, payload, state) "
                    "VALUES($1,'finding',$2,'confirmed') RETURNING id",
                    self.exp_id,
                    scrub({"title": title, "detail": detail, "severity": severity, "poc": poc}),
                )
                if intent_id:
                    await self._add_edge(con, intent_id, nid, "yields")
        return nid

    async def facts_yielded(self, intent_id: int) -> list[int]:
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT n.id FROM exploration_edges e "
                "JOIN exploration_nodes n ON n.id=e.dst_id "
                "WHERE e.exploration_id=$1 AND e.src_id=$2 AND e.rel='yields' AND n.kind='fact' "
                "ORDER BY n.id",
                self.exp_id, intent_id,
            )
        return [r["id"] for r in rows]

    async def node_detail(self, node_id: int) -> Optional[dict]:
        async with self.pool.acquire() as con:
            row = await con.fetchrow(
                "SELECT id, kind, state, payload FROM exploration_nodes "
                "WHERE id=$1 AND exploration_id=$2",
                node_id, self.exp_id,
            )
        return dict(row) if row else None

    async def list_facts(self, limit: int = 20) -> list[dict]:
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT id, payload FROM exploration_nodes "
                "WHERE exploration_id=$1 AND kind='fact' ORDER BY id DESC LIMIT $2",
                self.exp_id, limit,
            )
        return [dict(r) for r in rows]

    async def list_findings(self, limit: int = 20) -> list[dict]:
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT id, state, payload FROM exploration_nodes "
                "WHERE exploration_id=$1 AND kind='finding' ORDER BY id DESC LIMIT $2",
                self.exp_id, limit,
            )
        return [dict(r) for r in rows]

    # ---- activity trace (cross-worker information exchange) ---------------

    async def append_activity(self, worker: str, kind: str, summary: str,
                              detail: str = "", node_id: Optional[int] = None) -> None:
        async with self.pool.acquire() as con:
            await con.execute(
                "INSERT INTO activity(exploration_id, node_id, worker, kind, summary, detail) "
                "VALUES($1,$2,$3,$4,$5,$6)",
                self.exp_id, node_id, worker, kind, scrub(summary[:500]), scrub(detail),
            )

    async def search_worker_traces(self, query: str, exclude_intent: Optional[int] = None,
                                    limit: int = 10) -> list[dict]:
        like = f"%{re.escape(query)}%"
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT id, node_id, worker, summary FROM activity "
                "WHERE exploration_id=$1 AND ($2::bigint IS NULL OR node_id IS DISTINCT FROM $2) "
                "AND (summary ILIKE $3 OR detail ILIKE $3) ORDER BY id DESC LIMIT $4",
                self.exp_id, exclude_intent, like, limit,
            )
        return [dict(r) for r in rows]

    # ---- planner todolist (shared across wakes) ---------------------------

    async def write_todos(self, items: list[dict]) -> None:
        async with self.pool.acquire() as con:
            async with con.transaction():
                await con.execute("DELETE FROM planner_todos WHERE exploration_id=$1", self.exp_id)
                for i, it in enumerate(items):
                    await con.execute(
                        "INSERT INTO planner_todos(exploration_id, idx, content, status) "
                        "VALUES($1,$2,$3,$4)",
                        self.exp_id, i, it.get("content", ""), it.get("status", "pending"),
                    )

    async def read_todos(self) -> list[dict]:
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT content, status FROM planner_todos WHERE exploration_id=$1 ORDER BY idx",
                self.exp_id,
            )
        return [dict(r) for r in rows]

    # ---- overview (prefetched into planner/worker prompts) ----------------

    async def graph_overview(self) -> dict:
        async with self.pool.acquire() as con:
            goal = await con.fetchval("SELECT goal FROM explorations WHERE id=$1", self.exp_id)
            counts: dict = {}
            for r in await con.fetch(
                "SELECT kind, state, count(*) AS c FROM exploration_nodes "
                "WHERE exploration_id=$1 GROUP BY kind, state", self.exp_id):
                counts.setdefault(r["kind"], {})[r["state"]] = r["c"]
            goals = [dict(r) for r in await con.fetch(
                "SELECT id, state, payload FROM exploration_nodes "
                "WHERE exploration_id=$1 AND kind='goal' ORDER BY id", self.exp_id)]
            open_intents = [dict(r) for r in await con.fetch(
                "SELECT id, payload FROM exploration_nodes "
                "WHERE exploration_id=$1 AND kind='intent' AND state='open' ORDER BY id DESC LIMIT 20",
                self.exp_id)]
            running = [dict(r) for r in await con.fetch(
                "SELECT id, payload FROM exploration_nodes "
                "WHERE exploration_id=$1 AND kind='intent' AND state='running' ORDER BY id DESC LIMIT 20",
                self.exp_id)]
            # Exclude folded (digested) nodes from the recent lists — the digest stands in.
            recent_done = [dict(r) for r in await con.fetch(
                "SELECT id, state, payload FROM exploration_nodes n "
                "WHERE n.exploration_id=$1 AND n.kind='intent' "
                "AND n.state IN ('done','blocked','exhausted','stopped') "
                "AND NOT EXISTS (SELECT 1 FROM exploration_edges e "
                "  WHERE e.exploration_id=$1 AND e.rel='covers' AND e.dst_id=n.id) "
                "ORDER BY n.id DESC LIMIT 15",
                self.exp_id)]
            recent_facts = [dict(r) for r in await con.fetch(
                "SELECT id, payload FROM exploration_nodes n "
                "WHERE n.exploration_id=$1 AND n.kind='fact' "
                "AND NOT EXISTS (SELECT 1 FROM exploration_edges e "
                "  WHERE e.exploration_id=$1 AND e.rel='covers' AND e.dst_id=n.id) "
                "ORDER BY n.id DESC LIMIT 20", self.exp_id)]
            digests = [{"id": r["id"], **r["payload"]} for r in await con.fetch(
                "SELECT id, payload FROM exploration_nodes "
                "WHERE exploration_id=$1 AND kind='digest' AND state='active' "
                "ORDER BY id DESC LIMIT 20", self.exp_id)]
            findings_total = await con.fetchval(
                "SELECT count(*) FROM exploration_nodes "
                "WHERE exploration_id=$1 AND kind='finding'", self.exp_id)
            # Per-task: assets THIS task touched (anchored by its nodes), not the whole
            # globally-shared asset table.
            assets_total = await con.fetchval(
                "SELECT count(DISTINCT ea.asset_id) FROM exploration_anchors ea "
                "JOIN exploration_nodes n ON n.id=ea.node_id AND n.exploration_id=$1",
                self.exp_id)
            cov = await self._coverage(con)
        return {
            "goal": goal, "counts": counts, "goals": goals,
            "open_intents": open_intents, "running_intents": running,
            "recent_done": recent_done, "recent_facts": recent_facts,
            "digests": digests,  # compressed cold-node summaries; expand_digest for detail
            "findings_total": findings_total, "assets_total": assets_total,
            "coverage": cov,
            "frontier_open": len(open_intents),
        }

    async def _coverage(self, con) -> dict:
        """Per-task coverage. Denominator = in-scope assets THIS task actually targeted
        (anchored by its intent/fact/finding nodes); 'tested' = those it concluded on
        (anchored by a fact/finding). Scoped via exploration_anchors to THIS exploration,
        so the globally-shared asset table does NOT pollute the denominator with assets
        other tasks discovered against the same host. A scope host matches itself and any
        subdomain (suffix match)."""
        scope_rows = await con.fetch(
            "SELECT a.type, a.key, a.payload FROM task_scope ts "
            "JOIN assets a ON a.id=ts.asset_id WHERE ts.exploration_id=$1", self.exp_id)
        scope_hosts = [h for h in (_asset_host(dict(r)) for r in scope_rows) if h]
        if not scope_hosts:
            return {"in_scope": 0, "tested": 0, "pct": 0.0}

        def _in_scope(host: str) -> bool:
            return bool(host) and any(host == s or host.endswith("." + s) for s in scope_hosts)

        # Only assets anchored by THIS task's nodes — not the whole shared asset table.
        rows = await con.fetch(
            "SELECT a.id, a.type, a.key, a.payload, "
            "       bool_or(n.kind IN ('fact','finding')) AS concluded "
            "FROM exploration_anchors ea "
            "JOIN exploration_nodes n ON n.id=ea.node_id AND n.exploration_id=$1 "
            "     AND n.kind IN ('intent','fact','finding') "
            "JOIN assets a ON a.id=ea.asset_id "
            "GROUP BY a.id, a.type, a.key, a.payload", self.exp_id)
        denom = [r for r in rows if _in_scope(_asset_host(dict(r)))]
        in_scope_n = len(denom)
        tested_n = sum(1 for r in denom if r["concluded"])
        pct = round(tested_n / in_scope_n * 100, 1) if in_scope_n else 0.0
        return {"in_scope": in_scope_n, "tested": tested_n, "pct": pct}
