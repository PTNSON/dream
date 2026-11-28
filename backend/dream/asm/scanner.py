"""Surface scanner: the api-recon skill's parsers driven over an injected fetch.

In production the fetch is the scope-checked, evidence-recording HTTP engine (prescan.scoped_fetch),
so the scanner can never reach a host outside the task scope. It does not run the skill scripts as
processes: their raw urllib calls would bypass that scope gate.

A single-page app answers every unknown path with 200 + index.html. The scanner fingerprints that
page with a random path first and discards any probe that returns it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import functools
import hashlib
import importlib.util
import pathlib
import re
import uuid
from typing import Awaitable, Callable
from urllib.parse import urljoin

from ..config import CONFIG
from ..scope import origin
from . import openapi
from .headers import hygiene_factors, waf_names
from .profiles import ScanProfile
from .scoring import normalize_identifier

# fetch(method, url, follow_redirects=...) -> {"status","headers","body"} | {"blocked":..} | {"error":..}
Fetch = Callable[..., Awaitable[dict]]

AUTH_PATH = re.compile(r"(login|logout|register|signup|sign-up|password|reset|oauth|token|auth|2fa|whoami)", re.I)
API_PATH = re.compile(r"/(api|rest|graphql|v\d+)(/|$)", re.I)
PATH_PARAM = re.compile(r"\{(\w+)\}|\$\{(\w+)\}|/:(\w+)")
SCRIPT_SRC = re.compile(r'<script[^>]+src="([^"]+)"', re.I)
# A quoted relative route built with a query string: `/rest/user/x?email=`, "./redirect?to=" or
# `${this.hostServer}/rest/products/search?q=${t}` (a host expression in front is allowed; a
# protocol-relative "//other.host/..." is not). The parameter names are what DAST/XSS tools need.
QUERY_ROUTE = re.compile(r"""["'`](?:\$\{[\w.]{1,60}\})?\.?(/(?!/)[\w/.-]*)\?"""
                         r"""([A-Za-z_][\w.]*=[^"'`&]*(?:&[A-Za-z_][\w.]*=[^"'`&]*)*)""")
QUERY_NAME = re.compile(r"(?:^|&)([A-Za-z_][\w.]*)=")
TECH_HEADERS = ("server", "x-powered-by", "x-aspnet-version", "x-generator")
# Served-markup markers: e.g. Angular adds ng-version only at runtime, but its root tag is in index.html.
HTML_TECH = (("ng-version", "Angular"), ("<app-root", "Angular"), ("data-reactroot", "React"), ("__NEXT_DATA__", "Next.js"),
             ("wp-content", "WordPress"), ("data-v-", "Vue"))


