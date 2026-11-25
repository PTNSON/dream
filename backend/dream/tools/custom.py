"""Operator-defined custom tools (command / script / http).

Rows live in registry_custom_tools and are authored in the System UI, never by the model.
Each kind runs through an existing safety gate so no new execution path is introduced:
  - command: rendered shell template → the Bash path (Guard + run_shell + proxy + spill);
  - http:    rendered request → the scope-checked HTTP engine via make_http_caller (every hop);
  - script:  operator Python written to a temp file and run via run_shell, gated by the same
             DREAM_CMD_ENABLED switch as the shell; parameters arrive through TOOL_* env vars.

Tools are surfaced with the single-"payload" convention shared with MCP tools (mcp_runtime):
the model passes a JSON object of named arguments, described in the tool's description.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import sys
import tempfile
from typing import Optional

from langchain_core.tools import StructuredTool

from ..config import CONFIG
from ..execution import require_actions
from ..guard import get_guard
from ..processes import run_shell
from ..proxy import proxy_env
from ..recovery import verify_owner
from ._spill import spill
from ..mcp_runtime import _PayloadInput, _arg_docs

_PLACEHOLDER = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


def _render(template: str, params: dict, *, quote: bool) -> str:
    """Substitute {name} placeholders with params. Shell-quote each value when quote=True."""
    def sub(match: re.Match) -> str:
        value = params.get(match.group(1), "")
        text = "" if value is None else str(value)
        return shlex.quote(text) if quote else text
    return _PLACEHOLDER.sub(sub, template or "")


def _timeout_seconds(timeout_ms, default: float) -> float:
    try:
        ms = int(timeout_ms)
    except (TypeError, ValueError):
        ms = 0
    return ms / 1000 if ms > 0 else default


async def _run_command(store, intent_id, workdir, spec: dict, params: dict) -> dict:
    command = _render(spec.get("command", ""), params, quote=True)
    if not command.strip():
        return {"error": "custom command template is empty"}
    ok, reason = await get_guard().authorize(command)
    if not ok:
        return {"blocked": True, "reason": reason}
    pe = proxy_env()
    env = {**os.environ, **pe} if pe else None
    try:
        await verify_owner()
        require_actions()
        rc, out, timed_out = await run_shell(
            command, workdir, env, _timeout_seconds(spec.get("timeout_ms"), CONFIG.command_timeout))
    except Exception as error:  # noqa: BLE001
        return {"error": str(error)}
    full = out.decode("utf-8", errors="replace")
    if store is not None:
        await store.append_activity("worker", "tool_use", f"$ {command}", full[:50_000], node_id=intent_id)
    return {"exit_code": rc, "timed_out": timed_out, "output": spill(full, workdir, "cmd")}


async def _run_script(store, intent_id, workdir, key: str, spec: dict, params: dict) -> dict:
    if not CONFIG.command_enabled:
        return {"blocked": True,
                "reason": "script tools require shell execution; enable DREAM_CMD_ENABLED."}
    code = spec.get("code", "")
    if not code.strip():
        return {"error": "custom script code is empty"}
    tools_dir = os.path.join(workdir, ".tools")
    os.makedirs(tools_dir, exist_ok=True)
    fd, path = tempfile.mkstemp(prefix=f"{key}-", suffix=".py", dir=tools_dir)
    os.close(fd)
    try:
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(code)
        pe = proxy_env()
        env = {**os.environ, **(pe or {})}
        # Parameters reach the script through env: TOOL_PARAMS (full JSON) and TOOL_<NAME>
        # for each scalar, mirroring the MCP payload convention without a stdin pipe.
        env["TOOL_PARAMS"] = json.dumps(params)
        for name, value in params.items():
            if isinstance(value, (str, int, float, bool)):
                env[f"TOOL_{name.upper()}"] = str(value)
        try:
            await verify_owner()
            require_actions()
            rc, out, timed_out = await run_shell(
                f"{shlex.quote(sys.executable)} {shlex.quote(path)}", workdir, env,
                _timeout_seconds(spec.get("timeout_ms"), CONFIG.command_timeout))
        except Exception as error:  # noqa: BLE001
            return {"error": str(error)}
        full = out.decode("utf-8", errors="replace")
        if store is not None:
            await store.append_activity("worker", "tool_use", f"script:{key}", full[:50_000], node_id=intent_id)
        return {"exit_code": rc, "timed_out": timed_out, "output": spill(full, workdir, "cmd")}
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


async def _run_http(http_caller, spec: dict, params: dict) -> dict:
    if http_caller is None:
        return {"error": "HTTP tools are unavailable (no task scope)."}
    method = (_render(spec.get("method", ""), params, quote=False).strip() or "GET").upper()
    url = _render(spec.get("url", ""), params, quote=False).strip()
    if not url:
        return {"error": "custom HTTP url is empty"}
    headers = {k: _render(str(v), params, quote=False)
               for k, v in (spec.get("headers") or {}).items()} or None
    body = _render(spec.get("body", ""), params, quote=False) if spec.get("body") else None
    # Routed through the scope-checked HTTP engine (make_http_caller): every hop checked, recorded.
    return await http_caller(method=method, url=url, headers=headers, body=body)


def _build(store, intent_id, workdir, row: dict, http_caller) -> StructuredTool:
    key, kind = row["key"], row["kind"]
    spec = row.get("exec") or {}
    schema = row.get("input_schema") or {}
    docs = _arg_docs(schema)

    async def call(payload: str = "") -> object:
        params: dict = {}
        if payload:
            try:
                params = json.loads(payload)
            except (TypeError, json.JSONDecodeError) as error:
                return (f"Error: payload must be a JSON object of named arguments ({error}). "
                        f"Expected arguments:\n{docs or '(none)'}")
            if not isinstance(params, dict):
                return "Error: payload must be a JSON object of named arguments."
        if kind == "command":
            return await _run_command(store, intent_id, workdir, spec, params)
        if kind == "script":
            return await _run_script(store, intent_id, workdir, key, spec, params)
        if kind == "http":
            return await _run_http(http_caller, spec, params)
        return {"error": f"unknown custom tool kind: {kind}"}

    description = (row.get("description") or key).strip()
    if docs:
        description += ('\n\nCall with a single "payload" argument: a JSON string of this '
                        "tool's named arguments. Expected arguments:\n" + docs)
    return StructuredTool(name=key, description=description, args_schema=_PayloadInput, coroutine=call)


def make_custom_tools(store, intent_id: Optional[int], workdir: str, rows) -> list:
    # kind='shell' rows are non-callable CLI hints (surfaced in the Bash tool's description),
    # not tools — skip them here, mirroring Weaver's customTools().
    enabled = [r for r in (rows or []) if r.get("enabled", True) and r.get("kind") != "shell"]
    if not enabled:
        return []
    http_caller = None
    if any(r["kind"] == "http" for r in enabled):
        from .web import make_http_caller
        http_caller = make_http_caller(store, intent_id, workdir)
    return [_build(store, intent_id, workdir, row, http_caller) for row in enabled]
