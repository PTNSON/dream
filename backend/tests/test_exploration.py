"""Behavioral tests against PostgreSQL; only DREAM_TEST_PG_DSN is used.

Each test creates and drops its own randomly named schema, never public tables.
Point the DSN at a dedicated test database (see tests/README.md).
"""
import os
import unittest
import uuid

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
        await self.store.add_task_scope("url", "https://example.test")
        target = (await self.store.campaign_target())["id"]
        self.exposure = (await self.store.add_exposure(target, "https://example.test/a", asset_type="endpoint"))["id"]
        self.intent = await self.store.add_intent("check endpoint a", exposure_id=self.exposure)

    async def edges(self):
        async with self.pool.acquire() as con:
            return {tuple(r) for r in await con.fetch(
                "SELECT src_id, rel, dst_id FROM exploration_edges WHERE exploration_id=$1",
                self.store.exp_id)}

    async def counts(self):
        async with self.pool.acquire() as con:
            return tuple([await con.fetchval(f"SELECT count(*) FROM {table}") for table in (
                "exploration_nodes", "exploration_edges")]) + tuple(await con.fetchrow(
                "SELECT test_status, findings_count FROM asm_exposures WHERE id=$1", self.exposure))

    async def test_results_under_foreign_or_non_intent_nodes_leave_no_partial_writes(self):
        other = await Store.create_task(self.pool, "another task")
        other_intent = await other.add_intent("other intent")
        goal = await self.store.add_goal("not an intent")
        for write in (self.store.record_fact, self.store.report_finding):
            for intent in (other_intent, goal, 999999999):
                with self.subTest(write=write.__name__, intent=intent):
                    before = await self.counts()
                    with self.assertRaisesRegex(ValueError, "not an intent in this task"):
                        await write(intent, "invalid")
                    self.assertEqual(await self.counts(), before)

    async def test_rejected_finding_rolls_back_node_edges_and_exposure_status(self):
        before = await self.counts()
        with self.assertRaises(ValueError):  # evidence binding fails after the node + exposure writes
            await self.store.report_finding(self.intent, "must roll back",
                                            traffic_refs=[{"traffic_id": 999999999, "role": "proof"}])
        self.assertEqual(await self.counts(), before)
        self.assertEqual(before[2:], ("queued", 0))
        await self.store.report_finding(self.intent, "kept")
        self.assertEqual((await self.counts())[2:], ("exploited", 1))

    async def test_derived_from_fact_to_intent_spawns_and_yields_unchanged(self):
        goal = await self.store.add_goal("goal")
        fact = await self.store.record_fact(self.intent, "upstream")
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
