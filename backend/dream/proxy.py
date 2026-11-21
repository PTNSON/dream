"""Recording MITM proxy — captures proxied target HTTP traffic as evidence.

Instead of recording only at the http_request tool, a real MITM proxy sits in front of every
tool: run_command (curl/sqlmap/…), http_request, and any subprocess inherit HTTP(S)_PROXY +
the proxy's CA, so their requests/responses are intercepted and written to the evidence table.

Uses mitmproxy as a library. It is an OPTIONAL dependency: if mitmproxy is missing or the proxy
fails to start, the engine logs and falls back to the tool-layer evidence (http_request still
records itself). Enabled via DREAM_PROXY (on by default).

Bodies are stored losslessly, with duplicate headers, original bytes and bounded
previews. Scope is refreshed before each request/CONNECT. Only traffic actually
routed through this listener is captured; bypassing tools are not intercepted.

Note: flows are recorded at task scope (node_id = NULL) rather than correlated
to the exact intent, since concurrent workers share one proxy. Per-intent correlation (the
proxy knowing which worker made a request) is not implemented.

Fail-open passthrough: when an error is caused by the interception layer itself (HTTP/2
quirks, protocol errors, client TLS rejection), the host is tunneled raw on later
connections — unrecorded — instead of having every request fail. Scope is still checked.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re

from .execution import actions_allowed
from .scope import ScopePolicy, authority, origin

log = logging.getLogger("dream.proxy")

_master = None
_task: asyncio.Task | None = None
_ENV: dict[str, str] = {}

# Hosts whose MITM interception failed for a proxy/protocol reason. Connections to them
# are tunneled transparently (fail-open) so the request still reaches the target —
# unrecorded — instead of being killed. Scope checks still run first, so passthrough
# never lets an out-of-scope request through. Process-lifetime, like Weaver's pass set.
_PASSTHROUGH: set[str] = set()
_PASSTHROUGH_CAUSE = (
    'head request', 'http2', 'http/2', 'protocol error', 'protocol_error',
    'malformed', 'cannot establish tls with client',
)


def _hostname(value: str) -> str:
    value = (value or '').strip()
    if value.startswith('[') and ']' in value:
        value = value[1:value.index(']')]
    elif value.count(':') == 1:
        value = value.rsplit(':', 1)[0]
    return value.lower()


def _passthrough_pattern(hostname: str) -> str:
    return r'^' + re.escape(hostname) + r'(:\d+)?$'


def _in_scope(url: str, scope_policy: ScopePolicy) -> bool:
    return scope_policy.allows_url(url)


class _Recorder:
    """mitmproxy addon: persist every in-scope response flow to the evidence table.

    Refuse out-of-scope proxied HTTP requests before forwarding; don't record synthetic denials."""

    def __init__(self, store, scope_policy: ScopePolicy):
        self.store = store
        self.scope_policy = scope_policy

    async def _allowed(self, url):
        policy = self.scope_policy
        if hasattr(self.store, 'scope_policy'):
            async with asyncio.timeout(3):
                policy = await self.store.scope_policy()
        return actions_allowed() and _in_scope(url, policy)

    async def request(self, flow):
        req = flow.request
        try:
            allowed = await self._allowed(req.url)
        except Exception:
            log.exception('proxy scope lookup failed; refusing request')
            allowed = False
        try:
            if req.host_header:
                allowed = allowed and origin(f"{req.scheme}://{req.host_header}") == origin(req.url)
        except ValueError:
            allowed = False
        if not allowed:
            self._deny(flow)

    async def http_connect(self, flow):
        # Refuse an unauthorized HTTPS tunnel before TLS/upstream connection setup.
        url = "https://" + authority(flow.request.host, flow.request.port)
        try:
            allowed = await self._allowed(url)
        except Exception:
            log.exception('proxy scope lookup failed; refusing tunnel')
            allowed = False
        if not allowed:
            self._deny(flow)

    async def error(self, flow):
        self._mark_passthrough(flow)

    async def http_connect_error(self, flow):
        self._mark_passthrough(flow)

    def _mark_passthrough(self, flow) -> None:
        """Fail-open a host when the interception layer (not the target) caused the error.

        A target that is simply down must stay MITM'd + recorded; only proxy/protocol
        failures (HTTP/2 quirks, HEAD-with-body, malformed traffic, client-side TLS
        rejections such as cert pinning) mark the host for transparent passthrough.
        """
        error = getattr(flow, 'error', None)
        if error is None:
            return
        message = str(error).lower()
        if not any(cause in message for cause in _PASSTHROUGH_CAUSE):
            return
        request = getattr(flow, 'request', None)
        if request is None:
            return
        hostname = _hostname(getattr(request, 'host', '') or getattr(request, 'pretty_host', ''))
        if not hostname or hostname in _PASSTHROUGH:
            return
        from mitmproxy import ctx
        try:
            ctx.options.update(ignore_hosts=list(ctx.options.ignore_hosts) + [_passthrough_pattern(hostname)])
        except Exception:
            log.exception('passthrough ignore_hosts update failed')
            return
        _PASSTHROUGH.add(hostname)
        log.warning('MITM failed for %s; falling back to passthrough '
                    '(future requests to this host continue without capture): %s', hostname, error)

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
            # A response to an already forwarded request remains evidence even
            # when scope is revoked while that request is in flight.
            await self.store.record_evidence(
                method=req.method,
                url=req.url,
                status=resp.status_code,
                request={"method": req.method, "url": req.url,
                         "headers": dict(req.headers),
                         "header_pairs": list(req.headers.items(multi=True)),
                         "http_version": req.http_version,
                         "body": req.get_text(strict=False) or ""},
                response={"status": resp.status_code, "headers": dict(resp.headers),
                          "header_pairs": list(resp.headers.items(multi=True)),
                          "http_version": resp.http_version, "reason": resp.reason,
                          "body": resp.get_text(strict=False) or ""},
                request_body=req.raw_content or b'', response_body=resp.raw_content or b'',
                node_id=None)  # task-scope (see module note)
        except Exception:  # noqa: BLE001 — recording must never break the proxy
            log.exception("proxy evidence record failed")


