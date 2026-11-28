"""T4 safety gate: task scope now comes from the campaign's ASM target, and out-of-scope hosts are
still refused at the tool layer. PostgreSQL only via DREAM_TEST_PG_DSN; no request leaves the test."""
import asyncio
import os
import tempfile
import unittest
import uuid
from unittest.mock import patch

import asyncpg

from dream.storage import Store
from dream.storage.db import _SCHEMA, _init_connection
from dream.tools.web import make_web_tools

OUT_OF_SCOPE = ("http://evil.test/", "http://juice:3001/", "https://juice:3000/", "http://juice.evil.test:3000/",
                "http://127.0.0.1/", "http://user@juice:3000/")


@unittest.skipUnless(os.environ.get("DREAM_TEST_PG_DSN"), "set a dedicated DREAM_TEST_PG_DSN")
class AsmScopeGateTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.schema = "dream_asm_scope_" + uuid.uuid4().hex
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
        self.store = await Store.create_task(self.pool, "scope gate")
        self.workdir = tempfile.mkdtemp()

    async def web_request(self, store, url):
        tool = make_web_tools(store, None, self.workdir)[0]
        # Any send at all fails the test: refusal must happen before the network.
        with patch("httpx.AsyncClient.send", side_effect=AssertionError(f"request sent to {url}")):
            return await tool.coroutine(url=url)

    async def test_empty_scope_blocks_everything(self):
        self.assertEqual((await self.store.scope_policy()).rules, ())
        result = await self.web_request(self.store, "http://juice:3000/")
        self.assertTrue(result.get("blocked"), result)

    async def test_target_scope_refuses_out_of_scope_hosts_at_the_tool_layer(self):
        await self.store.add_task_scope("url", "http://juice:3000/rest/whatever", "objective")
        target = await self.store.campaign_target()
        self.assertEqual((target["base_url"], target["scope_rules"]),
                         ("http://juice:3000", [{"kind": "url", "value": "http://juice:3000"}]))
        policy = await self.store.scope_policy()
        self.assertTrue(policy.allows_url("http://juice:3000/ftp"))
        for url in OUT_OF_SCOPE:
            self.assertFalse(policy.allows_url(url), url)
            result = await self.web_request(self.store, url)
            self.assertTrue(result.get("blocked"), (url, result))
        # Host-header smuggling toward an in-scope URL is still refused.
        tool = make_web_tools(self.store, None, self.workdir)[0]
        with patch("httpx.AsyncClient.send", side_effect=AssertionError("request sent")):
            smuggled = await tool.coroutine(url="http://juice:3000/", headers={"Host": "evil.test"})
        self.assertTrue(smuggled.get("blocked"), smuggled)

    async def test_agent_cannot_widen_a_target_shared_with_another_campaign(self):
        await self.store.add_task_scope("url", "http://juice:3000", "campaign A")
        other = await Store.create_task(self.pool, "campaign B")
        await other.add_task_scope("url", "http://juice:3000", "campaign B")
        self.assertEqual((await other.campaign_target())["id"], (await self.store.campaign_target())["id"])
        refused = await other.add_task_scope("root_domain", "evil.test", "agent guess")
        self.assertIn("not added", refused)
        for store in (self.store, other):
            self.assertFalse((await store.scope_policy()).allows_url("http://evil.test/"))

    async def test_unshared_target_can_be_extended_and_rules_deduplicate(self):
        await self.store.add_task_scope("url", "http://juice:3000", "objective")
        await self.store.add_task_scope("host_port", "juice:4000", "objective")
        await self.store.add_task_scope("url", "http://juice:3000/again", "duplicate")
        rules = (await self.store.campaign_target())["scope_rules"]
        self.assertEqual(rules, [{"kind": "url", "value": "http://juice:3000"},
                                 {"kind": "host_port", "value": "juice:4000"}])
        self.assertTrue((await self.store.scope_policy()).allows_url("http://juice:4000/x"))

    async def test_scope_needs_a_url_target_first_and_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            await self.store.add_task_scope("cidr", "10.0.0.0/8")
        for kind, value in (("url", "ftp://juice/"), ("planet", "x"), ("url", "")):
            with self.assertRaises(ValueError):
                await self.store.add_task_scope(kind, value)
        self.assertIsNone(await self.store.campaign_target())

    async def test_operator_revoke_refuses_immediately_without_errors(self):
        await self.store.add_task_scope("url", "http://juice:3000")
        target = (await self.store.campaign_target())["id"]
        await self.store.set_asm_target_scope(target, [{"kind": "url", "value": "http://juice:3000"},
                                                       {"kind": "url", "value": "http://juice:3000/"}])
        self.assertEqual(len((await self.store.campaign_target())["scope_rules"]), 1)  # deduplicated
        self.assertEqual(await self.store.set_asm_target_scope(target, []), [])
        self.assertEqual((await self.store.scope_policy()).rules, ())
        result = await self.web_request(self.store, "http://juice:3000/")
        self.assertTrue(result.get("blocked"), result)
        for bad in ("http://juice:3000", [{"kind": "url"}], ["http://juice:3000"]):
            with self.assertRaises(ValueError):
                await self.store.set_asm_target_scope(target, bad)
        with self.assertRaises(ValueError):
            await self.store.set_asm_target_scope(999999, [])

    async def test_redirects_are_followed_with_evidence_and_rechecked_against_scope(self):
        hits = []

        async def handle(reader, writer):
            path = (await reader.readuntil(b"\r\n\r\n")).split(b" ")[1]
            hits.append(path)
            head = {b"/start": b"301 Moved\r\nLocation: /next", b"/leak": b"302 Found\r\nLocation: http://evil.test/x"}
            status = head.get(path, b"200 OK")
            writer.write(b"HTTP/1.1 " + status + b"\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
            await writer.drain()
            writer.close()
        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        base = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        await self.store.add_task_scope("url", base)
        tool = make_web_tools(self.store, None, self.workdir)[0]
        followed = await tool.coroutine(url=base + "/start")
        self.assertEqual((followed.get("status"), followed.get("url")), (200, base + "/next"), followed)
        leaked = await tool.coroutine(url=base + "/leak")
        self.assertTrue(leaked.get("blocked"), leaked)
        self.assertEqual(hits, [b"/start", b"/next", b"/leak"])  # nothing sent past the scope check
        async with self.pool.acquire() as con:
            urls = [r["url"] for r in await con.fetch("SELECT url FROM evidence ORDER BY id")]
        self.assertEqual(urls, [base + "/start", base + "/next", base + "/leak"])

    async def test_source_task_scope_is_inherited_like_before(self):
        await self.store.add_task_scope("url", "http://juice:3000")
        child = await Store.create_task(self.pool, "follow-up", source_task_ids=[self.store.exp_id])
        async with self.pool.acquire() as con:
            policy = await child._scope_policy_for_ids(con, [child.exp_id, self.store.exp_id])
            own = await child._scope_policy(con)
        self.assertTrue(policy.allows_url("http://juice:3000/"))
        self.assertFalse(own.allows_url("http://juice:3000/"))
