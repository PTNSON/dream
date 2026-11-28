"""T6 closed loop on isolated PostgreSQL: attack surface -> exploit branch -> worker -> exposure status,
plus runtime surface registration. Real storage and tool functions; no model or network."""
import os
import unittest
import uuid

import asyncpg

from dream.storage import Store
from dream.storage.db import _SCHEMA, _init_connection
from dream.tools.graph import make_planner_tools, make_worker_graph_tools

BASE = "http://juice:3000"


def tool(tools, name):
    return next(t for t in tools if t.name == name).coroutine


@unittest.skipUnless(os.environ.get("DREAM_TEST_PG_DSN"), "set a dedicated DREAM_TEST_PG_DSN")
class AsmLoopTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.schema = "dream_asm_loop_" + uuid.uuid4().hex
        self.admin = await asyncpg.connect(os.environ["DREAM_TEST_PG_DSN"])
        self.addAsyncCleanup(self.admin.close)
        await self.admin.execute(f'CREATE SCHEMA "{self.schema}"')
        self.addAsyncCleanup(self.admin.execute, f'DROP SCHEMA "{self.schema}" CASCADE')

        async def init(con):
            await _init_connection(con)
            await con.execute(f'SET search_path TO "{self.schema}", pg_catalog')

        self.pool = await asyncpg.create_pool(
            os.environ["DREAM_TEST_PG_DSN"], init=init, min_size=1, max_size=2,
            server_settings={"search_path": f'"{self.schema}", pg_catalog'})
        self.addAsyncCleanup(self.pool.close)
        async with self.pool.acquire() as con:
            await con.execute(_SCHEMA)
        self.store = await Store.create_task(self.pool, "loop")
        await self.store.add_task_scope("url", BASE)
        self.target = (await self.store.campaign_target())["id"]
        add = self.store.add_exposure
        self.env = (await add(self.target, BASE + "/.env", asset_type="exposed_file", auth_required=False))["id"]
        self.login = (await add(self.target, BASE + "/rest/user/login", asset_type="auth_surface",
                                method="POST", params=["email", "password"]))["id"]
        self.js = (await add(self.target, BASE + "/main.js", asset_type="static_asset"))["id"]

    async def exposure(self, exposure_id):
        async with self.pool.acquire() as con:
            return dict(await con.fetchrow("SELECT * FROM asm_exposures WHERE id=$1", exposure_id))

    async def node(self, node_id):
        async with self.pool.acquire() as con:
            return dict(await con.fetchrow("SELECT * FROM exploration_nodes WHERE id=$1", node_id))

    async def test_branch_claim_finding_marks_exposure_exploited(self):
        intent = await self.store.add_intent("exploit login SQLi", exposure_id=self.login)
        node = await self.node(intent)
        self.assertEqual(node["exposure_id"], self.login)
        self.assertEqual(node["payload"]["exposure"]["params"], ["email", "password"])
        self.assertEqual((await self.exposure(self.login))["test_status"], "queued")
        claimed = await self.store.claim_next("w1")
        self.assertEqual((claimed["id"], claimed["exposure_id"]), (intent, self.login))
        self.assertEqual((await self.exposure(self.login))["test_status"], "testing")
        fact = await self.store.record_fact(intent, "login accepts a quote")
        finding = await self.store.report_finding(intent, "SQL injection in login", severity="high")
        self.assertEqual(((await self.node(fact))["exposure_id"], (await self.node(finding))["exposure_id"]),
                         (self.login, self.login))
        self.assertTrue(await self.store.cas_intent_state(intent, "running", "done"))
        x = await self.exposure(self.login)
        self.assertEqual((x["test_status"], x["findings_count"]), ("exploited", 1))  # done does not downgrade it

    async def test_clean_branch_is_tested_and_failed_branch_returns_to_queue(self):
        clean = await self.store.add_intent("check .env", exposure_id=self.env)
        await self.store.claim_next("w1")
        self.assertTrue(await self.store.cas_intent_state(clean, "running", "done"))
        self.assertEqual((await self.exposure(self.env))["test_status"], "tested")
        stuck = await self.store.add_intent("try main.js", exposure_id=self.js)
        await self.store.claim_next("w1")
        self.assertTrue(await self.store.cas_intent_state(stuck, "running", "blocked", "network down"))
        self.assertEqual((await self.exposure(self.js))["test_status"], "untested")

    async def test_ignored_or_foreign_exposures_cannot_be_branched(self):
        await self.store.set_exposure_status(self.js, "ignored")
        with self.assertRaises(ValueError):
            await self.store.add_intent("ignored", exposure_id=self.js)
        other = await Store.create_task(self.pool, "other campaign")
        with self.assertRaises(ValueError):
            await other.add_intent("foreign", exposure_id=self.env)
        planner = make_planner_tools(self.store)
        self.assertIn("[rejected]", await tool(planner, "add_intent")(summary="x", exposure_id=self.js))

    async def test_pivot_from_a_finding_chains_to_the_next_branch(self):
        first = await self.store.add_intent("exploit login", exposure_id=self.login)
        finding = await self.store.report_finding(first, "admin JWT obtained")
        pivot = await self.store.add_intent("use admin JWT on /.env", parent_ids=[finding], exposure_id=self.env)
        async with self.pool.acquire() as con:
            rels = {r["rel"] for r in await con.fetch(
                "SELECT rel FROM exploration_edges WHERE src_id=$1 AND dst_id=$2", finding, pivot)}
        self.assertEqual(rels, {"derived_from", "chains_to"})

    async def test_planner_sees_riskiest_untested_surface_and_new_drifts(self):
        snap = await self.store.start_asm_snapshot(self.target, "quick-web-surface")
        await self.store.finish_asm_snapshot(snap, "completed", [])
        await self.store.record_drifts(self.target, snap, None, [
            {"identifier": BASE + "/rest/user/login", "method": "POST", "change": "added"}])
        surface = (await self.store.graph_overview())["attack_surface"]
        self.assertEqual(surface["total"], 3)
        self.assertEqual([x["id"] for x in surface["untested_top"]], [self.env, self.login, self.js])
        self.assertEqual([x["id"] for x in surface["new_drifts"]], [self.login])
        self.assertIn("unauthenticated", surface["untested_top"][0]["risk_factors"])
        await self.store.add_intent("x", exposure_id=self.env)
        surface = (await self.store.graph_overview())["attack_surface"]
        self.assertEqual((surface["by_status"], [x["id"] for x in surface["untested_top"]]),
                         ({"queued": 1, "untested": 2}, [self.login, self.js]))
        listed = await tool(make_planner_tools(self.store), "list_attack_surface")(test_status="", min_score=20)
        self.assertEqual([x["id"] for x in listed], [self.env, self.login])
        self.assertEqual(listed[0]["risk_factors"][0], "asset_type:exposed_file")

    async def test_worker_registers_new_in_scope_surface_for_the_planner(self):
        intent = await self.store.add_intent("explore basket API")
        worker = make_worker_graph_tools(self.store, intent, "w1")
        register = tool(worker, "register_surface_exposure")
        created = await register(url=BASE + "/rest/basket/1?id=1", asset_type="api_route", params=["id"],
                                 auth_required=False)
        self.assertIn("registered", created)
        again = await register(url=BASE + "/rest/basket/1?id=2", asset_type="api_route")
        self.assertIn("already on the surface", again)
        for url in ("http://evil.test/x", "https://juice:3000/x", "ftp://juice:3000/x"):
            self.assertIn("[rejected]", await register(url=url), url)
        self.assertIn("[rejected]", await register(url=BASE + "/x", asset_type="router"))
        rows = await self.store.list_exposures(test_status="untested")
        runtime = [r for r in rows if r["source"] == "agent_runtime"]
        self.assertEqual([(r["identifier"], r["exposure_score"]) for r in runtime],
                         [(BASE + "/rest/basket/1?id", 52)])
        orphan = await Store.create_task(self.pool, "no target")
        orphan_tools = make_worker_graph_tools(orphan, await orphan.add_intent("x"), "w2")
        self.assertIn("no attack-surface target", await tool(orphan_tools, "register_surface_exposure")(url=BASE + "/a"))
