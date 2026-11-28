"""StoreBase — connection scope, task lifecycle, and the shared edge helper.

The full Store is assembled from mixins, one concern per file
(exploration, asm, …).
"""
from __future__ import annotations

import asyncpg


def validate_id(value: int, name: str) -> int:
    if type(value) is not int or not 0 < value <= 9223372036854775807:
        raise ValueError(f"{name} must be a positive PostgreSQL bigint ID")
    return value


def literal_contains(query: str) -> str:
    """ILIKE substring pattern: model/user text is not a SQL wildcard or regex."""
    return "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def scrub(x):
    """Strip NUL (\\x00) recursively — Postgres text/jsonb cannot store it
    (asyncpg raises UntranslatableCharacterError). Applied before any DB write
    of captured/model-supplied text."""
    if isinstance(x, str):
        return x.replace("\x00", "")
    if isinstance(x, dict):
        return {k: scrub(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [scrub(v) for v in x]
    return x


class StoreBase:
    """One store instance is scoped to a single exploration (task)."""

    def __init__(self, pool: asyncpg.Pool, exploration_id: int):
        self.pool = pool
        self.exp_id = exploration_id

    # ---- task / exploration lifecycle -------------------------------------

    @classmethod
    async def create_task(cls, pool: asyncpg.Pool, goal: str, description: str = "", *,
                          source_task_ids=None):
        async with pool.acquire() as con, con.transaction():
            row = await con.fetchrow(
                "INSERT INTO explorations(goal, description) VALUES($1,$2) RETURNING id",
                goal, description,
            )
            # a 'begin' anchor node so the graph always has a root
            await con.execute(
                "INSERT INTO exploration_nodes(exploration_id, kind, payload, state) "
                "VALUES($1,'begin',$2,'open')",
                row["id"], {"goal": goal},
            )
            from .sources import insert_sources
            await insert_sources(con, row['id'], source_task_ids)
        return cls(pool, row["id"])

    async def set_status(self, status: str) -> None:
        async with self.pool.acquire() as con:
            await con.execute("UPDATE explorations SET status=$2 WHERE id=$1 AND (status<>'stopped' OR $2='stopped')", self.exp_id, status)

    async def status(self) -> str:
        async with self.pool.acquire() as con:
            return await con.fetchval("SELECT status FROM explorations WHERE id=$1", self.exp_id)

    async def bump_round(self) -> int:
        async with self.pool.acquire() as con:
            return await con.fetchval(
                "UPDATE explorations SET round_no=round_no+1 WHERE id=$1 RETURNING round_no",
                self.exp_id,
            )

    # ---- shared internals (used by the exploration mixin) ------------------

    async def _add_edge(self, con: asyncpg.Connection, src: int, dst: int, rel: str) -> None:
        if src == dst:
            return
        await con.execute(
            "INSERT INTO exploration_edges(exploration_id, src_id, dst_id, rel) "
            "VALUES($1,$2,$3,$4) ON CONFLICT DO NOTHING",
            self.exp_id, src, dst, rel,
        )

