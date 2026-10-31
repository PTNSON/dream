"""Scope/redirect contracts. HTTP tests use MockTransport, never a target/provider."""
from dataclasses import replace
import os
import tempfile
from types import SimpleNamespace
import unittest
import uuid
from unittest.mock import AsyncMock, patch

import asyncpg
import httpx

from dream import main as cli
from dream.config import CONFIG
from dream.scope import ScopePolicy, ScopeRule
from dream.storage import Store
from dream.storage.assets import canonical_asset_key
from dream.storage.db import _SCHEMA, _init_connection
from dream.storage.migrations import migrate_asset_keys
from dream.tools.web import _in_scope, make_web_tools


def policy(kind, value):
    return ScopePolicy((ScopeRule.parse(kind, value),))


class ScopeTests(unittest.TestCase):
    def test_url_preserves_exact_host_scheme_and_effective_port(self):
        p = policy("url", "HTTP://APP.example.test:3000/Admin?q=A")
        for url in ("http://app.example.test:3000/", "http://APP.example.test.:3000/admin"):
            self.assertTrue(p.allows_url(url), url)
        for url in ("http://app.example.test/", "http://app.example.test:3001/",
                    "https://app.example.test:3000/", "http://sub.app.example.test:3000/",
                    "http://app.example.test.evil.test:3000/"):
            self.assertFalse(p.allows_url(url), url)
        self.assertTrue(policy("url", "https://app.example.test:443/").allows_url("https://app.example.test/x"))

    def test_exact_host_root_domain_and_host_port_have_distinct_meanings(self):
        self.assertFalse(policy("subdomain", "example.test").allows_url("https://child.example.test/"))
        self.assertTrue(policy("root_domain", "example.test").allows_url("https://child.example.test/"))
        self.assertFalse(policy("root_domain", "example.test").allows_url("https://notexample.test/"))
        p = policy("host_port", "APP.example.test:3000")
        self.assertTrue(p.allows_url("http://app.example.test:3000/"))
        self.assertTrue(p.allows_url("https://app.example.test:3000/"))
        self.assertFalse(p.allows_url("http://app.example.test:3001/"))

    def test_literal_ip_cidr_ipv6_and_idna(self):
        for kind, value, good, bad in (
            ("cidr", "192.0.2.9/24", "http://192.0.2.40:3000/", "http://192.0.3.40:3000/"),
            ("cidr", "2001:db8::/32", "https://[2001:db8::1]/", "https://[2001:db9::1]/"),
            ("ip", "192.0.2.1", "http://192.0.2.1/", "http://child.192.0.2.1/"),
            ("url", "http://[::1]:3000", "http://[0:0:0:0:0:0:0:1]:3000/", "http://[::1]:3001/"),
            ("url", "https://faß.test", "https://xn--fa-hia.test/", "https://fass.test/"),
        ):
            with self.subTest(kind=kind, value=value):
                p = policy(kind, value)
                self.assertTrue(p.allows_url(good))
                self.assertFalse(p.allows_url(bad))
        self.assertFalse(policy("cidr", "127.0.0.0/8").allows_url("http://localhost/"))

    def test_empty_invalid_and_ambiguous_urls_fail_closed(self):
        p = policy("root_domain", "example.test")
        for url in ("ftp://example.test/x", "http://user@example.test/", "http://example.test:0/",
                    "http://example.test:70000/", "http://example.test:/", "http://[::1]junk/",
                    "http://example.test\\@evil.test/", "http://example.test\n.evil.test/"):
            self.assertFalse(p.allows_url(url), url)
        self.assertFalse(ScopePolicy().allows_url("http://example.test/"))
        for kind, value in (("anything", "example.test"), ("ip", "bad"), ("cidr", "192.0.2.0/99"),
                            ("subdomain", "http://example.test:3000"), ("host_port", "example.test")):
            with self.assertRaises(ValueError):
                ScopeRule.parse(kind, value)

    def test_asset_keys_preserve_path_query_and_fragment_case(self):
        upper = {"url": "HTTP://APP.example.test:80/Admin?token=AbC#Tab", "method": "GET"}
        equivalent = {"url": "http://app.example.test/Admin?token=AbC#Tab", "method": "get"}
        self.assertEqual(canonical_asset_key("endpoint", upper), canonical_asset_key("endpoint", equivalent))
        for url in ("http://app.example.test/admin?token=AbC#Tab",
                    "http://app.example.test/Admin?token=abc#Tab", "http://app.example.test/Admin?token=AbC#tab"):
            self.assertNotEqual(canonical_asset_key("endpoint", upper), canonical_asset_key("endpoint", {"url": url, "method": "GET"}))

    def test_fallback_keeps_origins_and_ports_including_ipv6(self):
        self.assertEqual(cli._derive_scope_targets("strictly within http://172.17.0.1:3000."),
                         [("url", "http://172.17.0.1:3000")])
        self.assertEqual(cli._derive_scope_targets("test https://[::1]:8443/Admin and https://[::1]:8443/x"),
                         [("url", "https://[::1]:8443")])
        self.assertEqual(cli._derive_scope_targets("test app.example.test:3000 and [::1]:8080"),
                         [("host_port", "app.example.test:3000"), ("host_port", "[::1]:8080")])
        self.assertEqual(cli._derive_scope_targets("no target supplied"), [])


class WebScopeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = SimpleNamespace(scope_policy=AsyncMock(return_value=policy("url", "http://app.example.test:3000")),
                                     record_evidence=AsyncMock())
        self.client_type = httpx.AsyncClient

    async def invoke(self, handler, *, headers=None, method="GET", body=None, url="http://app.example.test:3000/start"):
        def client(**kwargs):
            return self.client_type(transport=httpx.MockTransport(handler), **kwargs)
        with patch("dream.tools.web.httpx.AsyncClient", side_effect=client), \
                patch("dream.tools.web.proxy_httpx", return_value=(None, None)), \
                patch("dream.tools.web.CONFIG", replace(CONFIG, evidence_enabled=True)):
            tool = next(t for t in make_web_tools(self.store, 10, self.tmp.name) if t.name == "http_request")
            return await tool.ainvoke({"method": method, "url": url, "headers": headers, "body": body})

    async def test_outside_scope_or_empty_scope_never_reaches_transport(self):
        seen = []
        def handler(req):
            seen.append(req)
            return httpx.Response(200)
        self.assertTrue((await self.invoke(handler, url="http://app.example.test:3001/"))["blocked"])
        self.store.scope_policy.return_value = ScopePolicy()
        self.assertTrue((await self.invoke(handler))["blocked"])
        self.assertFalse(seen)
        self.assertFalse((await _in_scope(None, "http://app.example.test/"))[0])
        self.store.record_evidence.assert_not_awaited()

    async def test_cross_port_host_and_scheme_redirects_are_blocked_before_send(self):
        for destination in ("http://app.example.test:3001/", "http://other.example.test:3000/",
                            "https://app.example.test:3000/", "//other.example.test:3000/x"):
            seen = []
            def handler(req):
                seen.append(str(req.url))
                return httpx.Response(302, headers={"Location": destination}, text="original redirect")
            self.store.record_evidence.reset_mock()
            result = await self.invoke(handler)
            self.assertTrue(result["blocked"], result)
            self.assertEqual(len(seen), 1)
            self.assertEqual(self.store.record_evidence.await_count, 1)
            self.assertEqual(self.store.record_evidence.await_args.kwargs["response"]["body"], "original redirect")

    async def test_relative_redirects_keep_cookies_method_semantics_and_each_evidence_hop(self):
        seen = []
        def handler(req):
            seen.append((req.method, str(req.url), req.headers.get("Cookie"), req.content))
            if len(seen) == 1:
                return httpx.Response(303, headers={"Location": "/Admin", "Set-Cookie": "session=ok; Path=/"})
            return httpx.Response(200, text="done")
        result = await self.invoke(handler, method="POST", body="original body")
        self.assertEqual(result["status"], 200)
        self.assertEqual(seen[1], ("GET", "http://app.example.test:3000/Admin", "session=ok", b""))
        self.assertEqual(self.store.record_evidence.await_count, 2)

    async def test_redirect_loop_is_bounded_and_host_header_cannot_change_authority(self):
        seen = []
        def handler(req):
            seen.append(req)
            return httpx.Response(302, headers={"Location": "/loop"})
        self.assertIn("redirect limit", (await self.invoke(handler))["error"])
        self.assertEqual(len(seen), 21)
        seen.clear()
        self.assertTrue((await self.invoke(handler, headers={"Host": "other.example.test:3000"}))["blocked"])
        self.assertFalse(seen)


