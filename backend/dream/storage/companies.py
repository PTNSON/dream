"""Company ownership of shared assets, independent of task authorization."""
from __future__ import annotations

from ..scope import ScopeRule
from .assets import _company_for_asset
from .base import validate_id


async def insert_task_companies(con, task_id: int, company_ids) -> None:
    if company_ids is None:
        return
    if not isinstance(company_ids, list) or len(company_ids) > 32:
        raise ValueError("company_ids must contain at most 32 company IDs")
    ids = [validate_id(value, "company_id") for value in company_ids]
    if len(set(ids)) != len(ids):
        raise ValueError("company_ids must be distinct")
    if not ids:
        return
    rows = await con.fetch("SELECT id FROM companies WHERE id=ANY($1::bigint[]) FOR KEY SHARE", ids)
    if len(rows) != len(ids):
        raise ValueError("company not found")
    await con.executemany(
        "INSERT INTO task_scope(exploration_id,kind,company_id,value,source) "
        "VALUES($1,'company',$2,$3,'manual') ON CONFLICT DO NOTHING",
        [(task_id, cid, str(cid)) for cid in ids])


class CompanyService:
    def __init__(self, pool):
        self.pool = pool

    async def list(self) -> list[dict]:
        async with self.pool.acquire() as con:
            companies = await con.fetch(
                "SELECT c.id,c.name,c.created_at,count(a.id) AS assets_total "
                "FROM companies c LEFT JOIN assets a ON a.company_id=c.id "
                "GROUP BY c.id ORDER BY lower(c.name),c.id")
            rules = await con.fetch("SELECT id,company_id,kind,value FROM company_scope ORDER BY id")
        return [{**dict(c), "id": str(c["id"]),
                 "scope": [{**dict(r), "id": str(r["id"])} for r in rules if r["company_id"] == c["id"]]}
                for c in companies]

    async def create(self, name: str) -> dict:
        if not isinstance(name, str) or not name.strip() or len(name) > 200 or "\x00" in name:
            raise ValueError("company name must contain 1..200 characters")
        async with self.pool.acquire() as con:
            row = await con.fetchrow("INSERT INTO companies(name) VALUES($1) RETURNING id,name", name.strip())
        return {"id": str(row["id"]), "name": row["name"]}

    async def rename(self, company_id: int, name: str) -> dict:
        validate_id(company_id, "company_id")
        if not isinstance(name, str) or not name.strip() or len(name) > 200 or "\x00" in name:
            raise ValueError("company name must contain 1..200 characters")
        async with self.pool.acquire() as con:
            row = await con.fetchrow("UPDATE companies SET name=$2 WHERE id=$1 RETURNING id,name",
                                     company_id, name.strip())
        if row is None:
            raise ValueError("company not found")
        return {"id": str(row["id"]), "name": row["name"]}

    async def delete(self, company_id: int) -> None:
        validate_id(company_id, "company_id")
        async with self.pool.acquire() as con, con.transaction():
            if not await con.fetchval("DELETE FROM companies WHERE id=$1 RETURNING id", company_id):
                raise ValueError("company not found")
            await con.execute("UPDATE assets SET company_source=NULL WHERE company_id IS NULL")
            await self._rebuild(con)

    async def add_scope(self, company_id: int, kind: str, value: str) -> dict:
        validate_id(company_id, "company_id")
        rule = ScopeRule.parse(kind, value)
        if rule.kind not in ("root_domain", "subdomain", "ip", "cidr"):
            raise ValueError("company scope must be a domain, IP, or CIDR")
        async with self.pool.acquire() as con, con.transaction():
            if not await con.fetchval("SELECT id FROM companies WHERE id=$1 FOR KEY SHARE", company_id):
                raise ValueError("company not found")
            row = await con.fetchrow(
                "INSERT INTO company_scope(company_id,kind,value) VALUES($1,$2,$3) "
                "ON CONFLICT(company_id,kind,value) DO UPDATE SET value=EXCLUDED.value "
                "RETURNING id,kind,value", company_id, rule.kind, rule.value)
            await self._rebuild(con)
        return {**dict(row), "id": str(row["id"])}

    async def remove_scope(self, company_id: int, scope_id: int) -> None:
        validate_id(company_id, "company_id"); validate_id(scope_id, "scope_id")
        async with self.pool.acquire() as con, con.transaction():
            if not await con.fetchval(
                "DELETE FROM company_scope WHERE id=$1 AND company_id=$2 RETURNING id",
                scope_id, company_id):
                raise ValueError("company scope not found")
            await self._rebuild(con)

    async def assign_asset(self, asset_id: int, company_id: int | None) -> None:
        validate_id(asset_id, "asset_id")
        if company_id is not None:
            validate_id(company_id, "company_id")
        async with self.pool.acquire() as con, con.transaction():
            if company_id is not None and not await con.fetchval(
                "SELECT id FROM companies WHERE id=$1 FOR KEY SHARE", company_id):
                raise ValueError("company not found")
            row = await con.fetchrow("UPDATE assets SET company_id=$2,company_source=$3 "
                "WHERE id=$1 RETURNING id,type,payload", asset_id, company_id,
                "explicit" if company_id is not None else None)
            if row is None:
                raise ValueError("asset not found")
            if company_id is None:
                await self._rebuild(con)

    async def _rebuild(self, con) -> None:
        rules = [dict(r) for r in await con.fetch("SELECT company_id,kind,value FROM company_scope")]
        assets = await con.fetch("SELECT id,type,payload FROM assets WHERE company_source IS DISTINCT FROM 'explicit'")
        for asset in assets:
            company_id = _company_for_asset(asset["type"], asset["payload"], rules)
            await con.execute(
                "UPDATE assets SET company_id=$2,company_source=CASE WHEN $2::bigint IS NULL "
                "THEN NULL ELSE 'scope' END WHERE id=$1", asset["id"], company_id)
