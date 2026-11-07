"""Postgres connection pool + idempotent schema bootstrap.

"restart = migrate": schema.sql is re-run on every start.
"""
from __future__ import annotations

import json
import pathlib

import asyncpg

from .migrations import migrate_asset_keys

# dream/dream/storage/db.py -> project root is three parents up (holds schema.sql).
_SCHEMA = (pathlib.Path(__file__).resolve().parents[2] / "schema.sql").read_text(encoding="utf-8")


async def _init_connection(con: asyncpg.Connection) -> None:
    # Let us pass/receive jsonb as Python dicts directly.
    await con.set_type_codec(
        "jsonb",
        encoder=json.dumps,
        decoder=json.loads,
        schema="pg_catalog",
    )


async def create_pool(dsn: str) -> asyncpg.Pool:
    pool = await asyncpg.create_pool(dsn, init=_init_connection, min_size=2, max_size=10)
    try:
        async with pool.acquire() as con:
            await con.execute(_SCHEMA)  # idempotent
            await migrate_asset_keys(con)
        from ..registry import Registry
        from ..agent_runtime import seed_catalog
        await Registry(pool).seed()
        await seed_catalog(pool)
    except BaseException:
        await pool.close()
        raise
    return pool
