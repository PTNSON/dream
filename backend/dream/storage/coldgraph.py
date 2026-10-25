"""ColdGraphMixin — node-level graph compaction (the cold-graph digest).

As a task runs, settled nodes (terminal intents, confirmed facts) go "cold". Once they
have been cold for a few planner rounds they are FOLDED into a `digest` node (a compact
summary) via `covers` edges. graph_overview then shows the digest instead of the individual
cold nodes, keeping the planner's context small while the graph keeps growing. The planner
can `expand_digest` to recover the folded members' detail on demand.

The digest body here is code-built (deterministic) rather than LLM-summarized — simpler and
safe; LLM summarization can replace _build_digest_summary later.
"""
from __future__ import annotations

import json


class ColdGraphMixin:
    async def cold_maintain(self, round_no: int, threshold: int, min_fold: int,
                            max_fold: int) -> dict:
        """Stamp newly-cold nodes, then fold long-cold nodes into a digest. Cheap per round."""
        async with self.pool.acquire() as con:
            # 1. Stamp settled nodes cold the first round we see them settled.
            await con.execute(
                "UPDATE exploration_nodes SET cold_since_round=$2 "
                "WHERE exploration_id=$1 AND cold_since_round IS NULL AND ("
                "  (kind='intent' AND state IN ('done','blocked','exhausted','stopped')) OR"
                "  (kind='fact'   AND state='confirmed'))",
                self.exp_id, round_no)
            # 2. Candidates: cold long enough, not already folded, not digests themselves.
            rows = await con.fetch(
                "SELECT id, kind, payload FROM exploration_nodes n "
                "WHERE n.exploration_id=$1 AND n.kind IN ('intent','fact') "
                "AND n.cold_since_round IS NOT NULL AND n.cold_since_round <= $2 "
                "AND NOT EXISTS (SELECT 1 FROM exploration_edges e "
                "                WHERE e.exploration_id=$1 AND e.rel='covers' AND e.dst_id=n.id) "
                "ORDER BY n.id LIMIT $3",
                self.exp_id, round_no - threshold, max_fold)
            if len(rows) < min_fold:
                return {"stamped": True, "folded": 0}
            summary = self._build_digest_summary(rows)
            async with con.transaction():
                did = await con.fetchval(
                    "INSERT INTO exploration_nodes(exploration_id, kind, payload, state) "
                    "VALUES($1,'digest',$2,'active') RETURNING id",
                    self.exp_id,
                    {"summary": summary, "member_count": len(rows),
                     "member_ids": [r["id"] for r in rows]})
                for r in rows:
                    await con.execute(
                        "INSERT INTO exploration_edges(exploration_id, src_id, dst_id, rel) "
                        "VALUES($1,$2,$3,'covers') ON CONFLICT DO NOTHING",
                        self.exp_id, did, r["id"])
        return {"stamped": True, "folded": len(rows), "digest_id": did}

    async def expand_digest(self, digest_id: int) -> list[dict]:
        """Return the detail of nodes a digest folded (covers edges)."""
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT n.id, n.kind, n.state, n.payload FROM exploration_edges e "
                "JOIN exploration_nodes n ON n.id=e.dst_id "
                "WHERE e.exploration_id=$1 AND e.src_id=$2 AND e.rel='covers' ORDER BY n.id",
                self.exp_id, digest_id)
        return [dict(r) for r in rows]

    async def active_digests(self) -> list[dict]:
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT id, payload FROM exploration_nodes "
                "WHERE exploration_id=$1 AND kind='digest' AND state='active' "
                "ORDER BY id DESC LIMIT 20", self.exp_id)
        return [{"id": r["id"], **r["payload"]} for r in rows]

    @staticmethod
    def _build_digest_summary(rows: list) -> str:
        parts = []
        for r in rows:
            p = r["payload"] or {}
            s = p.get("summary") or p.get("title") or ""
            parts.append(f"#{r['id']}({r['kind']}): {s}")
        text = " | ".join(parts)
        return text[:1500] + (" …" if len(text) > 1500 else "")
