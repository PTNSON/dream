"""Roadmap regressions against an isolated PostgreSQL schema; no target/provider calls."""
import os
import unittest
import uuid
from unittest.mock import patch

import asyncpg
import httpx
from fastapi import FastAPI

from dream.engine.engine import Engine, _infrastructure_failure
from dream.graph_reader import GraphReader
from dream.storage import Store
from dream.storage.companies import CompanyService
from dream.storage.db import _SCHEMA, _init_connection
from dream.task_manager import TaskQueue
from dream.tools.graph import make_planner_tools
from api.asset_management import router as asset_router
from api.tasks import router as task_router


@unittest.skipUnless(os.environ.get("DREAM_TEST_PG_DSN"), "set dedicated DREAM_TEST_PG_DSN")
class AssetRoadmapTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.schema = "dream_asset_roadmap_" + uuid.uuid4().hex
        self.admin = await asyncpg.connect(os.environ["DREAM_TEST_PG_DSN"])
        await self.admin.execute(f'CREATE SCHEMA "{self.schema}"')
        self.pool = await asyncpg.create_pool(os.environ["DREAM_TEST_PG_DSN"],
            init=_init_connection, min_size=1, max_size=3,
            server_settings={"search_path": f'"{self.schema}", pg_catalog'})
        async with self.pool.acquire() as con:
            await con.execute(_SCHEMA)

    async def asyncTearDown(self):
        await self.pool.close()
        await self.admin.execute(f'DROP SCHEMA "{self.schema}" CASCADE')
        await self.admin.close()

    async def test_shared_discovery_stays_untested_until_local_fact(self):
        task = await Store.create_task(self.pool, "inspect example.test")
        await task.add_task_scope("root_domain", "example.test")
        other = await Store.create_task(self.pool, "other")
        intent = await other.add_intent("discover")
        endpoint = await other.insert_asset("endpoint", {"url": "https://api.example.test/v1", "method": "GET"}, intent)
        await other.insert_asset("service", {"url": "https://empty.example.test"}, intent)
        await other.record_fact(intent, "other task tested the endpoint", asset_ids=[endpoint])
        overview = await task.graph_overview()
        self.assertGreater(overview["coverage"]["in_scope"], 2)
        self.assertEqual(overview["coverage"]["tested"], 0)
        self.assertEqual(overview["untested_total"], overview["coverage"]["in_scope"])
        self.assertTrue(any("empty.example.test" in s["key"] for s in overview["services_without_endpoints"]))
        page = await task.list_untested_assets(page=1, page_size=2, asset_type="endpoint")
        self.assertEqual(page["total"], 1)
        self.assertEqual(page["assets"][0]["id"], endpoint)
        self.assertFalse(page["assets"][0]["tested"])
        self.assertIn("list_untested_assets", {tool.name for tool in make_planner_tools(task)})
        own = await task.add_intent("test endpoint", [endpoint])
        await task.report_finding(own, "finding without fact", asset_ids=[endpoint])
        self.assertEqual((await task.graph_overview())["coverage"]["tested"], 0)
        await task.record_fact(own, "tested", asset_ids=[endpoint])
        self.assertEqual((await task.graph_overview())["coverage"]["tested"], 1)

    async def test_company_attribution_auto_scope_and_source_graph(self):
        companies = CompanyService(self.pool)
        broad = int((await companies.create("Broad"))["id"])
        specific = int((await companies.create("Specific"))["id"])
        await companies.add_scope(broad, "root_domain", "example.test")
        await companies.add_scope(specific, "subdomain", "api.example.test")
        source = await Store.create_task(self.pool, "source")
        await source.add_task_scope("root_domain", "example.test")
        intent = await source.add_intent("discover")
        endpoint = await source.insert_asset("endpoint", {"url": "https://api.example.test/path"}, intent)
        async with self.pool.acquire() as con:
            row = await con.fetchrow("SELECT company_id,company_source FROM assets WHERE id=$1", endpoint)
            self.assertEqual((row["company_id"], row["company_source"]), (specific, "scope"))
            auto = await con.fetch("SELECT kind,value FROM task_scope WHERE exploration_id=$1 AND source='auto'", source.exp_id)
            self.assertEqual([(r["kind"], r["value"]) for r in auto], [("subdomain", "api.example.test")])
        await companies.assign_asset(endpoint, broad)
        await companies.add_scope(specific, "root_domain", "example.test")
        async with self.pool.acquire() as con:
            row = await con.fetchrow("SELECT company_id,company_source FROM assets WHERE id=$1", endpoint)
            self.assertEqual((row["company_id"], row["company_source"]), (broad, "explicit"))
        child = await Store.create_task(self.pool, "child", source_task_ids=[source.exp_id])
        self.assertEqual((await child.scope_policy()).rules, ())  # inherited scope is read-only
        inherited = await child.list_untested_assets(asset_type="endpoint")
        self.assertEqual(inherited["assets"][0]["id"], endpoint)
        self.assertTrue(inherited["assets"][0]["inherited"])
        graph = await GraphReader(self.pool).assets(child.exp_id)
        nodes = {node["id"]: node for node in graph["nodes"]}
        self.assertIn(str(endpoint), nodes)
        self.assertFalse(nodes[str(endpoint)]["tested"])
        self.assertTrue(nodes[str(endpoint)]["inherited"])
        self.assertEqual(nodes[str(endpoint)]["company_name"], "Broad")

    async def test_migration_linking_seed_and_circuit_breaker(self):
        store = await Store.create_task(self.pool, "legacy")
        async with self.pool.acquire() as con:
            asset = await con.fetchval(
                "INSERT INTO assets(type,key,payload) VALUES('root_domain','legacy.test',$1) RETURNING id",
                {"domain": "legacy.test"})
            await con.execute("INSERT INTO task_scope(exploration_id,asset_id,scope_rules) VALUES($1,$2,$3)",
                store.exp_id, asset, [{"kind": "root_domain", "value": "legacy.test"}])
            await con.execute(_SCHEMA)
            await con.execute(_SCHEMA)
            self.assertEqual(await con.fetchval("SELECT count(*) FROM task_scope WHERE exploration_id=$1 AND kind='root_domain'", store.exp_id), 1)
            self.assertEqual(await con.fetchval("SELECT count(*) FROM assets WHERE id=$1", asset), 1)
        company = int((await CompanyService(self.pool).create("Legacy"))["id"])
        task = await TaskQueue(self.pool).create("new task", company_ids=[company], seed_first_intent=True, start=True)
        task_id = int(task["id"])
        async with self.pool.acquire() as con:
            self.assertEqual(await con.fetchval("SELECT count(*) FROM task_scope WHERE exploration_id=$1 AND kind='company'", task_id), 1)
            self.assertEqual(await con.fetchval("SELECT count(*) FROM exploration_nodes WHERE exploration_id=$1 AND kind='intent' AND payload->>'seed_first_intent'='true'", task_id), 1)
        await Store(self.pool, task_id).attach_asset(asset)
        self.assertTrue(any(a["id"] == asset for a in await Store(self.pool, task_id).list_assets()))
        await Store(self.pool, task_id).detach_asset(asset)
        engine = Engine(Store(self.pool, task_id), "new task", lambda *_: [])
        self.assertIn("Target asset details", engine._worker_system(
            {"id": 1, "payload": {"asset_ids": [asset]}},
            [{"id": asset, "type": "root_domain", "key": "legacy.test"}]))
        self.assertTrue(_infrastructure_failure(RuntimeError("429 Too Many Requests")))
        for _ in range(2):
            await engine._record_infrastructure_failure(RuntimeError("402 Payment Required"))
        async with self.pool.acquire() as con:
            self.assertEqual(await con.fetchval("SELECT state FROM task_executions WHERE exploration_id=$1", task_id), "queued")
        await engine._record_infrastructure_failure(RuntimeError("402 Payment Required"))
        async with self.pool.acquire() as con:
            self.assertEqual(await con.fetchval("SELECT state FROM task_executions WHERE exploration_id=$1", task_id), "paused")

    async def test_target_refusal_signal_pauses_without_worker_churn(self):
        task = await TaskQueue(self.pool).create("check target", start=True)
        task_id = int(task["id"])
        store = Store(self.pool, task_id)
        for _ in range(3):
            await store.append_activity("web", "target_unreachable", "http://fixture.test:3000",
                                        "Connection refused")
        engine = Engine(store, "check target", lambda *_: [])
        await engine._check_target_refusals()
        async with self.pool.acquire() as con:
            self.assertEqual(await con.fetchval("SELECT state FROM task_executions WHERE exploration_id=$1", task_id), "paused")

    async def test_authenticated_company_and_scope_api(self):
        app = FastAPI()
        app.state.pool = self.pool
        app.include_router(asset_router)
        app.include_router(task_router)
        with patch.dict(os.environ, {"DREAM_API_TOKEN": "roadmap-test"}):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                         base_url="http://test") as client:
                self.assertEqual((await client.get("/api/companies")).status_code, 401)
                headers = {"Authorization": "Bearer roadmap-test"}
                company = (await client.post("/api/companies", json={"name": "Test Co"}, headers=headers)).json()
                cid = company["id"]
                response = await client.post(f"/api/companies/{cid}/scope",
                    json={"kind": "root_domain", "value": "example.test"}, headers=headers)
                self.assertEqual(response.status_code, 201, response.text)
                created = await client.post("/api/tasks", json={
                    "goal": "test", "company_ids": [cid]}, headers=headers)
                self.assertEqual(created.status_code, 201, created.text)
                task_id = created.json()["id"]
                scope = (await client.get(f"/api/tasks/{task_id}/scope", headers=headers)).json()
                self.assertEqual(scope[0]["kind"], "company")
                response = await client.post(f"/api/tasks/{task_id}/scope",
                    json={"kind": "url", "value": "https://api.example.test"}, headers=headers)
                self.assertEqual(response.status_code, 201, response.text)
                self.assertIn("url", [row["kind"] for row in response.json()])
                scope_id = next(row["id"] for row in response.json() if row["kind"] == "url")
                removed = await client.delete(f"/api/tasks/{task_id}/scope/{scope_id}", headers=headers)
                self.assertEqual(removed.status_code, 200, removed.text)
                updated_scope = (await client.get(f"/api/tasks/{task_id}/scope", headers=headers)).json()
                self.assertNotIn("url", [row["kind"] for row in updated_scope])
                asset = await Store(self.pool, int(task_id)).insert_asset(
                    "endpoint", {"url": "https://api.example.test/x"}, None)
                self.assertEqual((await client.post(f"/api/tasks/{task_id}/assets",
                    json={"asset_id": str(asset)}, headers=headers)).status_code, 201)
                self.assertEqual((await client.delete(f"/api/tasks/{task_id}/assets/{asset}",
                    headers=headers)).status_code, 200)
                self.assertEqual((await client.put(f"/api/assets/{asset}/company",
                    json={"company_id": cid}, headers=headers)).status_code, 200)
