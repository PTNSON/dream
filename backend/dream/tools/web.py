"""Web tools — web_fetch / http_request (+ optional web_search).

http_request is the key recon/probe capability: send an arbitrary request and read the FULL
response (status + headers + body) — so an agent can fingerprint, enumerate, and manually
probe (e.g. send `?id=1'` and inspect the error/body). Requests are:
  - SCOPE-CHECKED: every hop must match the task's typed scope (empty scope refuses);
  - RECORDED as evidence (anchored to the agent's intent), the proxy stand-in.

Authorization: only hit systems you own or are explicitly authorized to test.
"""
from __future__ import annotations

from typing import Optional

import httpx
from langchain_core.tools import StructuredTool

from ..config import CONFIG
from ..execution import require_actions
from ..recovery import verify_owner
from ..proxy import proxy_httpx
from ..scope import origin
from ._spill import spill

async def _in_scope(store, url: str) -> tuple[bool, str]:
    if store is None:
        return False, "No task scope is available; HTTP requests are blocked."
    policy = await store.scope_policy()
    if policy.allows_url(url):
        return True, ""
    return False, f"URL '{url}' is outside the registered task scope (or the scope is empty)."


def make_web_tools(store, intent_id: Optional[int], workdir: str) -> list:
    async def _do(method: str, url: str, headers: Optional[dict], body: Optional[str],
                  params: Optional[dict]) -> dict:
        require_actions()
        ok, why = await _in_scope(store, url)
        if not ok:
            return {"blocked": True, "reason": why}
        # When the recording proxy is on, route through it (it captures the evidence);
        # otherwise go direct and record at this tool.
        purl, ca = proxy_httpx()
        client_kw = {"follow_redirects": False, "timeout": 20, "trust_env": False}
        if purl:
            client_kw["proxy"] = purl
            client_kw["verify"] = ca
        try:
            async with httpx.AsyncClient(**client_kw) as client:
                req = client.build_request(method.upper(), url, headers=headers, content=body, params=params)
                for hop in range(21):
                    # Check the prepared URL, including each redirect, before any send.
                    ok, why = await _in_scope(store, str(req.url))
                    if not ok:
                        return {"blocked": True, "reason": why, "url": str(req.url)}
                    if origin(f"{req.url.scheme}://{req.headers['host']}") != origin(str(req.url)):
                        return {"blocked": True, "reason": "Host header must match the request URL authority."}
                    await verify_owner()
                    require_actions()  # Recheck after scope lookup / client setup.
                    resp = await client.send(req, follow_redirects=False)
                    # Persist EVERY response, including a redirect whose destination is blocked.
                    if CONFIG.evidence_enabled and store is not None and not purl:
                        await store.record_evidence(
                            method=req.method, url=str(req.url), status=resp.status_code,
                            request={"method": req.method, "url": str(req.url), "headers": dict(req.headers),
                                     "header_pairs": list(req.headers.multi_items()),
                                     "body": req.content.decode("utf-8", errors="replace")},
                            response={"status": resp.status_code, "headers": dict(resp.headers),
                                      "body_representation": "decoded",
                                      "header_pairs": list(resp.headers.multi_items()),
                                      "body": resp.text}, node_id=intent_id,
                            request_body=req.content, response_body=resp.content)
                    if resp.next_request is None:
                        break
                    req = resp.next_request  # HTTPX preserves redirect method/cookie/auth semantics.
                else:
                    return {"error": "redirect limit exceeded (20)"}
        except Exception as e:  # noqa: BLE001
            if isinstance(e, httpx.ConnectError) and "refused" in str(e).lower() and hasattr(store, "append_activity"):
                await store.append_activity("web", "target_unreachable", origin(url),
                                            str(e)[:500], node_id=intent_id)
            return {"error": str(e)}
        full = resp.text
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