async def start_proxy(store, port: int, confdir: str, scope_policy: ScopePolicy | None = None) -> dict:
    """Start the scoped recording proxy; return the env dict tools should inherit."""
    global _master, _task, _ENV
    from mitmproxy import options
    from mitmproxy.tools.dump import DumpMaster

    if _master is not None:
        raise RuntimeError('a recording proxy is already running in this process')
    from .config import CONFIG
    if CONFIG.proxy_upstream:
        from urllib.parse import urlsplit
        try:
            upstream = urlsplit(CONFIG.proxy_upstream)
            if upstream.scheme not in ('http','https') or not upstream.hostname or upstream.username is not None:
                raise ValueError()
            if upstream.port is not None and not 1 <= upstream.port <= 65535:
                raise ValueError()
        except ValueError:
            raise ValueError('DREAM_PROXY_UPSTREAM must be an HTTP(S) proxy URL without credentials') from None

    os.makedirs(confdir, exist_ok=True)
    opts = options.Options(listen_host="127.0.0.1", listen_port=port,
                           confdir=confdir, ssl_insecure=True)
    _master = DumpMaster(opts, with_termlog=False, with_dumper=False)
    if CONFIG.proxy_upstream:
        opts.update(mode=['upstream:' + CONFIG.proxy_upstream])
    # Don't connect upstream just to sniff a certificate before the HTTP scope hook runs.
    opts.update(connection_strategy="lazy", upstream_cert=False)
    if _PASSTHROUGH:
        opts.update(ignore_hosts=[_passthrough_pattern(h) for h in sorted(_PASSTHROUGH)])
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
