"""Web ASM storage and scoring. PostgreSQL tests use only DREAM_TEST_PG_DSN and a throwaway schema."""
import itertools
import os
import unittest
import uuid

import asyncpg

from dream.asm.scoring import ASSET_TYPES, normalize_identifier, score_exposure
from dream.storage import Store
from dream.storage.db import _SCHEMA, _init_connection


class IdentifierTests(unittest.TestCase):
    def test_same_endpoint_observations_merge(self):
        same = ["HTTP://Juice:80/rest/products/search?q=apple#top",
                "http://juice/rest/products/search/?q=banana",
                "juice/rest/products/search?q="]
        self.assertEqual({normalize_identifier(u) for u in same}, {"http://juice/rest/products/search?q"})

    def test_path_case_query_names_and_ports_are_significant(self):
        self.assertNotEqual(normalize_identifier("http://juice/FTP"), normalize_identifier("http://juice/ftp"))
        self.assertEqual(normalize_identifier("http://juice:3000/a?b=1&a=2&b=3"), "http://juice:3000/a?a&b")
        self.assertEqual(normalize_identifier("https://juice:443/"), "https://juice/")

    def test_rejects_non_http_and_userinfo(self):
        for bad in ("ftp://juice/x", "http://user:pw@juice/", "", "http://juice/a b"):
            with self.assertRaises(ValueError):
                normalize_identifier(bad)


class ScoreTests(unittest.TestCase):
    def test_every_combination_stays_within_bounds(self):
        for asset_type, auth, n in itertools.product(ASSET_TYPES, (True, False, None), (0, 1, 3, 20)):
            score, factors = score_exposure(asset_type=asset_type, identifier="http://j/admin/.env",
                                            auth_required=auth, params=[f"p{i}" for i in range(n)])
            self.assertTrue(0 <= score <= 100)
            self.assertEqual(score, min(100, sum(f["points"] for f in factors)))

    def test_exposed_unauthenticated_secret_outranks_static_bundle(self):
        env, _ = score_exposure(asset_type="exposed_file", identifier="http://j/.env",
                                auth_required=False, params=[])
        js, _ = score_exposure(asset_type="static_asset", identifier="http://j/main.js",
                               auth_required=None, params=[])
        self.assertEqual((env, js), (85, 5))

    def test_unknown_asset_type_is_rejected(self):
        with self.assertRaises(ValueError):
            score_exposure(asset_type="router", identifier="http://j/", auth_required=None, params=[])


