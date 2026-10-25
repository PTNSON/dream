"""RetestMixin — re-verification of a finding (fixed / reproducible / cannot_confirm)."""
from __future__ import annotations

from typing import Optional


class RetestMixin:
    async def get_finding(self, finding_id: int) -> Optional[dict]:
        async with self.pool.acquire() as con:
            row = await con.fetchrow(
                "SELECT id, state, payload FROM exploration_nodes "
                "WHERE id=$1 AND exploration_id=$2 AND kind='finding'",
                finding_id, self.exp_id)
        return dict(row) if row else None

    async def add_retest(self, finding_id: int, conclusion: str, detail: str = "") -> int:
        """conclusion: reproducible | fixed | cannot_confirm."""
        async with self.pool.acquire() as con:
            async with con.transaction():
                rid = await con.fetchval(
                    "INSERT INTO finding_retests(finding_id, conclusion, detail) "
                    "VALUES($1,$2,$3) RETURNING id",
                    finding_id, conclusion, detail)
                # A confirmed fix flips the finding to dismissed (schema keeps finding
                # states confirmed/dismissed); the conclusion history lives in finding_retests.
                if conclusion == "fixed":
                    await con.execute(
                        "UPDATE exploration_nodes SET state='dismissed', "
                        "payload = payload || '{\"fixed\": true}'::jsonb "
                        "WHERE id=$1 AND exploration_id=$2 AND kind='finding'",
                        finding_id, self.exp_id)
        return rid

    async def list_retests(self, finding_id: int) -> list[dict]:
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT id, conclusion, detail, created_at FROM finding_retests "
                "WHERE finding_id=$1 ORDER BY id DESC",
                finding_id)
        return [dict(r) for r in rows]
