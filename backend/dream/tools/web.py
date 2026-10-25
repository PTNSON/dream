"""Web tools — web_fetch / http_request (+ optional web_search).

http_request is the key recon/probe capability: send an arbitrary request and read the FULL
response (status + headers + body) — so an agent can fingerprint, enumerate, and manually
probe (e.g. send `?id=1'` and inspect the error/body). Requests are:
  - SCOPE-CHECKED: if the task has a scope, the target host must be in it (else refused);
  - RECORDED as evidence (anchored to the agent's intent), the proxy stand-in.

Authorization: only hit systems you own or are explicitly authorized to test.
"""
from __future__ import annotations

from typing import Optional
from urllib.parse import urlparse

import httpx
from langchain_core.tools import StructuredTool

from ..config import CONFIG
from ..proxy import proxy_httpx
from ._spill import spill

_MAX_BODY = 50_000  # cap stored in evidence; the model sees a spilled head+pointer


async def _in_scope(store, url: str) -> tuple[bool, str]:
    if store is None:
        return True, ""
    host = (urlparse(url if "://" in url else "http://" + url).hostname or "").lower()
    hosts = await store.scope_hosts()
    if not hosts:
        return True, ""  # no scope defined -> no restriction
    if host and any(host == h or host.endswith("." + h) for h in hosts):
        return True, ""
    return False, f"host '{host}' is out of task scope {sorted(hosts)}"


def make_web_tools(store, intent_id: Optional[int], workdir: str) -> list:
    async def _do(method: str, url: str, headers: Optional[dict], body: Optional[str],
                  params: Optional[dict]) -> dict:
        ok, why = await _in_scope(store, url)
        if not ok:
            return {"blocked": True, "reason": why}
        # When the recording proxy is on, route through it (it captures the evidence);
        # otherwise go direct and record at this tool.
        purl, ca = proxy_httpx()
        client_kw = {"follow_redirects": True, "timeout": 20}
        if purl:
            client_kw["proxy"] = purl
            client_kw["verify"] = ca
        try:
            async with httpx.AsyncClient(**client_kw) as client:
                resp = await client.request(method.upper(), url, headers=headers,
                                            content=body, params=params)
        except Exception as e:  # noqa: BLE001
            return {"error": str(e)}
        full = resp.text
        # Record ONCE. When the proxy is on it captures this flow (and all shell traffic),
        # so self-record only when the proxy is off — avoids duplicate evidence rows. If the
        # proxy failed to start, purl is None here, so this fallback still fires.
        if CONFIG.evidence_enabled and store is not None and not purl:
            await store.record_evidence(
                method=method.upper(), url=str(resp.url), status=resp.status_code,
                request={"method": method.upper(), "url": url, "headers": headers or {},
                         "body": body, "params": params or {}},
                response={"status": resp.status_code, "headers": dict(resp.headers),
                          "body": full[:_MAX_BODY]},
                node_id=intent_id)
        return {"url": str(resp.url), "status": resp.status_code,
                "headers": dict(resp.headers), "body": spill(full, workdir, "http")}

    async def http_request(method: str, url: str, headers: Optional[dict] = None,
                           body: Optional[str] = None, params: Optional[dict] = None) -> dict:
        """Send an HTTP request and return status + headers + body (scope-checked, recorded)."""
        return await _do(method, url, headers, body, params)

    async def web_fetch(url: str) -> dict:
        """GET a URL and return status + headers + body (convenience over http_request)."""
        return await _do("GET", url, None, None, None)

    tools = [
        StructuredTool.from_function(coroutine=http_request, name="http_request",
            description="Send an arbitrary HTTP request (authorized scope only) and read the "
                        "full response body — for fingerprinting, enumeration, and probing."),
        StructuredTool.from_function(coroutine=web_fetch, name="web_fetch",
            description="Fetch a URL (GET) and return its response body and headers."),
    ]

    if CONFIG.websearch_enabled:
        async def web_search(query: str, max_results: int = 5) -> list:
            """Search the web (DuckDuckGo). Requires the 'ddgs' package."""
            try:
                from ddgs import DDGS  # type: ignore
            except Exception:  # noqa: BLE001
                return [{"error": "web search unavailable: pip install ddgs"}]
            with DDGS() as ddg:
                return list(ddg.text(query, max_results=max_results))

        tools.append(StructuredTool.from_function(coroutine=web_search, name="web_search",
            description="Search the web for background information (optional backend)."))
    return tools