@unittest.skipUnless(os.environ.get("DREAM_TEST_PG_DSN"), "set a dedicated DREAM_TEST_PG_DSN")
class ScopePostgresTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.schema = "dream_scope_test_" + uuid.uuid4().hex
        self.admin = await asyncpg.connect(os.environ["DREAM_TEST_PG_DSN"])
        self.addAsyncCleanup(self.admin.close)
        await self.admin.execute(f'CREATE SCHEMA "{self.schema}"')
        self.addAsyncCleanup(self.admin.execute, f'DROP SCHEMA "{self.schema}" CASCADE')
        self.pool = await asyncpg.create_pool(os.environ["DREAM_TEST_PG_DSN"], init=_init_connection,
                                           min_size=1, max_size=3,
                                           server_settings={"search_path": f'"{self.schema}", pg_catalog'})
        self.addAsyncCleanup(self.pool.close)
        async with self.pool.acquire() as con:
            await con.execute(_SCHEMA)
        self.store = await Store.create_task(self.pool, "scope regression")

    async def test_url_and_network_scope_use_same_rules_for_http_and_coverage(self):
        await self.store.add_task_scope("url", "http://app.example.test:3000")
        intent = await self.store.add_intent("bounded task")
        ids = [await self.store.insert_asset("endpoint", {"url": url}, intent) for url in (
            "http://app.example.test:3000/Admin", "http://app.example.test:3001/Admin",
            "http://sub.app.example.test:3000/Admin", "https://app.example.test:3000/Admin")]
        await self.store.record_fact(intent, "one bounded result", asset_ids=ids)
        self.assertEqual((await self.store.graph_overview())["coverage"], {"in_scope": 1, "tested": 1, "pct": 100.0})
        await self.store.add_task_scope("cidr", "192.0.2.7/24")
        await self.store.insert_asset("endpoint", {"url": "http://192.0.2.8:8080/x"}, intent)
        await self.store.insert_asset("endpoint", {"url": "http://192.0.3.8:8080/x"}, intent)
        self.assertEqual((await self.store.graph_overview())["coverage"], {"in_scope": 2, "tested": 1, "pct": 50.0})
        self.assertTrue((await self.store.scope_policy()).allows_url("http://192.0.2.8:8080/x"))

    async def test_typed_rules_are_task_local_and_union_on_same_asset(self):
        await self.store.add_task_scope("url", "http://app.example.test:3000", "task one")
        other = await Store.create_task(self.pool, "other scope")
        await other.add_task_scope("host_port", "app.example.test:3000", "task two")
        await other.insert_asset("service", {"url": "http://app.example.test:3000", "scope_kind": "root_domain"}, None)
        self.assertFalse((await self.store.scope_policy()).allows_url("https://app.example.test:3000/"))
        self.assertTrue((await other.scope_policy()).allows_url("https://app.example.test:3000/"))
        await self.store.add_task_scope("host_port", "app.example.test:3000")
        self.assertTrue((await self.store.scope_policy()).allows_url("https://app.example.test:3000/"))
        async with self.pool.acquire() as con:
            before = await con.fetchval("SELECT count(*) FROM assets")
        with self.assertRaises(ValueError):
            await self.store.add_task_scope("subdomain", "http://app.example.test:3000")
        async with self.pool.acquire() as con:
            self.assertEqual(await con.fetchval("SELECT count(*) FROM assets"), before)

    async def test_case_distinct_assets_and_legacy_key_migration_preserve_ids_and_anchors(self):
        await self.store.add_task_scope("root_domain", "example.test")
        intent = await self.store.add_intent("old observations")
        async with self.pool.acquire() as con:
            old_id = await con.fetchval("INSERT INTO assets(type,key,payload) VALUES('endpoint',$1,$2) RETURNING id",
                                        "http://example.test/admin|get", {"url": "http://example.test/Admin", "method": "GET"})
            await self.store._anchor(con, intent, old_id)
            await migrate_asset_keys(con)
            await migrate_asset_keys(con)
            self.assertEqual(await con.fetchval("SELECT key FROM assets WHERE id=$1", old_id), "http://example.test/Admin|get")
            self.assertEqual(await con.fetchval("SELECT asset_id FROM exploration_anchors WHERE node_id=$1", intent), old_id)
        upper = await self.store.insert_asset("endpoint", {"url": "http://EXAMPLE.test/Admin", "method": "get"}, intent)
        lower = await self.store.insert_asset("endpoint", {"url": "http://example.test/admin", "method": "GET"}, intent)
        self.assertEqual(upper, old_id)
        self.assertNotEqual(lower, upper)
        await self.store.record_fact(intent, "only upper path observed", asset_ids=[upper])
        self.assertEqual((await self.store.graph_overview())["coverage"], {"in_scope": 2, "tested": 1, "pct": 50.0})

    async def test_ambiguous_legacy_keys_are_not_merged_or_reassigned(self):
        intent = await self.store.add_intent("legacy duplicates")
        async with self.pool.acquire() as con:
            canonical = await con.fetchval("INSERT INTO assets(type,key,payload) VALUES('endpoint',$1,$2) RETURNING id",
                                          "http://example.test/Admin|get", {"url": "http://example.test/Admin", "method": "GET"})
            duplicate = await con.fetchval("INSERT INTO assets(type,key,payload) VALUES('endpoint',$1,$2) RETURNING id",
                                          "http://example.test/admin|get", {"url": "http://example.test/Admin", "method": "GET"})
            await self.store._anchor(con, intent, duplicate)
            await migrate_asset_keys(con)
            self.assertEqual(await con.fetchval("SELECT key FROM assets WHERE id=$1", duplicate), f"legacy-asset:{duplicate}")
            self.assertEqual(await con.fetchval("SELECT asset_id FROM exploration_anchors WHERE node_id=$1", intent), duplicate)
            await migrate_asset_keys(con)
        lower = await self.store.insert_asset("endpoint", {"url": "http://example.test/admin", "method": "GET"}, None)
        self.assertNotIn(lower, (canonical, duplicate))

    async def test_migration_failure_rolls_back_temporary_keys(self):
        async with self.pool.acquire() as con:
            aid = await con.fetchval("INSERT INTO assets(type,key,payload) VALUES('endpoint',$1,$2) RETURNING id",
                                     "http://example.test/admin|", {"url": "http://example.test/Admin"})

            class FailFinalWrite:
                def __getattr__(self, name):
                    return getattr(con, name)

                async def execute(self, query, *args):
                    if query.startswith("UPDATE assets SET key=") and not args[1].startswith("migration-asset:"):
                        raise RuntimeError("simulated final-key write failure")
                    return await con.execute(query, *args)

            with self.assertRaisesRegex(RuntimeError, "simulated"):
                await migrate_asset_keys(FailFinalWrite())
            self.assertEqual(await con.fetchval("SELECT key FROM assets WHERE id=$1", aid), "http://example.test/admin|")
            self.assertEqual(await con.fetchval("SELECT count(*) FROM assets WHERE key LIKE 'migration-asset:%'"), 0)
            await migrate_asset_keys(con)
            self.assertEqual(await con.fetchval("SELECT key FROM assets WHERE id=$1", aid), "http://example.test/Admin|")

    async def test_schema_upgrade_and_legacy_scope_are_idempotent(self):
        async with self.pool.acquire() as con:
            await con.execute("ALTER TABLE task_scope DROP COLUMN scope_rules")
            aid = await self.store._ensure_asset(con, "subdomain", {"domain": "app.example.test"})
            await con.execute("INSERT INTO task_scope(exploration_id,asset_id) VALUES($1,$2)", self.store.exp_id, aid)
            await con.execute(_SCHEMA)
            await con.execute(_SCHEMA)
        p = await self.store.scope_policy()
        self.assertTrue(p.allows_url("http://app.example.test:3000/"))
        self.assertFalse(p.allows_url("http://child.app.example.test:3000/"))
        async with self.pool.acquire() as con:
            await con.execute("UPDATE task_scope SET scope_rules='[]'::jsonb WHERE exploration_id=$1", self.store.exp_id)
        with self.assertRaises(ValueError):
            await self.store.scope_policy()
