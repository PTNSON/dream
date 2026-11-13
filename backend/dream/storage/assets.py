"""AssetMixin — the global asset graph (source of truth about "what the target is").

Code (NOT the LLM) computes:
  - the dedup key per asset type,
  - the parent-child hierarchy (root_domain -> subdomain -> service -> endpoint; ip -> service).

Agents submit raw observations; the store collapses and links them.
"""
from __future__ import annotations

import ipaddress
from typing import Any, Optional
from urllib.parse import urlparse

import asyncpg

from ..scope import ScopePolicy, ScopeRule, canonical_host, canonical_url
from .asset_blocking import list_blocks, matching_block


def canonical_asset_key(atype: str, payload: dict[str, Any]) -> str:
    """Code-computed dedup key. Keep conservative and stable per asset type."""
    p = {k: ("" if v is None else str(v)).strip().lower() for k, v in payload.items()}
    if atype in ("root_domain", "subdomain"):
        return canonical_host(str(payload.get("domain") or ""))
    if atype == "ip":
        return p.get("ip", "")
    if atype in ("service", "endpoint"):
        return canonical_url(str(payload.get("url") or ""), http_only=False) + "|" + p.get("method", "")
    return "|".join(f"{k}={v}" for k, v in sorted(p.items()))


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def _registrable(domain: str) -> str:
    """Naive registrable domain = last two labels (skeleton; real impl needs publicsuffix)."""
    labels = (domain or "").strip(".").split(".")
    return ".".join(labels[-2:]) if len(labels) >= 2 else domain


def _origin(url: str) -> str:
    u = urlparse(url if "://" in url else "http://" + url)
    scheme = u.scheme or "http"
    return f"{scheme}://{u.netloc}" if u.netloc else url


def _parent_spec(atype: str, payload: dict) -> Optional[tuple[str, dict]]:
    """Return (parent_type, parent_payload) for the asset, or None if it is a root."""
    if atype == "subdomain":
        dom = (payload.get("domain") or "").strip().lower()
        reg = _registrable(dom)
        if reg and reg != dom:
            return ("root_domain", {"domain": reg})
        return None
    if atype == "service":
        host = urlparse(payload.get("url") or "").hostname or ""
        if not host:
            return None
        return ("ip", {"ip": host}) if _is_ip(host) else ("subdomain", {"domain": host})
    if atype == "endpoint":
        return ("service", {"url": _origin(payload.get("url") or ""), "service_type": "http"})
    return None


class AssetMixin:
    async def insert_asset(self, atype: str, payload: dict, owner_node: Optional[int],
                           in_scope: bool = False) -> int:
        """Upsert an asset, build its parent chain, anchor it, and optionally scope it."""
        async with self.pool.acquire() as con:
            async with con.transaction():
                blocks = await list_blocks(con, enabled_only=True)
                aid = await self._ensure_asset(con, atype, payload, blocks=blocks)
                if owner_node:
                    await self._anchor(con, owner_node, aid)
                if in_scope:
                    rules = ScopePolicy.from_rows([{"type": atype, "payload": payload,
                                                   "key": canonical_asset_key(atype, payload)}]).rules
                    await con.execute(
                        "INSERT INTO task_scope(exploration_id, asset_id, scope_rules) VALUES($1,$2,$3) "
                        "ON CONFLICT DO NOTHING", self.exp_id, aid,
                        [{"kind": r.kind, "value": r.value} for r in rules])
        return aid

    async def _ensure_asset(self, con: asyncpg.Connection, atype: str, payload: dict, *, blocks=()) -> int:
        """Upsert one asset and recursively ensure+link its parent (domain→sub→service→endpoint)."""
        if blocks and (rule := matching_block(blocks, atype, payload)):
            reason = rule['note'] or rule['pattern']
            raise ValueError(f"Asset blocked by rule #{rule['id']}: {reason}")
        key = canonical_asset_key(atype, payload)
        aid = await con.fetchval(
            """INSERT INTO assets(type, key, payload) VALUES($1,$2,$3)
               ON CONFLICT (type, key) DO UPDATE SET last_seen=now(),
                 payload = assets.payload || EXCLUDED.payload
               RETURNING id""",
            atype, key, payload)
        parent = _parent_spec(atype, payload)
        if parent:
            pid = await self._ensure_asset(con, parent[0], parent[1], blocks=blocks)
            if pid != aid:
                await con.execute(
                    "INSERT INTO asset_edges(parent_id, child_id) VALUES($1,$2) "
                    "ON CONFLICT DO NOTHING", pid, aid)
        return aid

    async def list_assets(self, limit: int = 50) -> list[dict]:
        """Assets THIS task discovered (anchored by its nodes). The assets table is globally
        shared across tasks, but a task only sees what it touched — scoped via
        exploration_anchors to self.exp_id, so other tasks' assets never leak in."""
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT DISTINCT a.id, a.type, a.key, a.payload, a.last_seen "
                "FROM exploration_anchors ea "
                "JOIN exploration_nodes n ON n.id=ea.node_id AND n.exploration_id=$1 "
                "JOIN assets a ON a.id=ea.asset_id "
                "ORDER BY a.last_seen DESC LIMIT $2", self.exp_id, limit)
        return [{"id": r["id"], "type": r["type"], "key": r["key"], "payload": r["payload"]}
                for r in rows]

    async def asset_children(self, asset_id: int) -> list[dict]:
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT a.id, a.type, a.key FROM asset_edges e "
                "JOIN assets a ON a.id=e.child_id WHERE e.parent_id=$1 ORDER BY a.id", asset_id)
        return [dict(r) for r in rows]

    async def scope_hosts(self) -> list[str]:
        """Compatibility/display helper. Authorization must use scope_policy, not these strings."""
        return [rule.value for rule in (await self.scope_policy()).rules]

    async def scope_policy(self) -> ScopePolicy:
        async with self.pool.acquire() as con:
            return await self._scope_policy(con)

    async def _scope_policy(self, con) -> ScopePolicy:
        rows = await con.fetch(
            "SELECT a.type, a.key, a.payload, ts.scope_rules FROM task_scope ts "
            "JOIN assets a ON a.id=ts.asset_id WHERE ts.exploration_id=$1", self.exp_id)
        return ScopePolicy.from_rows([dict(r) for r in rows])

    async def add_task_scope(self, kind: str, value: str, reason: str = "") -> str:
        """Register explicit authorized scope as an asset + task_scope membership."""
        rule = ScopeRule.parse(kind, value)
        atype = {"cidr": "ip", "url": "service", "host_port": "service"}.get(rule.kind, rule.kind)
        if atype == "service":
            payload = {"url": rule.value if kind == "url" else "http://" + rule.value}
        else:
            payload = {"ip" if atype == "ip" else "domain": rule.value}
        # Authorization belongs to THIS task, not the mutable shared asset payload.
        rules = [{"kind": rule.kind, "value": rule.value, "reason": reason}]
        async with self.pool.acquire() as con:
            async with con.transaction():
                aid = await self._ensure_asset(con, atype, payload)
                await con.execute(
                    "INSERT INTO task_scope(exploration_id, asset_id, scope_rules) VALUES($1,$2,$3) "
                    "ON CONFLICT (exploration_id,asset_id) DO UPDATE SET scope_rules = "
                    "CASE WHEN task_scope.scope_rules @> EXCLUDED.scope_rules THEN task_scope.scope_rules "
                    "ELSE COALESCE(task_scope.scope_rules,'[]'::jsonb) || EXCLUDED.scope_rules END",
                    self.exp_id, aid, rules)
        return f"scope asset #{aid} ({rule.kind}={rule.value})"
