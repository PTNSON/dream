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
from urllib.parse import urlparse

log = logging.getLogger("dream.proxy")

_master = None
_task: asyncio.Task | None = None
_ENV: dict[str, str] = {}
_MAX = 50_000


def _in_scope(url: str, scope_hosts: list[str]) -> bool:
    """A host matches scope if it equals a scope host or is a subdomain of one. An empty
    scope list records everything (back-compat)."""
    if not scope_hosts:
        return True
    host = (urlparse(url).hostname or "").lower()
    return bool(host) and any(host == s or host.endswith("." + s) for s in scope_hosts)


class _Recorder:
    """mitmproxy addon: persist every in-scope response flow to the evidence table.

    Out-of-scope flows (e.g. a tool phoning home to a CDN) are dropped so the evidence
    table stays focused on the authorized target and does not bloat with noise."""

    def __init__(self, store, scope_hosts: list[str] | None = None):
        self.store = store
        self.scope_hosts = [h.lower() for h in (scope_hosts or []) if h]

    async def response(self, flow):  # mitmproxy calls this per completed flow
        try:
            req, resp = flow.request, flow.response
            if resp is None:
                return
            if not _in_scope(req.pretty_url, self.scope_hosts):
                return
            await self.store.record_evidence(
                method=req.method,
                url=req.pretty_url,
                status=resp.status_code,
                request={"method": req.method, "url": req.pretty_url,
                         "headers": dict(req.headers),
                         "body": (req.get_text(strict=False) or "")[:_MAX]},
                response={"status": resp.status_code, "headers": dict(resp.headers),
                          "body": (resp.get_text(strict=False) or "")[:_MAX]},
                node_id=None)  # task-scope (see module note)
        except Exception:  # noqa: BLE001 — recording must never break the proxy
            log.exception("proxy evidence record failed")


async def start_proxy(store, port: int, confdir: str, scope_hosts: list[str] | None = None) -> dict:
    """Start the recording proxy; returns the env dict tools should inherit. Only flows whose
    host is in scope_hosts (or any subdomain) are recorded; an empty list records all."""
    global _master, _task, _ENV
    from mitmproxy import options
    from mitmproxy.tools.dump import DumpMaster

    os.makedirs(confdir, exist_ok=True)
    opts = options.Options(listen_host="127.0.0.1", listen_port=port,
                           confdir=confdir, ssl_insecure=True)
    _master = DumpMaster(opts, with_termlog=False, with_dumper=False)
    _master.addons.add(_Recorder(store, scope_hosts))
    _task = asyncio.create_task(_master.run())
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
    finally:
        _master, _task = None, None
        _ENV.clear()


def proxy_env() -> dict:
    """Env vars for subprocesses (curl/tools) to route + trust the proxy. {} when off."""
    return {k: v for k, v in _ENV.items() if not k.startswith("_")}


def proxy_httpx() -> tuple[str | None, str | None]:
    """(proxy_url, ca_path) for httpx to route through the proxy, or (None, None) when off."""
    return (_ENV.get("_URL"), _ENV.get("_CA")) if _ENV else (None, None)
