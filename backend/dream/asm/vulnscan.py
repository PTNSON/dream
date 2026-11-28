"""Light vulnerability scan: nuclei / dalfox / crlfuzz hits as UNCONFIRMED signals on exposures.

Scope: these binaries open their own connections, which would bypass the scope-checked HTTP engine.
So every tool is pointed at Dream's scoped recording proxy (proxy.py refuses out-of-scope requests
and records evidence) with its explicit proxy flag AND the proxy env vars; with no proxy the step is
skipped. Tools only receive URLs of exposures that already passed scope.

Nuclei runs only the templates bundled in nuclei_templates/ with update checks and interactsh off,
so nothing is downloaded. Hits never become findings; agents confirm them.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import pathlib
import shutil
import tempfile
import time
from typing import Awaitable, Callable
from urllib.parse import urlsplit

from ..config import CONFIG
from ..scope import origin
from .profiles import VulnScan
from .scoring import normalize_identifier

log = logging.getLogger("dream.asm")
TEMPLATES = pathlib.Path(__file__).with_name("nuclei_templates")
MAX_OUTPUT = 2_000_000          # bytes of tool stdout we parse; the rest is dropped
MAX_DALFOX_TARGETS = 10
_PROXY_LOCK = asyncio.Lock()    # proxy.py holds one proxy per process: one vuln step at a time

# runner(argv, env, timeout_seconds) -> stdout text (killed at timeout; partial output kept)
Runner = Callable[[list[str], dict, float], Awaitable[str]]


async def run_process(argv: list[str], env: dict, timeout: float) -> str:
    proc = await asyncio.create_subprocess_exec(
        *argv, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, env={**os.environ, **env})
    chunks, size = [], 0
    try:
        async with asyncio.timeout(max(1.0, timeout)):
            while chunk := await proc.stdout.read(65536):
                if size < MAX_OUTPUT:
                    chunks.append(chunk)
                size += len(chunk)
            await proc.wait()
    except TimeoutError:
        log.info("asm vuln scan: %s hit its time budget; keeping partial output", argv[0])
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    return b"".join(chunks)[:MAX_OUTPUT].decode("utf-8", "replace")


@contextlib.asynccontextmanager
async def scoped_proxy(store):
    """Yield the URL of a short-lived scoped recording proxy for this store, or None if unavailable."""
    if not CONFIG.proxy_enabled:
        yield None
        return
    from .. import proxy as proxymod
    async with _PROXY_LOCK:
        try:
            env = await proxymod.start_proxy(store, 0, CONFIG.proxy_confdir,
                                             scope_policy=await store.scope_policy())
        except Exception:  # noqa: BLE001 — e.g. a proxy already running in this process
            log.exception("asm vuln scan: could not start a scoped proxy")
            yield None
            return
        try:
            yield env["_URL"]
        finally:
            await proxymod.stop_proxy()


def _url_with_values(item: dict) -> str | None:
    """A concrete GET URL for an exposure with query params (identifier keeps names only)."""
    if item.get("method", "GET") != "GET" or "{" in item["identifier"]:
        return None
    parts = urlsplit(item["identifier"])
    names = [n for n in parts.query.split("&") if n] or list(item.get("params") or [])
    if not names:
        return None
    return parts._replace(query="&".join(f"{n}=1" for n in names)).geturl()


def parse_nuclei(text: str) -> list[dict]:
    hits = []
    for line in text.splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if isinstance(d, dict) and isinstance(d.get("template-id"), str):
            info = d.get("info") if isinstance(d.get("info"), dict) else {}
            hits.append({"tool": "nuclei", "id": d["template-id"], "name": str(info.get("name") or ""),
                         "severity": str(info.get("severity") or "info").lower(),
                         "matched_url": str(d.get("matched-at") or d.get("url") or "")})
    return hits


def parse_dalfox(text: str, target: str) -> list[dict]:
    hits = []
    for line in text.splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if not isinstance(d, dict) or "meta" in d:
            continue
        param = str(d.get("param") or d.get("parameter") or "")
        kind = str(d.get("type") or d.get("poc_type") or "").upper()[:1]
        severity = str(d.get("severity") or ("high" if kind == "V" else "medium")).lower()
        hits.append({"tool": "dalfox", "id": f"xss:{param}" if param else "xss", "severity": severity,
                     "name": "Reflected/DOM XSS candidate", "matched_url": target})
    return hits


def parse_crlfuzz(text: str) -> list[dict]:
    return [{"tool": "crlfuzz", "id": "crlf-injection", "name": "CRLF injection candidate",
             "severity": "medium", "matched_url": word}
            for line in text.splitlines() for word in line.split() if word.startswith(("http://", "https://"))]


async def vuln_scan(store, base_url: str, cfg: VulnScan, exposures: list[dict], *,
                    runner: Runner = run_process, proxy=None, which=shutil.which) -> dict:
    """Run the configured tools; return {"status", "reason"?, "hits": [signal]} (hits are in-origin only).

    exposures: [{identifier, method, params, exposure_score}] already persisted by the scan.
    proxy: async context manager yielding a proxy URL or None (default: scoped_proxy(store))."""
    base = origin(base_url)
    tools = [t for t in cfg.tools if which(t)]
    if not tools:
        return {"status": "skipped", "reason": "no scanner binary installed", "hits": []}
    deadline = time.monotonic() + cfg.budget_seconds
    # Parameter-driven tools (nuclei DAST, dalfox) get the riskiest exposures that HAVE parameters;
    # the overall top-N is mostly files and docs with nothing to inject into.
    ranked = sorted(exposures, key=lambda x: -x.get("exposure_score", 0))
    targets = [u for u in (_url_with_values(x) for x in ranked) if u][:cfg.top_n]
    hits: list[dict] = []
    async with (proxy if proxy is not None else scoped_proxy(store)) as proxy_url:
        if not proxy_url:
            return {"status": "skipped", "reason": "no scoped proxy", "hits": []}
        env = {k: proxy_url for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy")}
        env["NO_PROXY"] = env["no_proxy"] = ""  # nothing bypasses the proxy
        with tempfile.TemporaryDirectory(prefix="dream-asm-vuln-") as tmp:
            for tool in tools:
                left = deadline - time.monotonic()
                if left <= 1:
                    break
                if tool == "nuclei":
                    hits += await _nuclei(runner, env, proxy_url, cfg, base, targets, tmp, deadline)
                elif tool == "dalfox":
                    hits += await _dalfox(runner, env, proxy_url, cfg, targets, deadline)
                elif tool == "crlfuzz":
                    hits += parse_crlfuzz(await runner(
                        ["crlfuzz", "-u", base + "/", "-s", "-c", str(min(cfg.rate_limit, 5)), "-x", proxy_url],
                        env, left))
    in_origin = []
    for h in hits:
        try:
            if origin(h["matched_url"]) == base:
                in_origin.append(h)
        except ValueError:
            continue
    status = "completed" if time.monotonic() < deadline else "partial"
    return {"status": status, "hits": in_origin}


async def _nuclei(runner, env, proxy_url, cfg, base, urls, tmp, deadline) -> list[dict]:
    common = ["nuclei", "-jsonl", "-silent", "-nc", "-duc", "-ni", "-or", "-ot", "-p", proxy_url,
              "-rl", str(cfg.rate_limit), "-timeout", "10", "-retries", "0"]
    hits = parse_nuclei(await runner(common + ["-u", base + "/", "-t", str(TEMPLATES / "root")],
                                     env, deadline - time.monotonic()))
    if urls and deadline - time.monotonic() > 1:
        targets = pathlib.Path(tmp) / "dast-targets.txt"
        targets.write_text("\n".join(urls) + "\n", encoding="utf-8")
        hits += parse_nuclei(await runner(common + ["-dast", "-l", str(targets), "-t", str(TEMPLATES / "dast")],
                                          env, deadline - time.monotonic()))
    return hits


async def _dalfox(runner, env, proxy_url, cfg, urls, deadline) -> list[dict]:
    hits = []
    for url in urls[:MAX_DALFOX_TARGETS]:
        left = deadline - time.monotonic()
        if left <= 1:
            break
        hits += parse_dalfox(await runner(
            ["dalfox", "url", url, "-S", "--no-color", "-f", "jsonl", "--proxy", proxy_url,
             "--rate-limit", str(cfg.rate_limit), "--max-payloads-per-param", "30", "--skip-mining",
             "--timeout", "10", "--scan-timeout", str(int(max(1, min(left, 60))))], env, left), url)
    return hits


def exposure_for(hit: dict, known: dict[str, dict]) -> tuple[str, dict | None]:
    """(normalized identifier, the known exposure it belongs to or None)."""
    identifier = normalize_identifier(hit["matched_url"])
    if identifier in known:
        return identifier, known[identifier]
    bare = urlsplit(identifier)._replace(query="").geturl()  # a DAST hit carries the payload's params
    return identifier, known.get(bare)