@unittest.skipUnless(os.environ.get("DREAM_TEST_PG_DSN"), "set a dedicated DREAM_TEST_PG_DSN")
class AsmStoreTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.schema = "dream_asm_test_" + uuid.uuid4().hex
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
        self.store = await Store.create_task(self.pool, "asm regression")
        self.target = await self.store.upsert_asm_target("juice", "http://juice:3000/some/path")

    async def exposure(self, exposure_id):
        async with self.pool.acquire() as con:
            return dict(await con.fetchrow("SELECT * FROM asm_exposures WHERE id=$1", exposure_id))

    async def test_target_scope_defaults_to_origin_and_rejects_malformed_rules(self):
        async with self.pool.acquire() as con:
            row = await con.fetchrow("SELECT base_url, scope_rules FROM asm_targets WHERE id=$1", self.target)
        self.assertEqual(row["base_url"], "http://juice:3000")
        self.assertEqual(row["scope_rules"], [{"kind": "url", "value": "http://juice:3000"}])
        same = await self.store.upsert_asm_target("juice shop", "http://juice:3000")
        self.assertEqual(same, self.target)
        for bad in ([], [{"kind": "url"}], [{"kind": "planet", "value": "x"}], ["http://juice"]):
            with self.assertRaises(ValueError):
                await self.store.upsert_asm_target("juice", "http://juice:3000", bad)

    async def test_reobservation_merges_and_keeps_progress_and_source(self):
        first = await self.store.add_exposure(self.target, "http://juice:3000/rest/user/login?email=a",
                                              asset_type="auth_surface", method="post", params=["email"],
                                              source="agent_runtime")
        self.assertTrue(first["created"])
        self.assertTrue(await self.store.set_exposure_status(first["id"], "queued"))
        again = await self.store.add_exposure(self.target, "HTTP://JUICE:3000/rest/user/login/?email=b",
                                              asset_type="auth_surface", method="POST",
                                              params=["email", "password"], auth_required=False)
        self.assertEqual((again["id"], again["created"]), (first["id"], False))
        row = await self.exposure(first["id"])
        self.assertEqual((row["source"], row["test_status"], row["params"]),
                         ("agent_runtime", "queued", ["email", "password"]))
        self.assertEqual(row["exposure_score"], again["exposure_score"])
        self.assertGreater(again["exposure_score"], first["exposure_score"])

    async def test_status_rules_protect_findings_and_operator_ignore(self):
        x = (await self.store.add_exposure(self.target, "http://juice:3000/ftp", asset_type="exposed_file"))["id"]
        for status in ("queued", "testing", "tested"):
            self.assertTrue(await self.store.set_exposure_status(x, status))
        self.assertTrue(await self.store.record_exposure_finding(x))
        self.assertTrue(await self.store.record_exposure_finding(x))
        self.assertFalse(await self.store.set_exposure_status(x, "tested"))
        row = await self.exposure(x)
        self.assertEqual((row["test_status"], row["findings_count"]), ("exploited", 2))
        self.assertTrue(await self.store.set_exposure_status(x, "ignored"))
        self.assertFalse(await self.store.set_exposure_status(x, "queued"))
        self.assertTrue(await self.store.set_exposure_status(x, "untested"))
        with self.assertRaises(ValueError):
            await self.store.set_exposure_status(x, "pwned")

    async def test_campaign_coverage_counts_tested_and_exploited_but_not_ignored(self):
        ids = [(await self.store.add_exposure(self.target, f"http://juice:3000/p{i}", asset_type="endpoint"))["id"]
               for i in range(4)]
        self.assertEqual((await self.store.graph_overview())["coverage"], {"in_scope": 4, "tested": 0, "pct": 0.0})
        await self.store.set_exposure_status(ids[0], "tested")
        await self.store.record_exposure_finding(ids[1])
        await self.store.set_exposure_status(ids[2], "ignored")
        self.assertEqual((await self.store.graph_overview())["coverage"], {"in_scope": 3, "tested": 2, "pct": 66.7})

    async def test_campaigns_cannot_touch_each_others_exposures(self):
        x = (await self.store.add_exposure(self.target, "http://juice:3000/metrics", asset_type="api_doc"))["id"]
        other = await Store.create_task(self.pool, "other campaign")
        self.assertFalse(await other.set_exposure_status(x, "ignored"))
        self.assertFalse(await other.record_exposure_finding(x))
        self.assertEqual(await other.list_exposures(), [])
        self.assertEqual((await self.exposure(x))["test_status"], "untested")

    async def test_manual_scan_without_campaign_dedups(self):
        manual = Store(self.pool, None)
        a = await manual.add_exposure(self.target, "http://juice:3000/api-docs", asset_type="api_doc")
        b = await manual.add_exposure(self.target, "http://juice:3000/api-docs/", asset_type="api_doc")
        self.assertEqual((a["id"], b["created"]), (b["id"], False))
        self.assertEqual(len(await manual.list_exposures()), 1)
        self.assertEqual(await self.store.list_exposures(), [])

    async def test_list_filters_and_orders_by_risk(self):
        add = self.store.add_exposure
        low = (await add(self.target, "http://juice:3000/main.js", asset_type="static_asset"))["id"]
        high = (await add(self.target, "http://juice:3000/.env", asset_type="exposed_file",
                          auth_required=False, tech_stack=["Express"]))["id"]
        mid = (await add(self.target, "http://juice:3000/api/Products", asset_type="api_route",
                         tech_stack=["Express", "Angular"]))["id"]
        self.assertEqual([r["id"] for r in await self.store.list_exposures()], [high, mid, low])
        self.assertEqual([r["id"] for r in await self.store.list_exposures(tech="Angular")], [mid])
        self.assertEqual([r["id"] for r in await self.store.list_exposures(min_score=50)], [high])
        await self.store.set_exposure_status(high, "tested")
        self.assertEqual([r["id"] for r in await self.store.list_exposures(test_status="untested")], [mid, low])
        for bad in ({"limit": 0}, {"min_score": 101}, {"test_status": "done"}):
            with self.assertRaises(ValueError):
                await self.store.list_exposures(**bad)

    async def test_invalid_exposure_input_is_rejected_before_write(self):
        bad_inputs = [
            {"url": "ftp://juice/x", "asset_type": "endpoint"},
            {"url": "http://juice:3000/x", "asset_type": "router"},
            {"url": "http://juice:3000/x", "asset_type": "endpoint", "method": "GET /"},
            {"url": "http://juice:3000/x", "asset_type": "endpoint", "source": "scanner"},
            {"url": "http://juice:3000/x", "asset_type": "endpoint", "params": "q"},
            {"url": "http://juice:3000/x", "asset_type": "endpoint", "auth_required": "no"},
        ]
        for kwargs in bad_inputs:
            with self.assertRaises(ValueError, msg=kwargs):
                await self.store.add_exposure(self.target, **kwargs)
        async with self.pool.acquire() as con:
            self.assertEqual(await con.fetchval("SELECT count(*) FROM asm_exposures"), 0)

    async def test_snapshot_and_latest_drift_round_trip(self):
        first = await self.store.start_asm_snapshot(self.target, "quick-web-surface")
        await self.store.finish_asm_snapshot(first, "completed", [{"identifier": "http://juice:3000/a", "method": "GET"}])
        second = await self.store.start_asm_snapshot(self.target, "quick-web-surface")
        await self.store.finish_asm_snapshot(second, "partial", [], error="scanner timed out")
        changes = [{"identifier": "http://juice:3000/a", "method": "GET", "change": "removed"},
                   {"identifier": "http://juice:3000/b", "method": "GET", "change": "added", "detail": {"score": 10}}]
        self.assertEqual(await self.store.record_drifts(self.target, second, first, changes), 2)
        latest = await self.store.list_drifts(self.target)
        self.assertEqual([(d["change"], d["previous_snapshot_id"]) for d in latest],
                         [("added", first), ("removed", first)])
        with self.assertRaises(ValueError):
            await self.store.record_drifts(self.target, second, first, [{"identifier": "x", "method": "GET", "change": "moved"}])
        with self.assertRaises(ValueError):
            await self.store.finish_asm_snapshot(second, "running", [])
