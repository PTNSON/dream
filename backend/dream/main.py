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
import os
import re
import sys

from langchain_core.messages import HumanMessage

from . import agents, prompts, report
from .config import CONFIG
from .budgets import recursion_limit
from .agent_logging import configure_trace, format_event, invoke_agent
from .engine import Engine
from .guard import get_guard
from .reporter import synthesize_finding_report
from .storage import Store, create_pool
from .scope import ScopeRule
from .recovery import TaskOwner, TaskBusy, RecoveryRequired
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
_HOSTPORT_RE = re.compile(r"(?<![\w./])(\[[a-fA-F0-9:]+\]|[a-zA-Z0-9](?:[a-zA-Z0-9.-]*[a-zA-Z0-9])?):(\d{1,5})\b")


def _derive_scope_targets(text: str) -> list[tuple[str, str]]:
    """Best-effort scope from the objective text: (kind, value) for each host explicitly
    named as a URL, else as a host:port token. Never guesses unmentioned domains — used ONLY
    as a fallback when the goals agent registered no scope at all."""
    out: list[tuple[str, str]] = []
    for url in _URL_RE.findall(text):
        try:
            rule = ScopeRule.parse("url", url.rstrip(".,;!)\"'`"))
            out.append((rule.kind, rule.value))
        except ValueError:
            pass
    if not out:  # Only bare host:port tokens when no valid explicit URL was found.
        for host, port in _HOSTPORT_RE.findall(text):
            try:
                rule = ScopeRule.parse("host_port", f"{host}:{port}")
                out.append((rule.kind, rule.value))
            except ValueError:
                pass
    return list(dict.fromkeys(out))


async def _decompose(store: Store, goal: str, desc: str) -> None:
    agent = agents.build_goals_agent(store, prompts.GOALS_SYSTEM)
    user = f"Task objective:\n{goal}"
    if desc.strip():
        user += ("\n\nTask description (background that may include target scope or engagement "
                 f"instructions; do not invent unmentioned details):\n{desc}")
    try:
        async with asyncio.timeout(CONFIG.planner_timeout_seconds or None):
            await invoke_agent(agent, {"messages": [HumanMessage(user)]}, store=store, role="goals",
                               config={"recursion_limit": recursion_limit(CONFIG.max_turns)})
    except asyncio.TimeoutError:
        logging.getLogger("dream").warning("goal decomposition timed out; keeping saved goals/scope or using fallback")
    except Exception:  # noqa: BLE001
        logging.getLogger("dream").exception("goal decomposition failed")
    log = logging.getLogger("dream")
    if not await store.has_open_goal():  # fallback so goal nodes always exist
        await store.add_goal(goal)
    # Keep explicit URL origins/ports if scope extraction failed. No scope now blocks HTTP.
    if not await store.scope_hosts():
        targets = _derive_scope_targets(f"{goal}\n{desc}")
        for kind, value in targets:
            await store.add_task_scope(
                kind, value, reason="auto-derived from objective (goals agent set no scope)")
        if targets:
            log.warning("no scope from goals agent; auto-derived scope from objective: %s",
                        [v for _, v in targets])
        else:
            log.warning("no scope registered and none derivable from objective; HTTP requests are blocked")


MANUAL_SCAN_REUSE_HOURS = 24  # a campaign starts from a manual Attack Surface scan this recent


async def _prescan(store: Store) -> None:
    """Map the campaign target's web surface before the planner starts. Never blocks the run:
    run_prescan records failures on the snapshot instead of raising."""
    log = logging.getLogger("dream")
    target = await store.campaign_target()
    if target is None:
        log.warning("no ASM target linked to this campaign; skipping the surface pre-scan")
        return
    seeded = await store.seed_from_manual_scan(target["id"], MANUAL_SCAN_REUSE_HOURS)
    if seeded is not None:
        log.info("asm pre-scan of %s: reused manual snapshot #%s (profile %s, %s exposures)",
                 target["base_url"], seeded["snapshot_id"], seeded["profile"], seeded["exposures"])
        return
    from .asm.prescan import run_prescan
    summary = await run_prescan(store, target["id"], target["base_url"], target["profile"],
                                workdir=os.path.join(CONFIG.command_workdir, f"exp{store.exp_id}"))
    log.info("asm pre-scan of %s: %s", target["base_url"], summary)


