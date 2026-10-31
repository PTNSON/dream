"""Real mitmproxy against disposable loopback servers only; no target/provider calls."""
import asyncio
import importlib.util
import socket
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

import httpx

from dream import proxy
from dream.scope import ScopePolicy, ScopeRule


@unittest.skipUnless(importlib.util.find_spec("mitmproxy"), "optional mitmproxy is not installed")
class ProxyScopeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = SimpleNamespace(record_evidence=AsyncMock())
        self.allowed_hits, self.outside_hits = [], []
        self.redirect = False

        async def outside(reader, writer):
            self.outside_hits.append(True)
            writer.close()
            await writer.wait_closed()

        self.outside = await asyncio.start_server(outside, "127.0.0.1", 0)
        self.addAsyncCleanup(self.close_server, self.outside)
        self.outside_port = self.outside.sockets[0].getsockname()[1]

        async def allowed(reader, writer):
            try:
                data = await reader.readuntil(b"\r\n\r\n")
                self.allowed_hits.append(data)
                if self.redirect:
                    location = f"http://127.0.0.1:{self.outside_port}/outside"
                    reply = f"HTTP/1.1 302 Found\r\nLocation: {location}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode()
                else:
                    reply = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok"
                writer.write(reply)
                await writer.drain()
            finally:
                writer.close()
                await writer.wait_closed()

        self.allowed = await asyncio.start_server(allowed, "127.0.0.1", 0)
        self.addAsyncCleanup(self.close_server, self.allowed)
        self.allowed_port = self.allowed.sockets[0].getsockname()[1]
        with socket.socket() as reserved:
            reserved.bind(("127.0.0.1", 0))
            port = reserved.getsockname()[1]
        self.proxy_url = f"http://127.0.0.1:{port}"
        self.addAsyncCleanup(proxy.stop_proxy)
        await proxy.start_proxy(self.store, port, self.tmp.name,
                                ScopePolicy((ScopeRule.parse("url", f"http://127.0.0.1:{self.allowed_port}"),)))
        for _ in range(100):
            if proxy._task.done():
                await proxy._task
                self.fail("proxy stopped during startup")
            try:
                _, writer = await asyncio.open_connection("127.0.0.1", port)
                writer.close()
                await writer.wait_closed()
                break
            except OSError:
                await asyncio.sleep(0.02)
        else:
            self.fail("proxy did not listen")

    @staticmethod
    async def close_server(server):
        server.close()
        await server.wait_closed()

    async def test_allowed_request_is_forwarded_and_recorded(self):
        async with httpx.AsyncClient(proxy=self.proxy_url, trust_env=False) as client:
            resp = await client.get(f"http://127.0.0.1:{self.allowed_port}/Admin")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(self.allowed_hits), 1)
        self.assertFalse(self.outside_hits)
        self.assertEqual(self.store.record_evidence.await_count, 1)

    async def test_redirect_outside_port_is_blocked_before_upstream_connect(self):
        self.redirect = True
        async with httpx.AsyncClient(proxy=self.proxy_url, follow_redirects=True, trust_env=False) as client:
            resp = await client.get(f"http://127.0.0.1:{self.allowed_port}/start")
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(len(self.allowed_hits), 1)
        self.assertFalse(self.outside_hits)
        self.assertEqual(self.store.record_evidence.await_count, 1)
        self.assertEqual(self.store.record_evidence.await_args.kwargs["status"], 302)

    async def test_forged_host_does_not_authorize_an_outside_destination(self):
        async with httpx.AsyncClient(proxy=self.proxy_url, trust_env=False) as client:
            resp = await client.get(f"http://127.0.0.1:{self.outside_port}/x",
                                    headers={"Host": f"127.0.0.1:{self.allowed_port}"})
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(self.allowed_hits or self.outside_hits)
        self.store.record_evidence.assert_not_awaited()

    async def test_outside_connect_tunnel_never_reaches_destination(self):
        async with httpx.AsyncClient(proxy=self.proxy_url, trust_env=False, verify=False) as client:
            with self.assertRaises(httpx.ProxyError):
                await client.get(f"https://127.0.0.1:{self.outside_port}/x")
        self.assertFalse(self.outside_hits)
        self.store.record_evidence.assert_not_awaited()
