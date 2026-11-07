"""Recording MITM proxy — captures ALL tool traffic as evidence.

Instead of recording only at the http_request tool, a real MITM proxy sits in front of every
tool: run_command (curl/sqlmap/…), http_request, and any subprocess inherit HTTP(S)_PROXY +
the proxy's CA, so their requests/responses are intercepted and written to the evidence table.

Uses mitmproxy as a library. It is an OPTIONAL dependency: if mitmproxy is missing or the proxy
fails to start, the engine logs and falls back to the tool-layer evidence (http_request still
records itself). Enabled via DREAM_PROXY (on by default).

Note: flows are recorded at task scope (node_id = NULL) rather than correlated
to the exact intent, since concurrent workers share one proxy. Per-intent correlation (the
proxy knowing which worker made a request) is not implemented.
"""
from __future__ import annotations

import asyncio
import logging
import os

from .execution import actions_allowed
from .scope import ScopePolicy, authority, origin

log = logging.getLogger("dream.proxy")

_master = None
_task: asyncio.Task | None = None
_ENV: dict[str, str] = {}
_MAX = 50_000


def _in_scope(url: str, scope_policy: ScopePolicy) -> bool:
    return scope_policy.allows_url(url)


class _Recorder:
    """mitmproxy addon: persist every in-scope response flow to the evidence table.

    Refuse out-of-scope proxied HTTP requests before forwarding; don't record synthetic denials."""

    def __init__(self, store, scope_policy: ScopePolicy):
        self.store = store
        self.scope_policy = scope_policy

    def request(self, flow):
        req = flow.request
        allowed = actions_allowed() and _in_scope(req.url, self.scope_policy)
        try:
            if req.host_header:
                allowed = allowed and origin(f"{req.scheme}://{req.host_header}") == origin(req.url)
        except ValueError:
            allowed = False
        if not allowed:
            self._deny(flow)

    def http_connect(self, flow):
        # Refuse an unauthorized HTTPS tunnel before TLS/upstream connection setup.
        url = "https://" + authority(flow.request.host, flow.request.port)
        if not actions_allowed() or not _in_scope(url, self.scope_policy):
            self._deny(flow)

    @staticmethod
    def _deny(flow):
        from mitmproxy import http
        flow.metadata["dream_scope_blocked"] = True
        flow.response = http.Response.make(403, b"Dream blocked this request: outside task scope or run ended.",
                                           {"Content-Type": "text/plain"})

    async def response(self, flow):  # mitmproxy calls this per completed flow
        try:
            req, resp = flow.request, flow.response
            if resp is None or flow.metadata.get("dream_scope_blocked"):
                return
            if not _in_scope(req.url, self.scope_policy):
                return
            await self.store.record_evidence(
                method=req.method,
                url=req.url,
                status=resp.status_code,
                request={"method": req.method, "url": req.url,
                         "headers": dict(req.headers),
                         "body": (req.get_text(strict=False) or "")[:_MAX]},
                response={"status": resp.status_code, "headers": dict(resp.headers),
                          "body": (resp.get_text(strict=False) or "")[:_MAX]},
                node_id=None)  # task-scope (see module note)
        except Exception:  # noqa: BLE001 — recording must never break the proxy
            log.exception("proxy evidence record failed")


async def start_proxy(store, port: int, confdir: str, scope_policy: ScopePolicy | None = None) -> dict:
    """Start the scoped recording proxy; return the env dict tools should inherit."""
    global _master, _task, _ENV
    from mitmproxy import options
    from mitmproxy.tools.dump import DumpMaster

    os.makedirs(confdir, exist_ok=True)
    opts = options.Options(listen_host="127.0.0.1", listen_port=port,
                           confdir=confdir, ssl_insecure=True)
    _master = DumpMaster(opts, with_termlog=False, with_dumper=False)
    # Don't connect upstream just to sniff a certificate before the HTTP scope hook runs.
    opts.update(connection_strategy="lazy", upstream_cert=False)
    policy = scope_policy if scope_policy is not None else await store.scope_policy()
    _master.addons.add(_Recorder(store, policy))
    _task = asyncio.create_task(_master.run())
    try:
        async with asyncio.timeout(10):
            while True:
                if _task.done():
                    await _task
                    raise RuntimeError('recording proxy stopped during startup')
                server = _master.addons.get('proxyserver')
                addresses = [addr for instance in server.servers for addr in instance.listen_addrs]
                if addresses:
                    port = addresses[0][1]  # Port 0 requests an OS-assigned listener for managed tasks.
                    break
                await asyncio.sleep(0.02)
    except BaseException:
        await stop_proxy()
        raise
    url = f"http://127.0.0.1:{port}"
    ca = os.path.join(os.path.abspath(confdir), "mitmproxy-ca-cert.pem")
    _ENV = {
        "HTTP_PROXY": url, "HTTPS_PROXY": url, "http_proxy": url, "https_proxy": url,
        "ALL_PROXY": url, "all_proxy": url, "NODE_USE_ENV_PROXY": "1",
        "SSL_CERT_FILE": ca, "REQUESTS_CA_BUNDLE": ca, "CURL_CA_BUNDLE": ca,
        "GIT_SSL_CAINFO": ca, "NODE_EXTRA_CA_CERTS": ca,
        "_CA": ca, "_URL": url,  # internal (for httpx), stripped from subprocess env
    }
    return _ENV


async def stop_proxy() -> None:
    global _master, _task
    try:
        if _master is not None:
            _master.shutdown()
        if _task is not None:
            await asyncio.gather(_task, return_exceptions=True)
        if _master is not None:
            # Library mode does not close listening servers merely by ending Master.run().
            server = _master.addons.get("proxyserver")
            if server is not None:
                await server.servers.update([])
    finally:
        _master, _task = None, None
        _ENV.clear()


def proxy_env() -> dict:
    """Env vars for subprocesses (curl/tools) to route + trust the proxy. {} when off."""
    return {k: v for k, v in _ENV.items() if not k.startswith("_")}


def proxy_httpx() -> tuple[str | None, str | None]:
    """(proxy_url, ca_path) for httpx to route through the proxy, or (None, None) when off."""
    return (_ENV.get("_URL"), _ENV.get("_CA")) if _ENV else (None, None)