async def _summary(store: Store) -> str:
    ov = await store.graph_overview()
    lines = [
        f"status      : {await store.status()}",
        f"intents     : {ov['counts'].get('intent', {})}",
        f"facts       : {sum((ov['counts'].get('fact') or {}).values())}",
        f"findings    : {ov['findings_total']}",
        f"exposures   : {ov['attack_surface']['total']} on the attack surface",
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
    ap.add_argument('--source-task', type=int, action='append', default=[], help='direct read-only source task ID (repeatable, at most 8)')
    ap.add_argument("--task", type=int, help="attach to an existing exploration id (for --retest)")
    ap.add_argument("--retest", type=int, metavar="FINDING_ID",
                    help="re-verify one finding instead of running a new task")
    ap.add_argument("--report", type=int, metavar="EXP_ID",
                    help="export a report for an existing exploration id, then exit")
    ap.add_argument("--report-findings", type=int, metavar="EXP_ID",
                    help="synthesize and save Markdown reports for all confirmed findings in a task")
    ap.add_argument("--trace", action="store_true", help="echo live agent model/tool history to stderr")
    ap.add_argument('--resume', type=int, metavar='EXP_ID', help='continue an interrupted durable task')
    ap.add_argument("--logs", type=int, metavar="EXP_ID", help="read saved operator agent history, then exit")
    ap.add_argument("--intent", type=int, help="filter --logs to one intent in this task")
    ap.add_argument('--session', type=int, help='filter --logs to one agent session (JSONL only)')
    ap.add_argument("--after-event", type=int, default=0, help="--logs cursor, exclusive event ID")
    ap.add_argument("--limit", type=int, default=100, help="--logs page size; JSONL DB batch size, not total records (1..100)")
    ap.add_argument("--format", choices=["md", "json", "jsonl"], default="md", help="report/log format; jsonl exports full --logs snapshot")
    ap.add_argument("--out", help="write the report to this file instead of stdout")
    args = ap.parse_args()
    if args.source_task and not args.goal:
        ap.error('--source-task is only valid when creating a task with --goal')
    if args.resume is not None and (args.goal or args.desc or args.task is not None or args.retest is not None
                                    or args.report is not None or args.report_findings is not None or args.logs is not None):
        ap.error('use --resume separately from other task/report modes')
    if args.logs is not None and (args.goal or args.retest is not None or args.report is not None
                                  or args.report_findings is not None or args.task is not None):
        ap.error("use --logs separately from execution/report modes")
    if args.logs is None and (args.intent is not None or args.session is not None or args.after_event != 0 or args.limit != 100):
        ap.error("--intent, --session, --after-event and --limit require --logs")
    if args.format == 'jsonl' and args.logs is None:
        ap.error('--format jsonl requires --logs')
    if args.session is not None and args.format != 'jsonl':
        ap.error('--session requires --format jsonl')
    if not 0 <= args.after_event <= 9223372036854775807 or not 1 <= args.limit <= 100:
        ap.error("--after-event must be a nonnegative bigint and --limit must be 1..100")
    for value in (args.logs, args.intent, args.session, args.resume):
        if value is not None and not 0 < value <= 9223372036854775807:
            ap.error("--logs, --intent, --session and --resume IDs must be positive bigints")
    if args.report_findings is not None and (args.report is not None or args.retest is not None or args.goal):
        ap.error("use --report-findings separately from --goal, --retest, or --report")

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    log = logging.getLogger("dream")
    configure_trace(args.trace or CONFIG.trace_agents)

    pool = await create_pool(CONFIG.pg_dsn)
    try:
        if args.logs is not None:
            store = Store(pool, args.logs)
            if await store.status() is None:
                ap.error(f"task #{args.logs} not found")
            if args.format == 'jsonl':
                from .transcript import transcript_lines, write_transcript
                filters = dict(intent_id=args.intent, session_id=args.session,
                               after_id=args.after_event, batch_size=args.limit)
                try:
                    if args.out:
                        await write_transcript(pool, args.logs, args.out, **filters)
                        log.info('JSONL history written to %s', args.out)
                    else:
                        async for line in transcript_lines(pool, args.logs, **filters):
                            sys.stdout.write(line)
                except (ValueError, OSError) as error:
                    ap.error(str(error))
                return
            try:
                page = await store.read_agent_events(intent_id=args.intent, after_id=args.after_event, limit=args.limit)
            except ValueError as error:
                ap.error(str(error))
            if args.format == "json":
                import json
                text = json.dumps(page, ensure_ascii=False, default=str, indent=2)
            else:
                lines = [format_event({**event, "task_id": store.exp_id}) for event in page["events"]]
                lines.append(f"has_more={page['has_more']} next_after_id={page['next_after_id']}")
                if page["session_summaries_truncated"]:
                    lines.append("Only the latest 100 session summaries are included; event pagination remains complete.")
                if not page["events"]:
                    lines.insert(0, "No saved agent events on this page. Historical runs are not backfilled.")
                for session in page["sessions"]:
                    if session["state"] == "running" or not session["log_complete"]:
                        lines.append(f"session #{session['id']}: {session['state']}, log_complete={session['log_complete']} "
                                     "(running is not proof that a worker is still alive)")
                text = "\n".join(lines)
            if args.out:
                with open(args.out, "w", encoding="utf-8") as fh:
                    fh.write(text)
            else:
                print(text)
            return

        if args.report_findings is not None:
            store = Store(pool, args.report_findings)
            if await store.status() is None:
                ap.error(f"task #{args.report_findings} not found")
            finding_ids = await store.confirmed_finding_ids()
            failed = []
            async with TaskOwner(store, auxiliary=True):
                for fid in finding_ids:
                    try:
                        await synthesize_finding_report(store, fid)
                        log.info("saved report for finding #%d", fid)
                    except Exception:  # finish other findings; make partial failures visible
                        failed.append(fid)
                        log.exception("report synthesis failed for finding #%d", fid)
            print(f"Saved reports: {len(finding_ids) - len(failed)}/{len(finding_ids)} "
                  f"confirmed findings in task #{store.exp_id}")
            if failed:
                print(f"Failed finding IDs: {', '.join(map(str, failed))}", file=sys.stderr)
                raise SystemExit(1)
            return

        if args.report is not None:
            store = Store(pool, args.report)
            if await store.status() is None:
                ap.error(f"task #{args.report} not found")
            data = await store.report_data()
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
            if args.resume is None:
                ap.error("--goal is required (or use --resume / --retest with --task)")

        if args.resume is None:
            store = await Store.create_task(pool, args.goal, args.desc, source_task_ids=args.source_task)
            goal = args.goal
            log.info("created task exploration #%d", store.exp_id)
        else:
            store = Store(pool, args.resume)
            async with pool.acquire() as con:
                goal = await con.fetchval('SELECT goal FROM explorations WHERE id=$1', args.resume)
            if goal is None:
                ap.error('task not found')
        from .task_manager import direct_admission
        if args.resume is not None:
            from .task_manager import TaskQueue
            await TaskQueue(pool)._normalize_initialization(store.exp_id)
        async with direct_admission(pool,store.exp_id,args.workers,resume=args.resume is not None) as token:
            await execute_task(store, goal, args.desc, workers=args.workers, resume=args.resume is not None,admission_token=token)
    except (TaskBusy, RecoveryRequired) as error:
        ap.error(str(error))
    finally:
        await pool.close()

async def execute_task(store, goal, description='', *, workers=None, resume=False, admission_token=None):
    """One task run shared by direct CLI and the managed subprocess entry point."""
    async with TaskOwner(store, initialize=not resume, resume=resume, admission_token=admission_token) as owner:
        if not resume:
            try:
                await _decompose(store, goal, description)
                await _prescan(store)
                await owner.mark_ready()
            except asyncio.CancelledError:
                async with store.pool.acquire() as con:
                    action=await con.fetchval('SELECT control_action FROM task_executions WHERE exploration_id=$1',store.exp_id)
                if action=='pause':
                    await finish_interrupted_initialization(store,goal,description)
                    await owner.mark_ready()
                raise
            logging.getLogger('dream').info('goals decomposed; constraints=%d', len(await store.list_constraints()))
        engine = Engine(store, goal, default_domain_tools, workers=workers if workers is not None else CONFIG.workers)
        await engine.run()
        await _finish_task(store)


async def finish_interrupted_initialization(store,goal,description):
    """Preserve saved decomposition and ensure the original objective survives Pause.

    No LLM/tool replay: remaining decomposition can be handled by Planner. Used
    only for new versioned initialization interrupted by an explicit Pause.
    """
    async with store.pool.acquire() as con:
        present=await con.fetchval("SELECT EXISTS(SELECT 1 FROM exploration_nodes WHERE exploration_id=$1 AND kind='goal' AND payload->>'text'=$2)",store.exp_id,goal)
    if not present:await store.add_goal(goal)
    if not await store.scope_hosts():
        for kind,value in _derive_scope_targets(goal+'\n'+(description or '')):
            await store.add_task_scope(kind,value,reason='scope fallback after paused initialization')


async def _finish_task(store):
    print("\n==================== RUN SUMMARY ====================")
    print(await _summary(store))

    import os
    out_dir = os.environ.get("DREAM_OUT_DIR", ".")
    os.makedirs(out_dir, exist_ok=True)
    report_path = os.path.join(out_dir, f"report-{store.exp_id}.md")
    with open(report_path, "w", encoding="utf-8") as fh:
        fh.write(report.render(await store.report_data(), "md"))
    print(f"\nFull report written to {report_path} "
          f"(or: python -m dream.main --report {store.exp_id} --format json)")


def main() -> None:
    asyncio.run(amain())


if __name__ == "__main__":
    main()
