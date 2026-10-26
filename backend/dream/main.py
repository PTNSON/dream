"""CLI entry point.

    python -m dream.main --goal "..." [--desc "..."] [--workers 3]
    python -m dream.main --retest <finding_id>      # re-verify one finding

Flow:
  1. create a task (exploration row + begin node)
  2. run the goals agent ONCE to extract constraints/scope and decompose objectives
     (rule-based fallback if the LLM produces nothing, so goal nodes always exist)
  3. run the engine (planner loop + worker pool + deadline/settlement) until terminal
  4. print the facts/findings the run wrote back
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import re
import sys
from urllib.parse import urlparse

from langchain_core.messages import HumanMessage

from . import agents, prompts, report
from .config import CONFIG
from .engine import Engine
from .guard import get_guard
from .storage import Store, create_pool
from .tools import default_domain_tools


def _install_command_approver() -> None:
    """Wire a console approver for the command tool when running in approve mode."""
    if not (CONFIG.command_enabled and CONFIG.command_mode == "approve"):
        return

    async def approve(command: str) -> bool:
        loop = asyncio.get_running_loop()
        prompt = f"\n[APPROVAL] a worker wants to run:\n  {command}\nAllow? [y/N] "
        sys.stdout.write(prompt)
        sys.stdout.flush()
        ans = await loop.run_in_executor(None, sys.stdin.readline)
        return ans.strip().lower() in ("y", "yes")

    get_guard().set_approver(approve)
    logging.getLogger("dream").warning(
        "command tool ENABLED (mode=approve): each shell command needs your console OK")


_URL_RE = re.compile(r"https?://[^\s/$.?#][^\s]*", re.IGNORECASE)
_HOSTPORT_RE = re.compile(r"\b([a-zA-Z0-9](?:[a-zA-Z0-9.-]*[a-zA-Z0-9])?):\d{1,5}\b")
_IP_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")


def _derive_scope_targets(text: str) -> list[tuple[str, str]]:
    """Best-effort scope from the objective text: (kind, value) for each host explicitly
    named as a URL, else as a host:port token. Never guesses unmentioned domains — used ONLY
    as a fallback when the goals agent registered no scope at all."""
    hosts: list[str] = []
    for url in _URL_RE.findall(text):
        h = (urlparse(url).hostname or "").strip().lower()
        if h:
            hosts.append(h)
    if not hosts:  # only trust bare host:port tokens when no explicit URL was found
        hosts = [h.strip().lower() for h in _HOSTPORT_RE.findall(text)]
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for h in hosts:
        if h and h not in seen:
            seen.add(h)
            out.append(("ip" if _IP_RE.match(h) else "subdomain", h))
    return out


async def _decompose(store: Store, goal: str, desc: str) -> None:
    agent = agents.build_goals_agent(store, prompts.GOALS_SYSTEM)
    user = f"Task objective:\n{goal}"
    if desc.strip():
        user += ("\n\nTask description (background that may include target scope or engagement "
                 f"instructions; do not invent unmentioned details):\n{desc}")
    try:
        await agent.ainvoke({"messages": [HumanMessage(user)]}, config={"recursion_limit": 8})
    except Exception:  # noqa: BLE001
        logging.getLogger("dream").exception("goal decomposition failed")
    log = logging.getLogger("dream")
    if not await store.has_open_goal():  # fallback so goal nodes always exist
        await store.add_goal(goal)
    # Scope fallback: if the goals agent registered no authorized scope, the tool-layer scope
    # guard would be silently OPEN (any host allowed — see tools/web.py _in_scope). Derive
    # scope from hosts named in the objective so a scope-extraction failure does not drop the
    # leash entirely. Conservative auto-scope beats no scope at all.
    if not await store.scope_hosts():
        targets = _derive_scope_targets(f"{goal}\n{desc}")
        for kind, value in targets:
            await store.add_task_scope(
                kind, value, reason="auto-derived from objective (goals agent set no scope)")
        if targets:
            log.warning("no scope from goals agent; auto-derived scope from objective: %s",
                        [v for _, v in targets])
        else:
            log.warning("no scope registered and none derivable from objective; the tool-layer "
                        "scope guard is OPEN for this task")


async def _summary(store: Store) -> str:
    ov = await store.graph_overview()
    lines = [
        f"status      : {await store.status()}",
        f"intents     : {ov['counts'].get('intent', {})}",
        f"facts       : {sum((ov['counts'].get('fact') or {}).values())}",
        f"findings    : {ov['findings_total']}",
        f"assets      : {ov['assets_total']}",
        f"coverage    : {ov['coverage']['tested']}/{ov['coverage']['in_scope']} "
        f"in-scope ({ov['coverage']['pct']}%)",
    ]
    facts = await store.list_facts(50)
    if facts:
        lines.append("\nFacts:")
        for f in facts:
            lines.append(f"  #{f['id']}: {f['payload'].get('summary','')}")
    findings = await store.list_findings(50)
    if findings:
        lines.append("\nFindings:")
        for f in findings:
            lines.append(f"  #{f['id']} [{f['state']}]: {f['payload'].get('title','')}")
    return "\n".join(lines)


async def amain() -> None:
    ap = argparse.ArgumentParser(prog="dream")
    ap.add_argument("--goal", help="the task objective")
    ap.add_argument("--desc", default="", help="free-text background / scope / engagement notes")
    ap.add_argument("--workers", type=int, default=CONFIG.workers)
    ap.add_argument("--task", type=int, help="attach to an existing exploration id (for --retest)")
    ap.add_argument("--retest", type=int, metavar="FINDING_ID",
                    help="re-verify one finding instead of running a new task")
    ap.add_argument("--report", type=int, metavar="EXP_ID",
                    help="export a report for an existing exploration id, then exit")
    ap.add_argument("--format", choices=["md", "json"], default="md", help="report format")
    ap.add_argument("--out", help="write the report to this file instead of stdout")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    log = logging.getLogger("dream")

    pool = await create_pool(CONFIG.pg_dsn)
    try:
        if args.report is not None:
            data = await Store(pool, args.report).report_data()
            text = report.render(data, args.format)
            if args.out:
                with open(args.out, "w", encoding="utf-8") as fh:
                    fh.write(text)
                log.info("report written to %s", args.out)
            else:
                print(text)
            return

        _install_command_approver()

        if args.retest is not None:
            if args.task is None:
                ap.error("--retest requires --task <exploration_id>")
            store = Store(pool, args.task)
            engine = Engine(store, "", default_domain_tools, workers=args.workers)
            result = await engine.retest(args.retest)
            print("\n==================== RETEST ====================")
            print(result if result is not None else "finding not found")
            return

        if not args.goal:
            ap.error("--goal is required (or use --retest with --task)")

        store = await Store.create_task(pool, args.goal, args.desc)
        log.info("created task exploration #%d", store.exp_id)

        await _decompose(store, args.goal, args.desc)
        log.info("goals decomposed; constraints=%d", len(await store.list_constraints()))

        engine = Engine(store, args.goal, default_domain_tools, workers=args.workers)
        await engine.run()

        print("\n==================== RUN SUMMARY ====================")
        print(await _summary(store))

        # Auto-export a Markdown report (into DREAM_OUT_DIR when set, e.g. a mounted volume).
        import os
        out_dir = os.environ.get("DREAM_OUT_DIR", ".")
        os.makedirs(out_dir, exist_ok=True)
        report_path = os.path.join(out_dir, f"report-{store.exp_id}.md")
        with open(report_path, "w", encoding="utf-8") as fh:
            fh.write(report.render(await store.report_data(), "md"))
        print(f"\nFull report written to {report_path} "
              f"(or: python -m dream.main --report {store.exp_id} --format json)")
    finally:
        await pool.close()


def main() -> None:
    asyncio.run(amain())


if __name__ == "__main__":
    main()
