"""ReportMixin — assemble a structured export of a task from both graphs.

Pulls together goals, findings (with evidence + retests + lineage), facts, assets (with
company + hierarchy) and coverage into one dict the report renderer turns into Markdown/JSON.
"""
from __future__ import annotations

from typing import Optional


class ReportMixin:
    async def _source_intent(self, node_id: int) -> Optional[dict]:
        """The intent that yielded a fact/finding (edge intent -[yields]-> node)."""
        async with self.pool.acquire() as con:
            row = await con.fetchrow(
                "SELECT n.id, n.payload FROM exploration_edges e "
                "JOIN exploration_nodes n ON n.id=e.src_id "
                "WHERE e.exploration_id=$1 AND e.dst_id=$2 AND e.rel='yields' AND n.kind='intent' "
                "LIMIT 1",
                self.exp_id, node_id)
        return dict(row) if row else None

    async def _asset_parents(self, asset_id: int) -> list[dict]:
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT a.id, a.type, a.key FROM asset_edges e "
                "JOIN assets a ON a.id=e.parent_id WHERE e.child_id=$1", asset_id)
        return [dict(r) for r in rows]

    async def report_data(self) -> dict:
        async with self.pool.acquire() as con:
            task = await con.fetchrow(
                "SELECT id, goal, description, status, round_no, created_at "
                "FROM explorations WHERE id=$1", self.exp_id)
        overview = await self.graph_overview()

        findings = []
        for f in await self.list_findings(1000):
            src = await self._source_intent(f["id"])
            findings.append({
                "id": f["id"], "state": f["state"], **f["payload"],
                "source_intent": (src or {}).get("payload", {}).get("summary") if src else None,
                "evidence": await self.list_evidence(f["id"]),
                "retests": await self.list_retests(f["id"]),
            })

        facts = []
        for fa in await self.list_facts(1000):
            src = await self._source_intent(fa["id"])
            facts.append({
                "id": fa["id"], **fa["payload"],
                "source_intent": (src or {}).get("payload", {}).get("summary") if src else None,
            })

        # Per-task: only assets THIS task touched (anchored by its nodes), not the whole
        # globally-shared asset table.
        async with self.pool.acquire() as con:
            asset_rows = await con.fetch(
                "SELECT DISTINCT a.id, a.type, a.key, a.payload FROM exploration_anchors ea "
                "JOIN exploration_nodes n ON n.id=ea.node_id AND n.exploration_id=$1 "
                "JOIN assets a ON a.id=ea.asset_id ORDER BY a.id", self.exp_id)
        assets = []
        for a in asset_rows:
            assets.append({
                "id": a["id"], "type": a["type"], "key": a["key"],
                "parents": await self._asset_parents(a["id"]),
                "payload": a["payload"],
            })

        return {
            "task": {k: (str(v) if k == "created_at" else v) for k, v in dict(task).items()},
            "coverage": overview["coverage"],
            "counts": overview["counts"],
            "goals": [{"id": g["id"], "state": g["state"], **g["payload"]}
                      for g in overview["goals"]],
            "findings": findings,
            "facts": facts,
            "assets": assets,
        }
