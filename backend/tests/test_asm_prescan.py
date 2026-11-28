"""ASM profiles, scanner and pre-scan against a fake Juice-Shop-like site; DB parts use DREAM_TEST_PG_DSN."""
import os
import unittest
import uuid
from dataclasses import replace
from urllib.parse import urlsplit

import asyncpg

from dream.asm.prescan import diff_surface, run_prescan, scoped_fetch
from dream.asm.profiles import list_profiles, load_profile, parse_profile
from dream.asm.scanner import scan_surface
from dream.storage import Store
from dream.storage.db import _SCHEMA, _init_connection

BASE = "http://juice:3000"
INDEX = '<html><app-root ng-version="15.2.1"></app-root><script src="main.js"></script></html>'
MAIN_JS = ('const a="/rest/products/search",b="/api/Users/",c="/rest/user/login",g="/rest/gone";'
           'const r={path:"/administration"};x="//evil.example/steal";y="/localhost:8080/admin";')


class FakeSite:
    """Every unknown path answers 200 + index.html, like a single-page app."""

    def __init__(self, pages=None, main_js=MAIN_JS):
        self.pages = {"/": (200, INDEX), "/main.js": (200, main_js),
                      "/ftp": (200, "<html>acquisitions.md legal.md</html>"),
                      "/metrics": (200, "# HELP process_cpu_seconds_total"),
                      "/api/Users/": (401, '{"error":"unauthorized"}'), "/rest/gone": (404, "not found")}
        self.pages.update(pages or {})
        self.requested = []

    async def __call__(self, method, url, follow_redirects=True):
        self.requested.append(url)
        status, body = self.pages.get(urlsplit(url).path, (200, INDEX))
        return {"status": status, "headers": {"X-Powered-By": "Express", "content-type": "text/html"}, "body": body}


def by_path(items):
    return {urlsplit(i["url"]).path: i for i in items}


class ProfileTests(unittest.TestCase):
    def test_bundled_profiles_load(self):
        self.assertEqual([p.key for p in list_profiles()], ["full-api-tech-recon", "quick-web-surface"])
        quick = load_profile()
        self.assertFalse(quick.probe_discovered)
        self.assertIn("/ftp", [p.path for p in quick.probes])

    def test_bad_keys_and_documents_are_rejected(self):
        for key in ("../etc/passwd", "Quick", "nope"):
            with self.assertRaises(ValueError):
                load_profile(key)
        for doc in (None, {}, {"name": "x", "max_requests": -1}, {"name": "x", "js_bundles": ["on"]},
                    {"name": "x", "probe_discovered": "yes"}, {"name": "x", "probes": [{"path": "ftp", "asset_type": "exposed_file"}]},
                    {"name": "x", "probes": [{"path": "/ftp", "asset_type": "secret"}]}):
            with self.assertRaises(ValueError, msg=doc):
                parse_profile("t", doc)


class ScannerTests(unittest.IsolatedAsyncioTestCase):
    async def test_quick_scan_finds_surface_and_ignores_spa_fallback(self):
        site = FakeSite()
        result = await scan_surface(BASE, load_profile(), site)
        found = by_path(result.items)
        self.assertEqual(found["/ftp"]["asset_type"], "exposed_file")
        self.assertIs(found["/ftp"]["auth_required"], False)
        self.assertEqual(found["/metrics"]["asset_type"], "api_doc")
        self.assertEqual(found["/rest/products/search"]["asset_type"], "api_route")
        self.assertEqual(found["/rest/user/login"]["asset_type"], "auth_surface")
        self.assertEqual(found["/administration"]["asset_type"], "js_route")
        for missing in ("/.env", "/.git/HEAD", "/robots.txt", "/api-docs"):
            self.assertNotIn(missing, found)  # SPA fallback page, not a real file
        self.assertEqual(found["/"]["tech_stack"], ["Angular", "Express"])
        self.assertTrue(all(i["url"].startswith(BASE + "/") for i in result.items))  # nothing re-homed off target
        self.assertTrue(all(u.startswith(BASE + "/") for u in site.requested))
        self.assertEqual((result.errors, result.truncated), ([], False))

    async def test_paths_with_the_same_identity_stay_one_item_and_keep_their_first_type(self):
        site = FakeSite(main_js='a="//";b="/rest/items/";c="/rest/items";')
        found = by_path((await scan_surface(BASE, load_profile(), site)).items)
        self.assertEqual(found["/"]["asset_type"], "endpoint")  # "//" from JS must not re-type the root
        self.assertEqual(len([p for p in found if p.rstrip("/") in ("", "/rest/items")]), 2)

    async def test_tech_is_detected_from_served_markup_without_runtime_attributes(self):
        served = '<html><body><app-root></app-root><script src="main.js"></script></body></html>'
        found = by_path((await scan_surface(BASE, load_profile(), FakeSite({"/": (200, served)}))).items)
        self.assertIn("Angular", found["/"]["tech_stack"])

    async def test_full_profile_learns_auth_and_drops_dead_api_routes(self):
        found = by_path((await scan_surface(BASE, load_profile("full-api-tech-recon"), FakeSite())).items)
        self.assertIs(found["/api/Users/"]["auth_required"], True)
        self.assertNotIn("/rest/gone", found)
        self.assertIsNone(found["/rest/products/search"]["auth_required"])  # SPA page is not an answer

    async def test_request_budget_marks_scan_truncated(self):
        result = await scan_surface(BASE, replace(load_profile(), max_requests=3), FakeSite())
        self.assertTrue(result.truncated)
        self.assertEqual(result.requests, 3)
        self.assertIn("/rest/products/search", by_path(result.items))

    async def test_unreachable_target_yields_nothing(self):
        async def down(method, url, follow_redirects=True):
            raise OSError("connection refused")
        result = await scan_surface(BASE, load_profile(), down)
        self.assertEqual((result.items, result.requests), ([], 1))
        self.assertIn("connection refused", result.errors[0])

    def test_diff_reports_added_removed_and_rescored(self):
        old = [{"identifier": "a", "method": "GET", "exposure_score": 10},
               {"identifier": "b", "method": "GET", "exposure_score": 20}]
        new = [{"identifier": "b", "method": "GET", "exposure_score": 50},
               {"identifier": "c", "method": "GET", "exposure_score": 5}]
        self.assertEqual([(d["change"], d["identifier"]) for d in diff_surface(old, new)],
                         [("added", "c"), ("changed", "b"), ("removed", "a")])
        self.assertEqual(diff_surface(new, new), [])


