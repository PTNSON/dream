"""ConstraintMixin — operating constraints extracted by the goals agent.

Stored as 'hint' nodes and injected at the TOP of every planner/worker prompt as the
highest-priority boundaries.
"""
from __future__ import annotations


class ConstraintMixin:
    async def add_constraint(self, ctype: str, text: str, reason: str = "") -> int:
        """ctype is 'deny' or 'allow'."""
        async with self.pool.acquire() as con:
            return await con.fetchval(
                "INSERT INTO exploration_nodes(exploration_id, kind, payload, state) "
                "VALUES($1,'hint',$2,'active') RETURNING id",
                self.exp_id,
                {"type": "constraint", "ctype": ctype, "text": text, "reason": reason},
            )

    async def list_constraints(self) -> list[dict]:
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT payload FROM exploration_nodes "
                "WHERE exploration_id=$1 AND kind='hint' AND payload->>'type'='constraint' "
                "ORDER BY id",
                self.exp_id,
            )
        return [r["payload"] for r in rows]

    async def constraint_block(self) -> str:
        """Render the operating-constraints block prepended to planner/worker prompts."""
        cons = await self.list_constraints()
        if not cons:
            return ""
        lines = ["[Operating constraints — the HIGHEST-priority boundaries; never violate them, "
                 "even if an intent asks you to]:"]
        for c in cons:
            lines.append(f"- ({c.get('ctype', 'deny')}) {c.get('text', '')}")
        return "\n".join(lines) + "\n\n"
