"""/api/asm contract on isolated PostgreSQL. The manual-scan test serves a tiny site on 127.0.0.1
inside the test; nothing else is contacted."""
import asyncio
import os
import unittest
import uuid
from unittest.mock import patch

import asyncpg
import httpx
from fastapi import FastAPI

from api.asm import router
from api.graphs import not_found_handler
from api.registry import conflict_handler
from dream.graph_reader import GraphNotFound
from dream.storage import Store
from dream.storage.db import _SCHEMA, _init_connection

TOKEN = "asm-test-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
INDEX = b'<html><app-root ng-version="15"></app-root><script src="main.js"></script></html>'
PAGES = {b"/": INDEX, b"/main.js": b'a="/rest/products/search";b="/rest/user/login";',
         b"/ftp": b"<html>acquisitions.md</html>"}


@unittest.skipUnless(os.environ.get("DREAM_TEST_PG_DSN"), "set a dedicated DREAM_TEST_PG_DSN")
class AsmApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.schema = "dream_asm_api_" + uuid.uuid4().hex
        self.admin = await asyncpg.connect(os.environ["DREAM_TEST_PG_DSN"])
        self.addAsyncCleanup(self.admin.close)
        await self.admin.execute(f'CREATE SCHEMA "{self.schema}"')
        self.addAsyncCleanup(self.admin.execute, f'DROP SCHEMA "{self.schema}" CASCADE')

        async def init(con):
            await _init_connection(con)
            await con.execute(f'SET search_path TO "{self.schema}", pg_catalog')

        self.pool = await asyncpg.create_pool(
            os.environ["DREAM_TEST_PG_DSN"], init=init, min_size=1, max_size=3,
            server_settings={"search_path": f'"{self.schema}", pg_catalog'})
        self.addAsyncCleanup(self.pool.close)
        async with self.pool.acquire() as con:
            await con.execute(_SCHEMA)
        self.app = FastAPI()
        self.app.state.pool = self.pool
        self.app.include_router(router)
        self.app.add_exception_handler(ValueError, conflict_handler)
        self.app.add_exception_handler(GraphNotFound, not_found_handler)
        env = patch.dict(os.environ, {"DREAM_API_TOKEN": TOKEN})
        env.start()
        self.addCleanup(env.stop)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)

    async def call(self, method, path, **kwargs):
        return await self.client.request(method, "/api/asm" + path, headers=AUTH, **kwargs)

    async def serve_site(self):
        hits = []

        async def handle(reader, writer):
            line = await reader.readuntil(b"\r\n\r\n")
            path = line.split(b" ")[1]
            hits.append(path)
            body = PAGES.get(path, INDEX)  # SPA fallback for every unknown path
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nX-Powered-By: Express\r\n"
                         + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode() + body)
            await writer.drain()
            writer.close()
        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        return f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}", hits

    async def test_requires_auth(self):
        self.assertEqual((await self.client.get("/api/asm/targets")).status_code, 401)

    async def test_target_crud_scope_edit_and_delete_rules(self):
        created = await self.call("POST", "/targets", json={"name": "juice", "base_url": "http://juice:3000/x"})
        self.assertEqual(created.status_code, 201, created.text)
        target = created.json()
        self.assertIsInstance(target["id"], str)
        self.assertEqual(target["scope_rules"], [{"kind": "url", "value": "http://juice:3000"}])
        self.assertEqual((await self.call("POST", "/targets", json={"name": "dup", "base_url": "http://juice:3000"})).status_code, 400)
        for bad in ({"name": "x", "base_url": "ftp://juice"}, {"name": "x", "base_url": "http://a", "profile": "nope"},
                    {"name": "x", "base_url": "http://a", "scope_rules": [{"kind": "planet", "value": "x"}]},
                    {"name": "x", "base_url": "http://a", "extra": 1}):
            self.assertIn((await self.call("POST", "/targets", json=bad)).status_code, (400, 422), bad)
        tid = target["id"]
        edited = await self.call("PUT", f"/targets/{tid}", json={"name": "Juice Shop", "profile": "full-api-tech-recon",
                                                                "scope_rules": [{"kind": "host_port", "value": "juice:3000"}]})
        self.assertEqual((edited.json()["name"], edited.json()["profile"], edited.json()["scope_rules"]),
                         ("Juice Shop", "full-api-tech-recon", [{"kind": "host_port", "value": "juice:3000"}]))
        self.assertEqual((await self.call("PUT", f"/targets/{tid}", json={"scope_rules": []})).json()["scope_rules"], [])
        self.assertEqual((await self.call("GET", "/targets/999999")).status_code, 404)
        campaign = await Store.create_task(self.pool, "uses target")
        async with self.pool.acquire() as con:
            await con.execute("UPDATE explorations SET asm_target_id=$2 WHERE id=$1", campaign.exp_id, int(tid))
        self.assertEqual((await self.call("DELETE", f"/targets/{tid}")).status_code, 400)  # used by a campaign
        async with self.pool.acquire() as con:
            await con.execute("UPDATE explorations SET asm_target_id=NULL WHERE id=$1", campaign.exp_id)
        deleted = await self.call("DELETE", f"/targets/{tid}")
        self.assertEqual((deleted.status_code, deleted.json()), (200, {"deleted": tid}))
        self.assertEqual((await self.call("GET", "/targets")).json(), [])

    async def test_manual_scan_feeds_exposures_kpis_snapshots_and_ignore(self):
        base, hits = await self.serve_site()
        tid = (await self.call("POST", "/targets", json={"name": "local", "base_url": base})).json()["id"]
        started = await self.call("POST", f"/targets/{tid}/scans", json={})
        self.assertEqual(started.status_code, 202, started.text)
        await self.app.state.asm_scans[int(tid)]
        snaps = (await self.call("GET", f"/targets/{tid}/snapshots")).json()
        self.assertEqual((len(snaps), snaps[0]["status"], snaps[0]["exploration_id"]), (1, "completed", None))
        page = (await self.call("GET", f"/exposures?target_id={tid}")).json()
        by_path = {httpx.URL(x["identifier"]).path: x for x in page["exposures"]}
        self.assertEqual(set(by_path), {"/", "/rest/products/search", "/rest/user/login", "/ftp"})
        self.assertEqual(page["tech"], ["Angular", "Express"])
        self.assertIn(b"/ftp", hits)
        ftp = by_path["/ftp"]
        self.assertEqual((await self.call("GET", f"/exposures?target_id={tid}&asset_type=exposed_file")).json()["total"], 1)
        kpis = (await self.call("GET", f"/targets/{tid}/summary")).json()
        self.assertEqual((kpis["exposed_endpoints"], kpis["exploited"], kpis["new_drifts"]), (4, 0, 0))
        ignored = await self.call("PATCH", f"/exposures/{ftp['id']}", json={"test_status": "ignored"})
        self.assertEqual(ignored.json()["test_status"], "ignored")
        self.assertEqual((await self.call("GET", f"/targets/{tid}/summary")).json()["exposed_endpoints"], 3)
        for bad in ({"test_status": "exploited"}, {"test_status": "tested"}):
            self.assertEqual((await self.call("PATCH", f"/exposures/{ftp['id']}", json=bad)).status_code, 422)
        self.assertEqual((await self.call("PATCH", "/exposures/999999", json={"test_status": "untested"})).status_code, 404)
        async with self.pool.acquire() as con:
            self.assertEqual(await con.fetchval("SELECT count(*) FROM evidence"), 0)  # manual scans keep no evidence

    async def test_manual_scan_is_bound_to_the_target_scope(self):
        base, hits = await self.serve_site()
        tid = (await self.call("POST", "/targets", json={"name": "local", "base_url": base})).json()["id"]
        await self.call("PUT", f"/targets/{tid}", json={"scope_rules": []})  # revoked: nothing may be sent
        await self.call("POST", f"/targets/{tid}/scans", json={})
        await self.app.state.asm_scans[int(tid)]
        snap = (await self.call("GET", f"/targets/{tid}/snapshots")).json()[0]
        self.assertEqual(snap["status"], "failed")
        self.assertIn("outside the registered task scope", snap["error"])
        self.assertEqual(hits, [])

    async def test_schedule_and_signal_filter(self):
        tid = (await self.call("POST", "/targets", json={"name": "t", "base_url": "http://127.0.0.1:9"})).json()["id"]
        on = (await self.call("PUT", f"/targets/{tid}", json={"scan_interval_minutes": 360})).json()
        self.assertEqual(on["scan_interval_minutes"], 360)
        self.assertIsNotNone(on["next_scan_at"])
        for bad in (5, 20000, -1):
            self.assertIn((await self.call("PUT", f"/targets/{tid}", json={"scan_interval_minutes": bad})).status_code,
                          (400, 422), bad)
        off = (await self.call("PUT", f"/targets/{tid}", json={"scan_interval_minutes": 0})).json()
        self.assertEqual((off["scan_interval_minutes"], off["next_scan_at"]), (None, None))
        store = Store(self.pool, None)
        await store.add_exposure(int(tid), "http://127.0.0.1:9/a", asset_type="endpoint")
        await store.add_exposure(int(tid), "http://127.0.0.1:9/b", asset_type="endpoint",
                                 signals=[{"tool": "nuclei", "id": "x", "severity": "low", "matched_url": "u"}])
        page = (await self.call("GET", f"/exposures?target_id={tid}&has_signal=true")).json()
        self.assertEqual([httpx.URL(x["identifier"]).path for x in page["exposures"]], ["/b"])
        self.assertEqual(page["exposures"][0]["signals"][0]["id"], "x")

    async def test_all_tasks_view_merges_manual_and_campaign_rows(self):
        tid = (await self.call("POST", "/targets", json={"name": "t", "base_url": "http://127.0.0.1:9"})).json()["id"]
        signal = {"tool": "nuclei", "id": "dream-directory-listing", "severity": "medium", "matched_url": "u"}
        await Store(self.pool, None).add_exposure(int(tid), "http://127.0.0.1:9/ftp", asset_type="exposed_file",
                                                  signals=[signal])
        campaign = await Store.create_task(self.pool, "merge regression")
        ftp = await campaign.add_exposure(int(tid), "http://127.0.0.1:9/ftp", asset_type="exposed_file")
        await campaign.add_exposure(int(tid), "http://127.0.0.1:9/api/x", asset_type="api_route")
        await campaign.record_exposure_finding(ftp["id"])  # the trigger also mirrors it onto the manual row

        page = (await self.call("GET", f"/exposures?target_id={tid}")).json()
        by_path = {httpx.URL(x["identifier"]).path: x for x in page["exposures"]}
        self.assertEqual((page["total"], set(by_path)), (2, {"/ftp", "/api/x"}))
        merged = by_path["/ftp"]
        self.assertEqual((merged["test_status"], merged["findings_count"], merged["exploration_id"]),
                         ("exploited", 1, None))
        self.assertEqual((merged["task_ids"], merged["signals"][0]["id"]),
                         ([str(campaign.exp_id)], "dream-directory-listing"))
        untested = (await self.call("GET", f"/exposures?target_id={tid}&test_status=untested")).json()
        self.assertEqual([httpx.URL(x["identifier"]).path for x in untested["exposures"]], ["/api/x"])
        self.assertEqual((await self.call("GET", f"/targets/{tid}/summary")).json()["findings_linked"], 1)

        own = (await self.call("GET", f"/exposures?target_id={tid}&task_id={campaign.exp_id}")).json()
        self.assertEqual(own["total"], 2)
        self.assertEqual({tuple(x["task_ids"]) for x in own["exposures"]}, {(str(campaign.exp_id),)})

    async def test_profiles_are_listed(self):
        self.assertEqual([p["key"] for p in (await self.call("GET", "/profiles")).json()],
                         ["full-api-tech-recon", "quick-web-surface"])
