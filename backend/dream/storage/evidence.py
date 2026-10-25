"""EvidenceMixin — traced request/response pairs backing facts/findings.

A lightweight stand-in for a recording MITM proxy: domain tools call
record_evidence so every finding is verifiable from stored traffic.
"""
from __future__ import annotations

from typing import Optional

from .base import scrub


class EvidenceMixin:
    async def record_evidence(self, method: str, url: str, status: Optional[int],
                              request: dict, response: dict,
                              node_id: Optional[int] = None) -> int:
        async with self.pool.acquire() as con:
            return await con.fetchval(
                "INSERT INTO evidence(exploration_id, node_id, method, url, status, request, response) "
                "VALUES($1,$2,$3,$4,$5,$6,$7) RETURNING id",
                self.exp_id, node_id, scrub(method), scrub(url), status,
                scrub(request), scrub(response),
            )

    async def search_evidence(self, query: str, limit: int = 3) -> list[dict]:
        """Lightweight index search over THIS task's captured traffic (url + response body).
        Returns only id/method/url/status/resp_len (NO body) and defaults to 3 records, so it
        is cheap to call before every re-request — mirroring ScopeWeaver's traffic_search.
        Call get_evidence(id) for the full pair."""
        like = f"%{query}%"
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT id, method, url, status, "
                "char_length(response->>'body') AS resp_len FROM evidence "
                "WHERE exploration_id=$1 AND (url ILIKE $2 OR response->>'body' ILIKE $2) "
                "ORDER BY id DESC LIMIT $3",
                self.exp_id, like, limit)
        return [dict(r) for r in rows]

    async def get_evidence(self, evidence_id: int) -> Optional[dict]:
        """Full request/response for one captured flow in this task (no re-sending)."""
        async with self.pool.acquire() as con:
            row = await con.fetchrow(
                "SELECT id, method, url, status, request, response FROM evidence "
                "WHERE id=$1 AND exploration_id=$2",
                evidence_id, self.exp_id)
        return dict(row) if row else None

    async def list_evidence(self, node_id: Optional[int] = None, limit: int = 50) -> list[dict]:
        async with self.pool.acquire() as con:
            if node_id is None:
                rows = await con.fetch(
                    "SELECT id, node_id, method, url, status FROM evidence "
                    "WHERE exploration_id=$1 ORDER BY id DESC LIMIT $2",
                    self.exp_id, limit)
            else:
                rows = await con.fetch(
                    "SELECT id, node_id, method, url, status FROM evidence "
                    "WHERE exploration_id=$1 AND node_id=$2 ORDER BY id DESC LIMIT $3",
                    self.exp_id, node_id, limit)
        return [dict(r) for r in rows]
