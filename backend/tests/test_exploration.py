"""Behavioral tests against PostgreSQL; only DREAM_TEST_PG_DSN is used.

Each test creates and drops its own randomly named schema, never public tables.
Point the DSN at a dedicated test database (see tests/README.md).
"""
import os
import unittest
import uuid
from unittest.mock import patch

import asyncpg

from dream.storage import Store
from dream.storage.db import _SCHEMA, _init_connection


@unittest.skipUnless(os.environ.get("DREAM_TEST_PG_DSN"), "set a dedicated DREAM_TEST_PG_DSN")
class ExplorationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.schema = "dream_graph_test_" + uuid.uuid4().hex
        self.admin = await asyncpg.connect(os.environ["DREAM_TEST_PG_DSN"])
        self.addAsyncCleanup(self.admin.close)
        await self.admin.execute(f'CREATE SCHEMA "{self.schema}"')
        self.addAsyncCleanup(self.admin.execute, f'DROP SCHEMA "{self.schema}" CASCADE')

        async def init(con):
            await _init_connection(con)
            await con.execute(f'SET search_path TO "{self.schema}", pg_catalog')

        self.pool = await asyncpg.create_pool(
            os.environ["DREAM_TEST_PG_DSN"], init=init, min_size=1, max_size=2,
            # asyncpg resets search_path when returning a connection to the pool.
            server_settings={"search_path": f'"{self.schema}", pg_catalog'},
        )
        self.addAsyncCleanup(self.pool.close)
        async with self.pool.acquire() as con:
            await con.execute(_SCHEMA)
        self.store = await Store.create_task(self.pool, "graph regression")
        await self.store.add_task_scope("root_domain", "example.test")
        self.assets = [await self.store.insert_asset(
            "endpoint", {"url": f"https://example.test/{name}"}, owner_node=None,
        ) for name in ("a", "b", "c")]
        self.intent = await self.store.add_intent("check three endpoints", self.assets)

    async def anchors(self, node_id):
        async with self.pool.acquire() as con:
            return [r["asset_id"] for r in await con.fetch(
                "SELECT asset_id FROM exploration_anchors WHERE node_id=$1 ORDER BY asset_id", node_id)]

    async def edges(self):
        async with self.pool.acquire() as con:
            return {tuple(r) for r in await con.fetch(
                "SELECT src_id, rel, dst_id FROM exploration_edges WHERE exploration_id=$1",
                self.store.exp_id)}

    async def counts(self):
        async with self.pool.acquire() as con:
            return tuple([await con.fetchval(f"SELECT count(*) FROM {table}") for table in (
                "exploration_nodes", "exploration_edges", "exploration_anchors")])

    async def assert_coverage(self, tested, total=6):
        overview = await self.store.graph_overview()
        self.assertEqual(overview["coverage"], {
            "in_scope": total, "tested": tested,
            "pct": round(tested / total * 100, 1) if total else 0.0,
        })

    async def test_only_fact_anchors_mark_selected_assets_tested(self):
        await self.assert_coverage(0)
        fact = await self.store.record_fact(self.intent, "A concluded", asset_ids=[self.assets[0]])
        self.assertEqual(await self.anchors(fact), self.assets[:1])
        await self.assert_coverage(1)
        finding = await self.store.report_finding(
            self.intent, "B issue", asset_ids=[self.assets[1], self.assets[1]])
        self.assertEqual(await self.anchors(finding), self.assets[1:2])
        await self.assert_coverage(1)
        # Multiple facts on one asset count once; C remains untested.
        fact2 = await self.store.record_fact(self.intent, "A more detail", asset_ids=[self.assets[0]] * 2)
        await self.assert_coverage(1)
        self.assertEqual(await self.store.facts_yielded(self.intent), [fact, fact2])
        edges = await self.edges()
        self.assertIn((self.intent, "yields", fact), edges)
        self.assertIn((self.intent, "yields", finding), edges)
        self.assertEqual((await self.store._source_intent(finding))["id"], self.intent)

    async def test_omitted_none_and_empty_never_inherit_even_single_asset_intent(self):
        single = await self.store.add_intent("only A", self.assets[:1])
        for write in (self.store.record_fact, self.store.report_finding):
            for intent in (self.intent, single):
                for kwargs in ({}, {"asset_ids": None}, {"asset_ids": []}):
                    with self.subTest(write=write.__name__, intent=intent, kwargs=kwargs):
                        nid = await write(intent, "legacy/unassociated result", **kwargs)
                        self.assertEqual(await self.anchors(nid), [])
        await self.assert_coverage(0)

    async def test_invalid_assets_and_intents_leave_no_partial_writes(self):
        other = await Store.create_task(self.pool, "another task")
        other_intent = await other.add_intent("other intent")
        foreign_asset = await other.insert_asset(
            "endpoint", {"url": "https://example.test/foreign"}, owner_node=other_intent)
        unassociated = await self.store.insert_asset(
            "endpoint", {"url": "https://example.test/unassociated"}, owner_node=None)
        goal = await self.store.add_goal("not an intent")
        for write in (self.store.record_fact, self.store.report_finding):
            for ids in ([0], [-1], [True], ["bad"], [1.5], [2**63], "bad", [None],
                        [999999999], [foreign_asset], [unassociated],
                        [self.assets[0], foreign_asset]):
                with self.subTest(write=write.__name__, ids=ids):
                    before = await self.counts()
                    with self.assertRaisesRegex(ValueError, "asset_ids"):
                        await write(self.intent, "invalid", asset_ids=ids)
                    self.assertEqual(await self.counts(), before)
            for intent in (other_intent, goal, 999999999):
                with self.subTest(write=write.__name__, intent=intent):
                    before = await self.counts()
                    with self.assertRaisesRegex(ValueError, "not an intent in this task"):
                        await write(intent, "invalid", asset_ids=self.assets[:1])
                    self.assertEqual(await self.counts(), before)
        await self.assert_coverage(0, total=8)

    async def test_task_assets_scope_members_and_new_discoveries_are_accepted(self):
        # Results may concern another intent's asset in this task, not just the source intent.
        empty_intent = await self.store.add_intent("discovery")
        discovered = await self.store.insert_asset(
            "endpoint", {"url": "https://example.test/new"}, owner_node=empty_intent)
        fact = await self.store.record_fact(self.intent, "new result", asset_ids=[discovered])
        self.assertEqual(await self.anchors(fact), [discovered])
        finding = await self.store.report_finding(empty_intent, "existing A", asset_ids=self.assets[:1])
        self.assertEqual(await self.anchors(finding), self.assets[:1])
        async with self.pool.acquire() as con:
            scope_id = await con.fetchval(
                "SELECT asset_id FROM task_scope WHERE exploration_id=$1 AND asset_id IS NOT NULL", self.store.exp_id)
        scoped = await self.store.record_fact(empty_intent, "scope result", asset_ids=[scope_id])
        self.assertEqual(await self.anchors(scoped), [scope_id])
        await self.assert_coverage(2, total=7)

    async def test_anchor_failure_rolls_back_node_yields_and_all_anchors(self):
        for write in (self.store.record_fact, self.store.report_finding):
            anchor = self.store._anchor

            async def fail_second(con, nid, aid):
                await anchor(con, nid, aid)
                if aid == self.assets[1]:
                    raise RuntimeError("simulated anchor failure")

            before = await self.counts()
            with patch.object(self.store, "_anchor", side_effect=fail_second):
                with self.assertRaisesRegex(RuntimeError, "anchor failure"):
                    await write(self.intent, "must rollback", asset_ids=self.assets[:2])
            self.assertEqual(await self.counts(), before)
        await self.assert_coverage(0)

    async def test_worker_tools_write_real_anchors_and_reject_without_notifications(self):
        from dream.tools.graph import make_worker_graph_tools

        notifications = []
        tools = {t.name: t for t in make_worker_graph_tools(
            self.store, self.intent, "worker-test", on_finding=notifications.append)}
        fact = await tools["record_fact"].ainvoke({"summary": "A", "asset_ids": self.assets[:1]})
        self.assertTrue(fact.startswith("fact #"), fact)
        await self.assert_coverage(1)
        finding = await tools["report_finding"].ainvoke({"title": "B", "asset_ids": self.assets[1:2]})
        self.assertTrue(finding.startswith("finding #"), finding)
        self.assertEqual(notifications, ["B"])
        await self.assert_coverage(1)
        before = await self.counts()
        for name, args in (("record_fact", {"summary": "invalid"}),
                           ("report_finding", {"title": "invalid"})):
            result = await tools[name].ainvoke({**args, "asset_ids": [999999999]})
            self.assertTrue(result.startswith("[rejected]"), result)
        self.assertEqual(await self.counts(), before)
        self.assertEqual(notifications, ["B"])
        async with self.pool.acquire() as con:
            self.assertEqual(await con.fetchval("SELECT count(*) FROM activity"), 2)

    async def test_coverage_unions_scope_matching_and_task_anchored_assets(self):
        outside = await self.store.insert_asset(
            "endpoint", {"url": "https://outside.test/path"}, owner_node=self.intent)
        subdomain = await self.store.insert_asset(
            "endpoint", {"url": "https://sub.example.test/path"}, owner_node=self.intent)
        other = await Store.create_task(self.pool, "other")
        other_intent = await other.add_intent("other")
        await other.insert_asset(
            "endpoint", {"url": "https://example.test/other"}, owner_node=other_intent)
        await self.store.record_fact(self.intent, "outside result", asset_ids=[outside])
        await self.assert_coverage(1, total=11)
        await self.store.report_finding(self.intent, "subdomain result", asset_ids=[subdomain])
        await self.assert_coverage(1, total=11)

    async def test_derived_from_fact_to_intent_spawns_and_yields_unchanged(self):
        goal = await self.store.add_goal("goal")
        fact = await self.store.record_fact(self.intent, "upstream", asset_ids=self.assets[:1])
        async with self.pool.acquire() as con:
            begin = await con.fetchval(
                "SELECT id FROM exploration_nodes WHERE exploration_id=$1 AND kind='begin'",
                self.store.exp_id)
        child = await self.store.add_intent("follow fact", parent_ids=[fact, goal, self.intent, begin])
        self.assertEqual(await self.edges(), {
            (self.intent, "yields", fact), (fact, "derived_from", child),
            (goal, "spawns", child), (self.intent, "spawns", child), (begin, "spawns", child),
        })

    async def test_migration_repairs_legacy_conflicts_and_is_idempotent(self):
        fact = await self.store.record_fact(self.intent, "source")
        child = await self.store.add_intent("child")
        already_correct = await self.store.add_intent("correct", parent_ids=[fact])
        finding = await self.store.report_finding(self.intent, "not a fact")
        other = await Store.create_task(self.pool, "other task")
        foreign_fact = await other.record_fact(0, "foreign fact")
        async with self.pool.acquire() as con:
            for src, dst in ((child, fact), (already_correct, fact),
                             (child, finding), (fact, finding), (child, foreign_fact)):
                await con.execute(
                    "INSERT INTO exploration_edges(exploration_id,src_id,dst_id,rel,created_at) "
                    "VALUES($1,$2,$3,'derived_from','2020-01-01 UTC')",
                    self.store.exp_id, src, dst)
            before = await con.fetch(
                "SELECT * FROM exploration_edges ORDER BY exploration_id,src_id,rel,dst_id")
            await con.execute(_SCHEMA)
            once = await con.fetch(
                "SELECT * FROM exploration_edges ORDER BY exploration_id,src_id,rel,dst_id")
            await con.execute(_SCHEMA)
            twice = await con.fetch(
                "SELECT * FROM exploration_edges ORDER BY exploration_id,src_id,rel,dst_id")
        self.assertEqual(once, twice)
        edges = await self.edges()
        self.assertIn((fact, "derived_from", child), edges)
        self.assertIn((fact, "derived_from", already_correct), edges)
        self.assertNotIn((child, "derived_from", fact), edges)
        self.assertNotIn((already_correct, "derived_from", fact), edges)
        # Ambiguous kinds and cross-task anomalies survive byte-for-byte, as do yields.
        for row in before:
            if row["rel"] != "derived_from" or (row["src_id"], row["dst_id"]) not in (
                (child, fact), (already_correct, fact),
            ):
                self.assertIn(row, once)
        legacy = next(r for r in before if r["src_id"] == child and r["dst_id"] == fact)
        repaired = next(r for r in once if r["src_id"] == fact and r["dst_id"] == child)
        self.assertEqual(legacy["created_at"], repaired["created_at"])


if __name__ == "__main__":
    unittest.main()
