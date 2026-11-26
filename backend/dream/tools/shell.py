"""Shell + sleep tools — the command-execution tools (Bash/Sleep).

run_command is the worker's "hands". Every command passes the Guard first (denylist +
approve/deny/allow), runs in the agent's working directory with a timeout, and is logged as
activity so other workers can reuse it.

Authorization: use only against systems you own or are explicitly authorized to test, and
prefer running the whole system inside an isolated container/VM.
"""
from __future__ import annotations

import asyncio
import os
from typing import Optional

from langchain_core.tools import StructuredTool

from ..config import CONFIG
from ..execution import require_actions
from ..guard import get_guard
from ..processes import run_shell
from ..recovery import verify_owner
from ..proxy import proxy_env
from ._spill import spill

_SLEEP_CAP = 30.0

RUN_COMMAND_DESC = ("Run a shell command in the working dir (authorized targets only; "
                    "guard-gated, with a timeout).")

# Shell-hint catalog: non-callable declarations of the CLI tools installed in the backend
# image. Seeded into registry_custom_tools as kind="shell" (DB-editable, bound per agent) and
# appended to run_command's description at assembly — the Weaver kind="shell" model. The
# flags/paths themselves live in the matching skill, not here.
_HINT_PREAMBLE = (
    "These specialized CLI tools are installed and run directly via the Bash tool (one "
    "command per call). Each line says WHAT a tool is for and which skill carries its "
    "flags and this environment's wordlist paths. When your intent calls for one of these "
    "jobs, PREFER the matching specialized tool over a hand-rolled curl/python loop, and "
    "load the skill named on its line with skill(name) to get this environment's wordlist "
    "paths, scoping/anti-loop discipline, and how to record results.")
_HINT_CLOSER = ("Match the tool to the job: for specialized work (directory/parameter "
                "fuzzing, CVE scanning, SQLi/XSS/SSTI, fingerprinting) use the specialized "
                "CLI and load its skill rather than improvising with curl. curl/wget stay "
                "fine for simple one-off HTTP checks.")

# (key, description) in display order. Each line names the skill that carries its flags.
SEED_SHELL_HINTS: list[tuple[str, str]] = [
    ("httpx-toolkit", "reachability + tech/status fingerprint, run first (skill: web-recon)"),
    ("whatweb", "CMS/framework/library + version fingerprint (skill: web-recon)"),
    ("wafw00f", "WAF detection (skill: web-recon)"),
    ("testssl.sh", "TLS protocol/cipher/cert audit, HTTPS (skill: web-recon)"),
    ("corsy", "CORS misconfiguration (skill: web-recon)"),
    ("katana", "crawl the site for endpoints, parses JS (skill: web-recon)"),
    ("jsluice", "mine URLs/secrets/paths out of JavaScript (skill: web-recon)"),
    ("ffuf", "directory/file/parameter brute-force (skill: web-discovery)"),
    ("arjun", "hidden GET/POST parameter discovery (skill: web-discovery)"),
    ("kr", "kiterunner API route brute-force (skill: web-discovery)"),
    ("OpenRedireX", "open-redirect testing (skill: web-discovery)"),
    ("crlfuzz", "CRLF / header injection (skill: web-discovery)"),
    ("nomore403", "403/401/40x bypass (skill: web-discovery)"),
    ("sqlmap", "SQL injection (skill: web-exploit)"),
    ("dalfox", "XSS payload spray (skill: web-exploit)"),
    ("xsstrike", "context-aware / WAF-aware XSS (skill: web-exploit)"),
    ("sstimap", "server-side template injection (skill: web-exploit)"),
    ("smuggler", "HTTP request smuggling (skill: web-exploit)"),
    ("nuclei", "template-based vulnerability scan (skill: web-scan)"),
    ("nikto", "web-server misconfiguration (skill: web-scan)"),
    ("jwt_tool", "JWT signing/alg attacks (skill: web-scan)"),
    ("clairvoyance", "recover a GraphQL schema (skill: web-scan)"),
    ("curl, wget, jq, nmap, rg, whois, nc, dig",
     "also installed — general HTTP, download, JSON, port scan, grep, whois, netcat, DNS"),
]


def compose_run_command_description(hints) -> str:
    """run_command's base description plus DB-sourced shell-hint rows.

    hints: ordered list of mappings with 'key' and 'description'. Empty → base only.
    """
    if not hints:
        return RUN_COMMAND_DESC
    lines = "\n".join(f"- {h['key']}: {h['description']}" for h in hints)
    return f"{RUN_COMMAND_DESC}\n\n{_HINT_PREAMBLE}\n\n{lines}\n\n{_HINT_CLOSER}"


def make_shell_tools(store, intent_id: Optional[int], workdir: str) -> list:
    os.makedirs(workdir, exist_ok=True)

    async def run_command(command: str) -> dict:
        """Run a shell command in the working dir (authorized targets only; guard-gated)."""
        require_actions()
        ok, reason = await get_guard().authorize(command)
        if not ok:
            return {"blocked": True, "reason": reason}
        # Route subprocess HTTP(S) through the recording proxy + trust its CA, so curl/tools
        # traffic is captured as evidence (empty when the proxy is off).
        pe = proxy_env()
        env = {**os.environ, **pe} if pe else None
        if CONFIG.browser_enabled and store is not None and intent_id is not None:
            from ..browser_runtime import BrowserRun
            browser = BrowserRun(store, intent_id, workdir)
            browser.prepare()
            env = {**os.environ, **(env or {}), **browser.environment(cli=True)}
        try:
            await verify_owner()
            require_actions()  # Approval may have waited until after the budget expired.
            rc, out, timed_out = await run_shell(command, workdir, env, CONFIG.command_timeout)
        except Exception as e:  # noqa: BLE001
            return {"error": str(e)}
        full = out.decode("utf-8", errors="replace")
        if store is not None:
            await store.append_activity("worker", "tool_use", f"$ {command}",
                                        full[:50_000], node_id=intent_id)
        return {"exit_code": rc, "timed_out": timed_out, "output": spill(full, workdir, "cmd")}

    async def sleep(seconds: float) -> str:
        await asyncio.sleep(min(float(seconds), _SLEEP_CAP))
        return f"slept {min(float(seconds), _SLEEP_CAP)}s"

    tools = [
        StructuredTool.from_function(coroutine=sleep, name="sleep",
            description="Pause briefly (e.g. before re-checking an async result)."),
    ]
    if CONFIG.command_enabled:
        tools.insert(0, StructuredTool.from_function(
            coroutine=run_command, name="Bash", description=RUN_COMMAND_DESC))
    return tools
