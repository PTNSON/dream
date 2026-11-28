"""Scope/redirect contracts. HTTP tests use MockTransport, never a target/provider."""
from dataclasses import replace
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from dream import main as cli
from dream.config import CONFIG
from dream.scope import ScopePolicy, ScopeRule
from dream.tools.web import _in_scope, make_http_caller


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

    def test_policy_rows_must_carry_typed_rules(self):
        # The legacy asset-row fallback is gone: a row without scope_rules is refused, never reinterpreted.
        for rows in ([{"type": "endpoint", "key": "http://x.test/|get", "payload": {"url": "http://x.test/"}}],
                     [{"scope_rules": []}], [{"scope_rules": ["url http://x.test"]}]):
            with self.assertRaises(ValueError):
                ScopePolicy.from_rows(rows)
        self.assertTrue(ScopePolicy.from_rows([{"scope_rules": [{"kind": "url", "value": "http://x.test"}]}])
                        .allows_url("http://x.test/a"))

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
            caller = make_http_caller(self.store, 10, self.tmp.name)
            return await caller(method=method, url=url, headers=headers, body=body)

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