@unittest.skipUnless(os.environ.get("DREAM_TEST_PG_DSN"), "set a dedicated DREAM_TEST_PG_DSN")
class PrescanStoreTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.schema = "dream_asm_prescan_" + uuid.uuid4().hex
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
        self.store = await Store.create_task(self.pool, "prescan regression")
        self.target = await self.store.upsert_asm_target("juice", BASE)

    async def snapshot(self, snapshot_id):
        async with self.pool.acquire() as con:
            return dict(await con.fetchrow("SELECT * FROM asm_snapshots WHERE id=$1", snapshot_id))

    async def test_prescan_persists_exposures_then_reports_drift(self):
        first = await run_prescan(self.store, self.target, BASE, fetch=FakeSite())
        self.assertEqual((first["status"], first["drifts"]), ("completed", 0))
        exposures = {urlsplit(x["identifier"]).path: x for x in await self.store.list_exposures()}
        self.assertEqual(len(exposures), first["exposures"])
        self.assertEqual({x["source"] for x in exposures.values()}, {"asm_prescan"})
        self.assertEqual({x["test_status"] for x in exposures.values()}, {"untested"})
        self.assertEqual(exposures["/ftp"]["snapshot_id"], first["snapshot_id"])
        self.assertEqual(len((await self.snapshot(first["snapshot_id"]))["surface"]), first["exposures"])

        changed = FakeSite({"/metrics": (200, INDEX)}, main_js=MAIN_JS + 'z="/rest/2fa/status";')
        second = await run_prescan(self.store, self.target, BASE, fetch=changed)
        drifts = {(d["change"], urlsplit(d["identifier"]).path) for d in await self.store.list_drifts(self.target)}
        self.assertEqual(drifts, {("added", "/rest/2fa/status"), ("removed", "/metrics")})
        self.assertEqual(second["drifts"], 2)

    async def test_failed_scan_never_raises_and_never_reports_mass_removal(self):
        await run_prescan(self.store, self.target, BASE, fetch=FakeSite())

        async def down(method, url, follow_redirects=True):
            raise OSError("connection refused")
        failed = await run_prescan(self.store, self.target, BASE, fetch=down)
        self.assertEqual((failed["status"], failed["exposures"], failed["drifts"]), ("failed", 0, 0))
        snap = await self.snapshot(failed["snapshot_id"])
        self.assertEqual(snap["status"], "failed")
        self.assertIn("connection refused", snap["error"])
        self.assertEqual(await self.store.list_drifts(self.target, failed["snapshot_id"]), [])

    async def test_unknown_profile_is_a_failed_snapshot_not_an_exception(self):
        result = await run_prescan(self.store, self.target, BASE, "no-such-profile", fetch=FakeSite())
        self.assertEqual(result["status"], "failed")
        self.assertIn("unknown scan profile", (await self.snapshot(result["snapshot_id"]))["error"])

    async def test_production_fetch_goes_through_the_scope_gate(self):
        # This task has no scope rows yet, so the scope-checked engine must refuse every request
        # before anything is sent; the scan then records a failure instead of reaching the target.
        result = await run_prescan(self.store, self.target, BASE, fetch=scoped_fetch(self.store, "."))
        self.assertEqual((result["status"], result["exposures"], result["requests"]), ("failed", 0, 1))
        self.assertIn("outside the registered task scope", (await self.snapshot(result["snapshot_id"]))["error"])