@functools.lru_cache(maxsize=1)
def _harvest():
    """The api-recon skill's pure parsers (extract_endpoints / extract_routes / chunk_urls)."""
    path = pathlib.Path(CONFIG.skills_dir) / "api-recon" / "scripts" / "harvest_static.py"
    spec = importlib.util.spec_from_file_location("dream_skill_harvest_static", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _digest(body) -> str:
    return hashlib.sha256(str(body).encode("utf-8", "replace")).hexdigest()


def _tech(response: dict) -> set[str]:
    headers = {str(k).lower(): str(v) for k, v in (response.get("headers") or {}).items()}
    found = {headers[h].split("/")[0].strip() for h in TECH_HEADERS if headers.get(h)}
    body = str(response.get("body") or "")[:200000]
    return found | {name for marker, name in HTML_TECH if marker in body}


def _same_origin(url: str, base: str) -> bool:
    try:
        return origin(url) == base
    except ValueError:  # data:, javascript:, malformed
        return False


def _classify(path: str) -> str:
    if AUTH_PATH.search(path):
        return "auth_surface"
    return "api_route" if API_PATH.search(path) else "js_route"


@dataclass
class ScanResult:
    items: list[dict] = field(default_factory=list)   # {url, method, asset_type, params, tech_stack, auth_required, hygiene}
    requests: int = 0
    errors: list[str] = field(default_factory=list)
    truncated: bool = False                           # stopped at the profile's max_requests


class _Scan:
    def __init__(self, base_url: str, profile: ScanProfile, fetch: Fetch):
        self.base, self.profile, self.fetch = origin(base_url), profile, fetch
        self.result, self.items, self.site_tech, self.soft404 = ScanResult(), {}, set(), None

    async def get(self, url: str) -> dict | None:
        if self.result.requests >= self.profile.max_requests:
            self.result.truncated = True
            return None
        self.result.requests += 1
        try:
            response = await self.fetch("GET", url, follow_redirects=True)
        except Exception as error:  # noqa: BLE001 — one failed request must not end the scan
            self.result.errors.append(f"{url}: {error}"[:300])
            return None
        if response.get("blocked") or response.get("error"):
            self.result.errors.append(f"{url}: {response.get('reason') or response.get('error')}"[:300])
            return None
        return response

    def found(self, response: dict) -> bool:
        """A real answer: 2xx that is not the SPA fallback page, or an auth challenge."""
        status = response.get("status") or 0
        if status in (401, 403):
            return True
        return 200 <= status < 300 and _digest(response.get("body")) != self.soft404

    def add(self, path: str, asset_type: str, response: dict | None = None, *, method: str = "GET",
            params=(), auth_required: bool | None = None) -> None:
        # Concatenate, never urljoin: "host:8080/x" from a JS string would parse as a scheme
        # and move the exposure to another host.
        url = self.base + "/" + path.lstrip("/")
        try:  # key by the stored identity, so "/" and "//" from JS stay one item; first type wins
            key = (normalize_identifier(url), method)
        except ValueError:
            return
        item = self.items.setdefault(key, {
            "url": url, "method": method, "asset_type": asset_type, "params": set(),
            "tech_stack": set(), "auth_required": None, "hygiene": set()})
        item["params"] |= {p for groups in PATH_PARAM.findall(path) for p in groups if p} | set(params)
        if auth_required is not None:
            item["auth_required"] = auth_required
        if response is not None:
            self.observe(item, response)

    @staticmethod
    def observe(item: dict, response: dict) -> None:
        item["tech_stack"] |= _tech(response) | waf_names(response)
        item["hygiene"] |= set(hygiene_factors(item["url"], response))
        status = response.get("status") or 0
        item["auth_required"] = True if status in (401, 403) else (False if 200 <= status < 300 else None)

    async def run(self) -> ScanResult:
        entry = await self.get(self.base + "/")
        if entry is None:
            return self.result
        self.site_tech = _tech(entry) | waf_names(entry)
        fallback = await self.get(f"{self.base}/{uuid.uuid4().hex}")
        if fallback is not None and 200 <= (fallback.get("status") or 0) < 300:
            self.soft404 = _digest(fallback.get("body"))
        self.add("/", "endpoint", entry)
        await self.mine_js(str(entry.get("body") or ""))
        if self.profile.probe_discovered:
            await self.probe_discovered()
        for probe in self.profile.probes:
            response = await self.get(self.base + probe.path)
            if response is not None and self.found(response):
                self.add(probe.path, probe.asset_type, response)
        if self.profile.openapi:
            await self.read_api_docs()
        for item in self.items.values():
            item.update(tech_stack=sorted(item["tech_stack"] | self.site_tech),
                        params=sorted(item["params"]), hygiene=sorted(item["hygiene"]))
            self.result.items.append(item)
        return self.result

    async def read_api_docs(self) -> None:
        """Expand each found API doc into its documented operations (path + method + params)."""
        docs = [item["url"] for item in self.items.values() if item["asset_type"] == "api_doc"]
        for doc_url in docs:
            for url in openapi.candidate_urls(doc_url):
                response = await self.get(url)
                if response is None or not self.found(response):
                    continue
                spec = openapi.load_document(response.get("body"))
                if spec is None:
                    continue
                for op in openapi.operations(spec):
                    self.add(op["path"], "auth_surface" if AUTH_PATH.search(op["path"]) else "api_route",
                             method=op["method"], params=op["params"], auth_required=op["auth_required"])
                break  # one spec per doc URL

    async def mine_js(self, html: str) -> None:
        if not self.profile.js_max_files:
            return
        try:
            harvest = _harvest()
        except Exception as error:  # noqa: BLE001 — a missing/broken skill file disables JS mining only
            self.result.errors.append(f"api-recon parsers unavailable: {error}"[:300])
            return
        queue = [u for u in (urljoin(self.base + "/", s) for s in SCRIPT_SRC.findall(html))
                 if _same_origin(u, self.base)]
        seen: set[str] = set()
        while queue and len(seen) < self.profile.js_max_files:
            url = queue.pop(0)
            if url in seen:
                continue
            seen.add(url)
            response = await self.get(url)
            if response is None or not 200 <= (response.get("status") or 0) < 300:
                continue
            text = str(response.get("body") or "")
            queue += [u for u in harvest.chunk_urls(self.base, text) if _same_origin(u, self.base)]
            api, other = harvest.extract_endpoints(text)
            for path in api | other | harvest.extract_routes(text):
                self.add(path, _classify(path))
            for path, query in QUERY_ROUTE.findall(text):
                if len(path) > 1:
                    self.add(path, _classify(path), params=QUERY_NAME.findall(query))

    async def probe_discovered(self) -> None:
        for key, item in list(self.items.items()):
            if item["asset_type"] == "endpoint":
                continue
            response = await self.get(item["url"])
            if response is None:
                continue
            if response.get("status") == 404 and item["asset_type"] != "js_route":
                del self.items[key]  # a client-side route can 404 on the server; an API route cannot
            elif self.found(response):
                self.observe(item, response)


async def scan_surface(base_url: str, profile: ScanProfile, fetch: Fetch) -> ScanResult:
    return await _Scan(base_url, profile, fetch).run()
