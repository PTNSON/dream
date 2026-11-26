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

from ..scope import ScopePolicy, ScopeRule, canonical_host, canonical_url, origin
from .asset_blocking import list_blocks, matching_block
from .base import validate_id


def _company_for_asset(atype: str, payload: dict, rules: list[dict]) -> int | None:
    raw = (payload.get("url") if atype in ("service", "endpoint") else
           payload.get("domain") or payload.get("ip"))
    if not raw:
        return None
    try:
        host = canonical_host(urlparse(raw).hostname if atype in ("service", "endpoint") else raw)
    except (ValueError, TypeError):
        return None
    matches = []
    for row in rules:
        rule = ScopeRule.parse(row["kind"], row["value"])
        if rule.allows_host(host):
            score = (len(rule.value) if rule.kind in ("root_domain", "subdomain") else
                     ipaddress.ip_network(rule.value, strict=False).prefixlen)
            matches.append((score, -row["company_id"], row["company_id"]))
    return max(matches)[2] if matches else None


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
        if _is_ip(host):
            return ("ip", {"ip": host})
        reg = _registrable(host)
        return ("root_domain", {"domain": host}) if reg == host else ("subdomain", {"domain": host})
    if atype == "endpoint":
        return ("service", {"url": _origin(payload.get("url") or ""), "service_type": "http"})
    return None


