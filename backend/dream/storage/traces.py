"""Task-bound access to stored worker output and paginated execution steps."""
from __future__ import annotations

from typing import Optional

from .base import literal_contains, validate_id


class TraceMixin:
    async def _trace_intent(self, con, intent_id: int):
        validate_id(intent_id, "intent_id")
        row = await con.fetchrow(
            "SELECT id, state FROM exploration_nodes "
            "WHERE id=$1 AND exploration_id=$2 AND kind='intent'", intent_id, self.exp_id)
        if row is None:
            raise ValueError("intent_id must be an intent in this task")
        return row

    async def get_worker_output(self, intent_id: int) -> dict:
        """Latest saved result, otherwise text. This is not a full conversation transcript."""
        async with self.pool.acquire() as con:
            intent = await self._trace_intent(con, intent_id)
            row = await con.fetchrow(
                "SELECT id, kind, summary, detail FROM activity "
                "WHERE exploration_id=$1 AND node_id=$2 AND kind IN ('result','text') "
                "ORDER BY CASE WHEN kind='result' THEN 0 ELSE 1 END, id DESC LIMIT 1",
                self.exp_id, intent_id)
        return {
            "intent_id": intent_id, "state": intent["state"],
            "activity_id": row["id"] if row else None,
            "kind": row["kind"] if row else None,
            "summary": row["summary"] if row else "",
            "final_text": (row["detail"] or row["summary"] or "") if row else "",
        }

    async def get_worker_trace(self, intent_id: int, after_id: int = 0, limit: int = 20,
                               query: str = "", step_ids: Optional[list[int]] = None) -> dict:
        """Index pages use ascending activity IDs; selected step IDs return stored detail."""
        if type(after_id) is not int or not 0 <= after_id <= 9223372036854775807:
            raise ValueError("after_id must be a nonnegative PostgreSQL bigint cursor")
        if type(limit) is not int or limit <= 0:
            raise ValueError("limit must be a positive integer")
        limit = min(limit, 100)
        if step_ids is not None and not isinstance(step_ids, list):
            raise ValueError("step_ids must be a list of activity IDs")
        ids = list(dict.fromkeys(validate_id(sid, "step_id") for sid in (step_ids or [])))
        if len(ids) > 5:
            raise ValueError("request at most 5 distinct step_ids per call")
        if ids and (query or after_id):
            raise ValueError("step_ids cannot be combined with query or after_id")
        async with self.pool.acquire() as con:
            await self._trace_intent(con, intent_id)
            if ids:
                rows = await con.fetch(
                    "SELECT id, node_id, worker, kind, summary, detail, created_at FROM activity "
                    "WHERE exploration_id=$1 AND node_id=$2 AND id=ANY($3::bigint[]) "
                    "AND kind IS DISTINCT FROM 'thinking' AND kind IS DISTINCT FROM 'usage' ORDER BY id",
                    self.exp_id, intent_id, ids)
                by_id = {r["id"]: dict(r) for r in rows}
                if set(ids) != set(by_id):
                    raise ValueError("step_ids must be visible recorded steps of this intent in this task")
                return {"intent_id": intent_id, "steps": [by_id[sid] for sid in ids],
                        "has_more": False, "next_after_id": None}
            rows = await con.fetch(
                "SELECT id, node_id, worker, kind, summary, created_at FROM activity "
                "WHERE exploration_id=$1 AND node_id=$2 AND id>$3 "
                "AND kind IS DISTINCT FROM 'thinking' AND kind IS DISTINCT FROM 'usage' "
                "AND (COALESCE(summary,'') ILIKE $4 OR COALESCE(detail,'') ILIKE $4) "
                "ORDER BY id LIMIT $5",
                self.exp_id, intent_id, after_id, literal_contains(query), limit + 1)
        has_more = len(rows) > limit
        steps = [dict(r) for r in rows[:limit]]
        return {"intent_id": intent_id, "steps": steps, "has_more": has_more,
                "next_after_id": steps[-1]["id"] if has_more else None}