class AssetMixin:
    async def assets_by_ids(self, asset_ids: list[int]) -> list[dict]:
        ids = [validate_id(aid, "asset_id") for aid in asset_ids]
        if not ids:
            return []
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT id,type,key,payload,company_id FROM assets WHERE id=ANY($1::bigint[]) ORDER BY id",
                ids)
        return [dict(row) for row in rows]

    async def attach_company(self, company_id: int) -> None:
        from .companies import insert_task_companies
        async with self.pool.acquire() as con, con.transaction():
            await insert_task_companies(con, self.exp_id, [company_id])

    async def detach_company(self, company_id: int) -> None:
        validate_id(company_id, "company_id")
        async with self.pool.acquire() as con:
            if not await con.fetchval(
                "DELETE FROM task_scope WHERE exploration_id=$1 AND kind='company' "
                "AND company_id=$2 RETURNING id", self.exp_id, company_id):
                raise ValueError("company is not linked to this task")

    async def attach_asset(self, asset_id: int) -> None:
        validate_id(asset_id, "asset_id")
        async with self.pool.acquire() as con, con.transaction():
            row = await con.fetchrow("SELECT type,key,payload FROM assets WHERE id=$1 FOR KEY SHARE", asset_id)
            if row is None:
                raise ValueError("asset not found")
            rules = ScopePolicy.from_rows([dict(row)]).rules
            await con.execute(
                "INSERT INTO task_scope(exploration_id,asset_id,scope_rules,source) "
                "VALUES($1,$2,$3,'manual') ON CONFLICT(exploration_id,asset_id) DO NOTHING",
                self.exp_id, asset_id, [{"kind": r.kind, "value": r.value} for r in rules])

    async def detach_asset(self, asset_id: int) -> None:
        validate_id(asset_id, "asset_id")
        async with self.pool.acquire() as con:
            if not await con.fetchval(
                "DELETE FROM task_scope WHERE exploration_id=$1 AND asset_id=$2 "
                "AND source='manual' RETURNING id", self.exp_id, asset_id):
                raise ValueError("asset is not manually linked to this task")

    async def task_scope_rows(self) -> list[dict]:
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT ts.id,ts.exploration_id,ts.kind,ts.value,ts.source,ts.company_id,"
                "c.name AS company_name FROM task_scope ts LEFT JOIN companies c ON c.id=ts.company_id "
                "WHERE ts.kind IS NOT NULL AND (ts.exploration_id=$1 OR ts.exploration_id IN "
                "(SELECT source_task_id FROM task_sources WHERE exploration_id=$1)) "
                "ORDER BY ts.exploration_id=$1 DESC,ts.id", self.exp_id)
        return [{**dict(row), "id": str(row["id"]), "exploration_id": str(row["exploration_id"]),
                 "company_id": str(row["company_id"]) if row["company_id"] else None,
                 "inherited": row["exploration_id"] != self.exp_id,
                 "read_only": row["exploration_id"] != self.exp_id}
                for row in rows]

    async def remove_task_scope(self, scope_id: int) -> None:
        validate_id(scope_id, "scope_id")
        async with self.pool.acquire() as con, con.transaction():
            row = await con.fetchrow(
                "DELETE FROM task_scope WHERE id=$1 AND exploration_id=$2 AND kind IS NOT NULL "
                "AND source='manual' RETURNING kind,value", scope_id, self.exp_id)
            if row is None:
                raise ValueError("manual scope row not found in this task")
            if row["kind"] == "company":
                return
            legacy = await con.fetch(
                "SELECT id,scope_rules FROM task_scope WHERE exploration_id=$1 AND asset_id IS NOT NULL "
                "AND scope_rules IS NOT NULL FOR UPDATE", self.exp_id)
            for item in legacy:
                remaining = [r for r in item["scope_rules"] if
                             r.get("kind") != row["kind"] or r.get("value") != row["value"]]
                if len(remaining) == len(item["scope_rules"]):
                    continue
                if remaining:
                    await con.execute("UPDATE task_scope SET scope_rules=$2 WHERE id=$1", item["id"], remaining)
                else:
                    await con.execute("DELETE FROM task_scope WHERE id=$1", item["id"])

    async def _add_auto_scope(self, con, atype: str, payload: dict) -> None:
        policy = await self._scope_policy(con)
        asset = {"type": atype, "payload": payload,
                 "key": canonical_asset_key(atype, payload)}
        if not policy.allows_asset(asset):
            return
        raw = payload.get("url") if atype in ("service", "endpoint") else payload.get("domain") or payload.get("ip")
        if not raw:
            return
        if atype in ("service", "endpoint"):
            host = canonical_host(urlparse(raw).hostname or "")
            matching = [rule for rule in policy.rules if rule.allows_url(raw)]
            if any(rule.kind == "url" for rule in matching):
                rule = ScopeRule.parse("url", origin(raw))
            elif any(rule.kind == "host_port" for rule in matching):
                rule = ScopeRule.parse("host_port", next(rule.value for rule in matching if rule.kind == "host_port"))
            else:
                rule = ScopeRule.parse("ip" if _is_ip(host) else "subdomain", host)
        else:
            host = canonical_host(raw)
            rule = ScopeRule.parse("ip" if _is_ip(host) else "subdomain", host)
        await con.execute(
            "INSERT INTO task_scope(exploration_id,kind,domain,net,value,source) "
            "VALUES($1,$2,$3,$4,$5,'auto') ON CONFLICT DO NOTHING",
            self.exp_id, rule.kind,
            rule.value if rule.kind in ("root_domain", "subdomain") else None,
            rule.value if rule.kind in ("ip", "cidr") else None, rule.value)

    async def _target_assets(self, con) -> list[dict]:
        """Shared scope targets plus assets explicitly anchored by this task.

        Keep the scope check in Python until typed asset columns can support the
        same URL/host/CIDR semantics in SQL. A fact in a different task never
        marks an asset tested here.
        """
        source_ids = [row["source_task_id"] for row in await con.fetch(
            "SELECT source_task_id FROM task_sources WHERE exploration_id=$1", self.exp_id)]
        policy = await self._scope_policy_for_ids(con, [self.exp_id, *source_ids])
        local_policy = await self._scope_policy(con)
        selected_companies = {row["company_id"] for row in await con.fetch(
            "SELECT company_id FROM task_scope WHERE exploration_id=ANY($1::bigint[]) "
            "AND kind='company'", [self.exp_id, *source_ids])}
        local_companies = {row["company_id"] for row in await con.fetch(
            "SELECT company_id FROM task_scope WHERE exploration_id=$1 AND kind='company'",
            self.exp_id)}
        fresh_mode = bool(await con.fetchval(
            "SELECT 1 FROM task_scope WHERE exploration_id=$1 AND kind='asset_mode' AND value='fresh'",
            self.exp_id))
        rows = await con.fetch(
            "SELECT a.id, a.type, a.key, a.payload, a.last_seen, a.company_id, "
            "EXISTS (SELECT 1 FROM exploration_anchors ea "
            " JOIN exploration_nodes n ON n.id=ea.node_id "
            " WHERE ea.asset_id=a.id AND n.exploration_id=$1) AS anchored, "
            "EXISTS (SELECT 1 FROM exploration_anchors ea "
            " JOIN exploration_nodes n ON n.id=ea.node_id "
            " WHERE ea.asset_id=a.id AND n.exploration_id=ANY($2::bigint[])) AS context_anchored, "
            "EXISTS (SELECT 1 FROM exploration_anchors ea "
            " JOIN exploration_nodes n ON n.id=ea.node_id "
            " WHERE ea.asset_id=a.id AND n.exploration_id=$1 AND n.kind='fact') AS tested "
            "FROM assets a ORDER BY a.last_seen DESC, a.id DESC", self.exp_id,
            [self.exp_id, *source_ids])
        targets = []
        for row in rows:
            asset = dict(row)
            asset["in_scope"] = (policy.allows_asset(asset) or
                                 asset["company_id"] in selected_companies)
            local_scope = (local_policy.allows_asset(asset) or
                           asset["company_id"] in local_companies)
            asset["inherited"] = not local_scope and not asset["anchored"] and (
                asset["in_scope"] or asset["context_anchored"])
            if asset["anchored"] or asset["context_anchored"] or (not fresh_mode and asset["in_scope"]):
                targets.append(asset)
        return targets

    async def list_untested_assets(self, page: int = 1, page_size: int = 50,
                                   asset_type: str | None = None) -> dict:
        if type(page) is not int or page < 1 or type(page_size) is not int or not 1 <= page_size <= 100:
            raise ValueError("page must be positive and page_size must be 1..100")
        if asset_type is not None and asset_type not in {"root_domain", "subdomain", "ip", "service", "endpoint"}:
            raise ValueError("invalid asset_type")
        async with self.pool.acquire() as con:
            assets = [a for a in await self._target_assets(con)
                      if not a["tested"] and (asset_type is None or a["type"] == asset_type)]
        start = (page - 1) * page_size
        return {"total": len(assets), "page": page, "page_size": page_size,
                "has_more": start + page_size < len(assets),
                "assets": [{k: a[k] for k in ("id", "type", "key", "payload", "in_scope", "anchored", "inherited", "tested")}
                           for a in assets[start:start + page_size]]}

    async def insert_asset(self, atype: str, payload: dict, owner_node: Optional[int],
                           in_scope: bool = False) -> int:
        """Upsert an asset, build its parent chain, anchor it, and optionally scope it."""
        async with self.pool.acquire() as con:
            async with con.transaction():
                blocks = await list_blocks(con, enabled_only=True)
                aid = await self._ensure_asset(con, atype, payload, blocks=blocks)
                if owner_node:
                    await self._anchor(con, owner_node, aid)
                    await self._add_auto_scope(con, atype, payload)
                if in_scope:
                    rules = ScopePolicy.from_rows([{"type": atype, "payload": payload,
                                                   "key": canonical_asset_key(atype, payload)}]).rules
                    await con.execute(
                        "INSERT INTO task_scope(exploration_id, asset_id, scope_rules) VALUES($1,$2,$3) "
                        "ON CONFLICT DO NOTHING", self.exp_id, aid,
                        [{"kind": r.kind, "value": r.value} for r in rules])
        return aid

    async def _ensure_asset(self, con: asyncpg.Connection, atype: str, payload: dict, *, blocks=(), company_rules=None) -> int:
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
        if company_rules is None:
            company_rules = [dict(row) for row in await con.fetch(
                "SELECT company_id,kind,value FROM company_scope")]
        company_id = _company_for_asset(atype, payload, company_rules)
        await con.execute(
            "UPDATE assets SET company_id=$2, company_source=CASE WHEN $2::bigint IS NULL "
            "THEN NULL ELSE 'scope' END WHERE id=$1 AND company_source IS DISTINCT FROM 'explicit'",
            aid, company_id)
        parent = _parent_spec(atype, payload)
        if parent:
            pid = await self._ensure_asset(con, parent[0], parent[1], blocks=blocks,
                                           company_rules=company_rules)
            if pid != aid:
                await con.execute(
                    "INSERT INTO asset_edges(parent_id, child_id) VALUES($1,$2) "
                    "ON CONFLICT DO NOTHING", pid, aid)
        return aid

    async def list_assets(self, limit: int = 50, page: int = 1,
                          asset_type: str | None = None) -> list[dict]:
        """Page through shared in-scope and task-anchored assets."""
        if type(limit) is not int or not 1 <= limit <= 100 or type(page) is not int or page < 1:
            raise ValueError("limit must be 1..100 and page must be positive")
        if asset_type is not None and asset_type not in {"root_domain", "subdomain", "ip", "service", "endpoint"}:
            raise ValueError("invalid asset_type")
        async with self.pool.acquire() as con:
            rows = [row for row in await self._target_assets(con)
                    if asset_type is None or row["type"] == asset_type]
        return [{k: row[k] for k in ("id", "type", "key", "payload", "in_scope", "anchored", "inherited", "tested")}
                for row in rows[(page - 1) * limit:page * limit]]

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
        return await self._scope_policy_for_ids(con, [self.exp_id])

    async def _scope_policy_for_ids(self, con, task_ids: list[int]) -> ScopePolicy:
        rows = [dict(row) for row in await con.fetch(
            "SELECT a.type, a.key, a.payload, ts.scope_rules FROM task_scope ts "
            "JOIN assets a ON a.id=ts.asset_id WHERE ts.exploration_id=ANY($1::bigint[])",
            task_ids)]
        typed = await con.fetch(
            "SELECT kind,value FROM task_scope WHERE exploration_id=ANY($1::bigint[]) AND kind IS NOT NULL "
            "AND kind NOT IN ('company', 'asset_mode')", task_ids)
        rows += [{"scope_rules": [{"kind": row["kind"], "value": row["value"]}]}
                 for row in typed]
        company = await con.fetch(
            "SELECT cs.kind,cs.value FROM task_scope ts JOIN company_scope cs "
            "ON cs.company_id=ts.company_id WHERE ts.exploration_id=ANY($1::bigint[]) AND ts.kind='company'",
            task_ids)
        rows += [{"scope_rules": [{"kind": row["kind"], "value": row["value"]}]}
                 for row in company]
        return ScopePolicy.from_rows(rows)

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
                await con.execute(
                    "INSERT INTO task_scope(exploration_id,kind,domain,net,value,source) "
                    "VALUES($1,$2,$3,$4,$5,'manual') ON CONFLICT DO NOTHING",
                    self.exp_id, rule.kind,
                    rule.value if rule.kind in ("root_domain", "subdomain") else None,
                    rule.value if rule.kind in ("ip", "cidr") else None, rule.value)
        return f"scope asset #{aid} ({rule.kind}={rule.value})"
