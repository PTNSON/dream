"""Engine — the asyncio orchestrator (this is NOT a LangGraph graph).

  - one planner loop: wakes on an edge (graph change) OR a heartbeat, debounces a burst
    into one round, then runs the planner agent (a fresh session each time).
  - N worker loops: each atomically claims one open intent and runs the worker agent.
  - write-backs wake the planner again -> the event-driven exploration loop.
  - a deadline coordinator stops dispatch and drives settlement when the task runs out.
  - stop condition: planner proves the last goal, or the frontier empties with goals met.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from time import monotonic
from typing import Callable

from langchain_core.messages import HumanMessage
from langgraph.errors import GraphRecursionError

from .. import agents, prompts, proxy as proxymod, skillkit
from ..config import CONFIG
from ..execution import RunControl, execution_scope
from ..reporter import synthesize_finding_report
from ..storage import Store

log = logging.getLogger("dream.engine")


def _fmt_goal(body: str, goal: str) -> str:
    """Substitute {goal} in a (possibly user-edited) prompt body, robustly.

    Prefer str.format (the default template doubles literal JSON braces); fall back to a
    plain {goal} replace if a hand-edit left unescaped braces that would break format."""
    try:
        return body.format(goal=goal)
    except (KeyError, IndexError, ValueError):
        return body.replace("{goal}", goal)

# domain_tool_factory(store, intent_id) -> list[BaseTool]
DomainFactory = Callable[[Store, int], list]


class Engine:
    def __init__(self, store: Store, goal: str, domain_factory: DomainFactory,
                 workers: int | None = None):
        self.store = store
        self.goal = goal
        self._domain_factory = domain_factory
        self.n_workers = workers or CONFIG.workers
        self._notify = asyncio.Event()
        self._triggers: list[dict] = []     # what changed since the last planner round
        # per-work control: the running asyncio task + queued steering per intent id.
        self._work: dict[int, asyncio.Task] = {}
        self._reports: dict[int, asyncio.Task] = {}
        self._report_slots = asyncio.Semaphore(self.n_workers)
        self._steer: dict[int, list[str]] = {}
        self._taskdir = os.path.join(CONFIG.command_workdir, f"exp{store.exp_id}")
        self._planner = None                # built in run() once prompts/skills are known
        self._skills_worker: list[str] = []  # skills visible to workers (loaded in run())
        self._worker_body = prompts.WORKER_SYSTEM  # DB-editable body, loaded in run()
        self._constraints = ""              # operating-constraints block, loaded in run()
        self._round = 0
        self._settling = False              # deadline reached: stop claiming, wrap up
        self._progress = -1                 # last findings+facts count (stagnation guard)
        self._stagnant = 0                  # consecutive rounds with no new finding/fact
        self._stop = asyncio.Event()
        self._control = RunControl()
        self._settle_deadline: float | None = None
        self._planner_lock = asyncio.Lock()
        self._planner_task: asyncio.Task | None = None

    def _wrapup_budget(self) -> float:
        if self._settle_deadline is None:
            return CONFIG.settle_timeout_seconds
        return max(0.0, self._settle_deadline - monotonic())

    def _domain(self, intent_id: int) -> list:
        return self._domain_factory(self.store, intent_id)

    def _intent_dir(self, intent_id: int) -> str:
        return os.path.join(self._taskdir, f"i{intent_id}")

    # ---- per-work control (planner's kill_work / steer_work) -------------

    def kill_work(self, intent_id: int, reason: str = "") -> str:
        task = self._work.get(int(intent_id))
        if task is None:
            return f"intent {intent_id} has no running worker (finished or not yet claimed)"
        task.cancel()
        log.info("[planner] kill_work intent #%s (%s)", intent_id, reason or "no reason")
        return f"kill requested for intent {intent_id}"

    def steer_work(self, intent_id: int, message: str) -> str:
        iid = int(intent_id)
        if iid not in self._work:
            return f"intent {intent_id} has no running worker (finished or not yet claimed)"
        if not message.strip():
            return "steering message cannot be empty"
        self._steer.setdefault(iid, []).append(message)
        log.info("[planner] steer_work intent #%s queued", intent_id)
        return f"steering queued for intent {intent_id}"

    def _drain_steer(self, intent_id: int) -> str | None:
        q = self._steer.get(intent_id)
        return q.pop(0) if q else None

    def _on_finding(self, intent_id: int, title: str, finding_id: int | None = None) -> None:
        # worker reported a finding -> wake the planner NOW, don't wait for it to finish.
        self.notify({"kind": "finding", "intent_id": intent_id, "summary": title})
        if CONFIG.auto_report and finding_id is not None and finding_id not in self._reports:
            self._reports[finding_id] = asyncio.create_task(
                self._report_finding(finding_id), name=f"report-finding-{finding_id}")

    async def _report_finding(self, finding_id: int) -> None:
        try:
            async with self._report_slots:
                # Reporter only reads evidence/saves prose and owns a separate bounded
                # session. A completed testing run must not block its save tools.
                with execution_scope(None):
                    await synthesize_finding_report(self.store, finding_id)
            log.info("[reporter] saved report for finding #%d", finding_id)
        except Exception:  # reporter failures must not stop exploration or lose the finding
            log.exception("[reporter] failed for finding #%d; retry with --report-findings %d",
                          finding_id, self.store.exp_id)

    async def _finish_reports(self) -> None:
        tasks = list(self._reports.values())
        if not tasks:
            return
        if asyncio.current_task().cancelling():
            for task in tasks:
                task.cancel()
        else:
            budget = self._wrapup_budget() if self._settling else CONFIG.report_timeout_seconds
            _, pending = await asyncio.wait(tasks, timeout=max(0.0, budget))
            for task in pending:
                task.cancel()
            if pending:
                log.warning("[reporter] stopped %d unfinished report(s); retry with --report-findings %d",
                            len(pending), self.store.exp_id)
        # Finish before the caller exports the report or closes the Store pool.
        await asyncio.gather(*tasks, return_exceptions=True)
        self._reports.clear()

    # ---- public ----------------------------------------------------------

    def notify(self, trigger: dict | None = None) -> None:
        if trigger:
            self._triggers.append(trigger)
        self._notify.set()

    async def run(self) -> None:
        """Start the planner loop + worker pool and run until the task is terminal."""
        self._control.deadline = (monotonic() + CONFIG.deadline_seconds
                                  if CONFIG.deadline_seconds > 0 else None)
        with execution_scope(self._control):
            try:
                await self._run()
            finally:
                self._control.stopped = True

    async def _run(self) -> None:
        self._constraints = await self.store.constraint_block()
        # Visible skills per agent — a code constant (skillkit.DEFAULT_SKILL_VISIBILITY);
        # api-recon is bound to the worker.
        self._skills_worker = skillkit.visible_for("worker")
        skills_planner = skillkit.visible_for("planner")
        # Prompts come straight from the code constants (edit code -> applies next run).
        self._worker_body = prompts.WORKER_SYSTEM
        planner_body = prompts.PLANNER_SYSTEM
        self._planner = agents.build_planner_agent(
            self.store, _fmt_goal(planner_body, self.goal), self._taskdir,
            skill_names=skills_planner, kill_work=self.kill_work, steer_work=self.steer_work)
        # Recording MITM proxy: capture ALL tool traffic as evidence (best-effort).
        proxy_on = False
        if CONFIG.proxy_enabled:
            try:
                scope_policy = await self.store.scope_policy()
                await proxymod.start_proxy(self.store, CONFIG.proxy_port, CONFIG.proxy_confdir,
                                           scope_policy=scope_policy)
                proxy_on = True
                log.info("[proxy] recording on 127.0.0.1:%d (scope rules: %s)",
                         CONFIG.proxy_port, [r.value for r in scope_policy.rules])
            except Exception:  # noqa: BLE001 — fall back to tool-layer evidence
                log.exception("[proxy] failed to start; using tool-layer evidence instead")
        self.notify()  # kick the first planning round
        try:
            async with asyncio.TaskGroup() as tg:
                loops = [tg.create_task(self._planner_loop())]
                for i in range(self.n_workers):
                    loops.append(tg.create_task(self._worker_loop(f"work#{i + 1}")))
                loops.append(tg.create_task(self._watch_terminal()))
                loops.append(tg.create_task(self._deadline_coordinator()))
                try:
                    await self._stop.wait()
                finally:
                    # Close admission BEFORE cancelling children. This also lets loops
                    # exit when a completed wait races with cancellation on Python 3.11.
                    self._control.stopped = True
                    self._stop.set()
                    self._notify.set()
                    for task in loops:
                        task.cancel()  # Also release loops waiting on a DB query/backoff.
        finally:
            try:
                await self._finish_reports()
            finally:
                if proxy_on:
                    await proxymod.stop_proxy()

    async def retest(self, finding_id: int) -> list | None:
        """Run the retester agent once against one finding; return its retest history."""
        finding = await self.store.get_finding(finding_id)
        if finding is None:
            return None
        self._constraints = await self.store.constraint_block()
        retester_body = prompts.RETESTER_SYSTEM
        agent = agents.build_retester_agent(
            self.store, finding_id, self._domain(finding_id),
            os.path.join(self._taskdir, f"retest{finding_id}"), retester_body)
        payload = finding.get("payload") or {}
        prompt = self._constraints + (
            "[Finding to re-verify]:\n"
            f"{json.dumps(payload, ensure_ascii=False)}\n"
            f"Finding id: {finding_id}. Reproduce the original steps and conclude with conclude_retest."
        )
        config = {"recursion_limit": CONFIG.max_turns,
                  "configurable": {"thread_id": f"retest-{finding_id}"}}
        budget = (CONFIG.run_timeout_seconds if CONFIG.run_timeout_seconds > 0
                  else CONFIG.planner_timeout_seconds)
        control = RunControl(deadline=monotonic() + budget)
        try:
            with execution_scope(control):
                async with asyncio.timeout_at(control.deadline):
                    await agent.ainvoke({"messages": [HumanMessage(prompt)]}, config=config)
        except (GraphRecursionError, asyncio.TimeoutError):
            log.warning("[retester] finding #%d reached its time/step limit; no verdict is inferred", finding_id)
        finally:
            control.stopped = True
        return await self.store.list_retests(finding_id)

    # ---- loops -----------------------------------------------------------

    async def _watch_terminal(self) -> None:
        while not self._stop.is_set():
            if (await self.store.status()) != "open":
                self._stop.set()
                self._control.stopped = True
                if self._planner_task is not None:
                    self._planner_task.cancel()
                for task in list(self._work.values()):
                    task.cancel()
                self._notify.set()
                return
            await asyncio.sleep(1.0)

    async def _deadline_coordinator(self) -> None:
        if CONFIG.deadline_seconds <= 0:
            return
        try:
            remaining = (max(0.0, self._control.deadline - monotonic())
                         if self._control.deadline is not None else CONFIG.deadline_seconds)
            await asyncio.wait_for(self._stop.wait(), timeout=remaining)
            return  # task finished before the deadline
        except asyncio.TimeoutError:
            pass
        if self._stop.is_set():
            return
        self._settling = True
        self._control.wrapping_up = True
        self._settle_deadline = monotonic() + CONFIG.settle_timeout_seconds
        # Interrupt an ordinary planner round before the final assessment. Worker main
        # invocations are clamped to the task deadline and then enter save-only settlement.
        if self._planner_task is not None:
            self._planner_task.cancel()
        for iid in list(self._work.keys()):
            self._steer.setdefault(iid, []).append(prompts.SETTLE_WRAPUP)
        log.info("[deadline] reached -> settling (%d worker(s) asked to wrap up)",
                 len(self._work))
        self._notify.set()
        # Reserve a third of the common grace window for the final planner. The map
        # covers the whole worker lifetime, including a hung settlement invocation.
        workers = list(self._work.values())
        if workers:
            await asyncio.wait(workers, timeout=self._wrapup_budget() * 2 / 3)
        for task in workers:
            if not task.done():
                task.cancel()
        await asyncio.gather(*workers, return_exceptions=True)
        if not self._stop.is_set():
            await self._plan_once(final=True)
        # No worker can start between the settling flag and finalization.
        for task in list(self._work.values()):
            task.cancel()
        if (await self.store.status()) == "open":
            # Reaching the wall-clock deadline with goals unmet is a timeout, not a plain
            # failure — keep them distinct so a report does not read as a hard failure.
            final = "achieved" if not await self.store.has_open_goal() else "timeout"
            await self.store.set_status(final)
            log.info("[deadline] task %s finalized as %s", self.store.exp_id, final)
        self._stop.set()
        self._control.stopped = True
        self._notify.set()

    async def _plan_once(self, final: bool = False) -> None:
        async with self._planner_lock:
            if self._stop.is_set() or (self._settling and not final):
                return
            budget = CONFIG.planner_timeout_seconds
            if final:
                budget = min(budget, self._wrapup_budget())
            elif self._control.deadline is not None:
                budget = min(budget, max(0.0, self._control.deadline - monotonic()))
            if budget <= 0:
                return
            control = RunControl(deadline=monotonic() + budget, parent=self._control,
                                 wrapping_up=final)
            with execution_scope(control):
                task = asyncio.create_task(self._run_round())
            self._planner_task = task
            try:
                await asyncio.wait_for(task, budget)
            except asyncio.TimeoutError:
                log.warning("[planner] round stopped at its time limit (final=%s)", final)
            except asyncio.CancelledError:
                if asyncio.current_task().cancelling():
                    raise
                # The deadline/terminal coordinator cancelled this round, not its loop.
            except Exception:
                log.exception("planner round failed")
            finally:
                control.stopped = True
                self._planner_task = None

    async def _planner_loop(self) -> None:
        while not self._stop.is_set():
            if self._settling:
                await self._stop.wait()
                return
            try:
                await asyncio.wait_for(self._notify.wait(), timeout=CONFIG.heartbeat_seconds)
            except asyncio.TimeoutError:
                pass
            if self._stop.is_set():
                return
            self._notify.clear()
            await asyncio.sleep(CONFIG.debounce_seconds)  # debounce the burst
            self._notify.clear()
            await self._plan_once()

    async def _run_round(self) -> None:
        if (await self.store.status()) != "open":
            return
        if not await self.store.has_open_goal():  # goalless: finish by frontier exhaustion
            self._triggers.clear()
            if not await self.store.has_active_intent():
                await self.store.set_status("achieved")
                log.info("task %s complete (goalless: frontier empty)", self.store.exp_id)
            return

        self._round = await self.store.bump_round()
        # cold-graph digest: stamp newly-cold nodes and fold long-cold ones before we read
        # the overview, so the planner's context stays small as the graph grows.
        try:
            stats = await self.store.cold_maintain(
                self._round, CONFIG.cold_fold_rounds, CONFIG.cold_fold_min, CONFIG.cold_fold_max)
            if stats.get("folded"):
                log.info("[coldgraph] folded %d cold nodes into digest #%s",
                         stats["folded"], stats.get("digest_id"))
        except Exception:  # noqa: BLE001 — compaction is best-effort, never block a round
            log.exception("cold-graph maintenance failed")
        triggers = self._triggers
        self._triggers = []
        overview = await self.store.graph_overview()

        # Stagnation guard: if the run has produced results and then goes N rounds with no
        # new finding/fact AND no worker still in-flight, it is churning (re-dispatching
        # exhausted directions) — stop before burning the whole deadline. Only counts once
        # progress>0 (so a slow/early task is not killed before it produces anything) and
        # only when running_intents is empty (so in-flight work is never cut mid-run).
        if CONFIG.stagnation_rounds > 0 and not self._settling:
            facts_n = sum((overview["counts"].get("fact") or {}).values())
            progress = overview["findings_total"] + facts_n
            running = len(overview.get("running_intents") or [])
            if progress > self._progress:
                self._stagnant = 0                       # made progress -> reset
            elif progress > 0 and running == 0:
                self._stagnant += 1                      # produced before, now idle + flat
            # else: nothing yet (progress==0) or work still running -> do not count
            self._progress = progress
            if self._stagnant >= CONFIG.stagnation_rounds:
                # goals are still open here (checked above), so this is 'stalled', not success
                await self.store.set_status("stalled")
                log.info("task %s stopped: no new findings/facts for %d idle rounds (stalled)",
                         self.store.exp_id, self._stagnant)
                return

        todos = await self.store.read_todos()
        await self.store.append_activity("planner", "round", f"Planning round {self._round}")
        log.info("[planner] round %d (triggers=%d, settling=%s)", self._round, len(triggers),
                 self._settling)

        prompt = self._render_round(overview, triggers, todos)
        try:
            await self._planner.ainvoke({"messages": [HumanMessage(prompt)]},
                                        config={"recursion_limit": CONFIG.max_turns})
        except GraphRecursionError:
            log.warning("[planner] round %d hit step budget", self._round)

        if not await self.store.has_open_goal() and not await self.store.has_active_intent():
            await self.store.set_status("achieved")
            log.info("task %s complete (all goals met)", self.store.exp_id)

    async def _worker_loop(self, name: str) -> None:
        while not self._stop.is_set():
            if self._settling:  # deadline reached: active workers wrap up, no new claims
                await asyncio.sleep(1.0)
                continue
            intent = await self.store.claim_next(name)
            if intent is None:
                if self._stop.is_set():
                    return
                await asyncio.sleep(0.8)  # nothing claimable: back off briefly
                continue
            await self._run_intent(name, intent)

    async def _run_intent(self, name: str, intent: dict) -> None:
        iid = intent["id"]
        entered = False

        async def execute():
            nonlocal entered
            entered = True
            await self._execute_intent(name, intent)

        task = asyncio.create_task(execute())
        self._work[iid] = task
        try:
            await task
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():
                raise  # TaskGroup / caller shutdown must stop the worker loop too.
            # kill_work / deadline cancelled this one intent: the pool remains usable.
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            if not entered:
                state, reason = self._interrupted_state()
                await self._save_intent_state(name, intent, state, reason)
            self._work.pop(iid, None)
            self._steer.pop(iid, None)

    async def _execute_intent(self, name: str, intent: dict) -> None:
        iid = intent["id"]
        summary = (intent.get("payload") or {}).get("summary", "")
        log.info("[%s] claimed intent #%d: %s", name, iid, summary)
        state, reason = "done", ""
        try:
            if not self._control.active():
                state, reason = "exhausted", "task budget ended before this intent started"
                return
            overview = await self.store.graph_overview()
            system_prompt = self._worker_system(intent)
            worker = agents.build_worker_agent(
                self.store, iid, name, self._domain(iid), self._intent_dir(iid), system_prompt,
                skill_names=self._skills_worker,
                on_finding_recorded=lambda fid, title: self._on_finding(iid, title, fid),
                drain_steer=lambda: self._drain_steer(iid))
            config = {"recursion_limit": CONFIG.max_turns,
                      "configurable": {"thread_id": f"intent-{iid}"}}
            deadline = self._control.deadline
            if CONFIG.run_timeout_seconds > 0:
                own_deadline = monotonic() + CONFIG.run_timeout_seconds
                deadline = min(deadline, own_deadline) if deadline is not None else own_deadline
            control = RunControl(deadline=deadline, parent=self._control)
            try:
                with execution_scope(control):
                    async with asyncio.timeout_at(deadline):
                        await worker.ainvoke({"messages": [HumanMessage(self._worker_input(overview))]},
                                             config=config)
                # A run finishing after the cutoff is not a normally completed intent.
                if not control.active():
                    state, reason = "exhausted", "run budget ended"
            except (asyncio.TimeoutError, GraphRecursionError):
                # Cancellation has unwound tools before the same checkpoint is resumed.
                state, reason = "exhausted", "run time/step budget ended"
                await self._settle(iid, name, config, system_prompt)
            finally:
                control.stopped = True
        except asyncio.CancelledError:
            state, reason = self._interrupted_state()
            raise
        except Exception as e:  # noqa: BLE001
            state, reason = "blocked", str(e)[:200]
            log.exception("[%s] intent #%d errored", name, iid)
        finally:
            await self._save_intent_state(name, intent, state, reason)

    def _interrupted_state(self) -> tuple[str, str]:
        expired = self._settling or (self._control.deadline is not None
                                     and monotonic() >= self._control.deadline)
        return ("exhausted", "task budget ended") if expired else ("stopped", "worker cancelled")

    async def _save_intent_state(self, name: str, intent: dict, state: str, reason: str) -> None:
        iid = intent["id"]
        try:
            async with asyncio.timeout(5):
                ok = await self.store.cas_intent_state(iid, "running", state, blocked_reason=reason)
                facts = await self.store.facts_yielded(iid)
                log.info("[%s] intent #%d -> %s (facts=%s, cas=%s)", name, iid, state, facts, ok)
                self.notify({"kind": "done", "intent_id": iid,
                             "summary": (intent.get("payload") or {}).get("summary", ""),
                             "state": state, "facts": facts})
        except Exception:
            log.exception("[%s] could not save final intent state #%d", name, iid)

    async def _settle(self, intent_id: int, name: str, config: dict, system_prompt: str) -> None:
        """Resume the intent's conversation for a short wrap-up turn to save facts."""
        budget = self._wrapup_budget()
        if budget <= 0 or self._control.is_stopped():
            return
        try:
            worker = agents.build_worker_agent(
                self.store, intent_id, name, self._domain(intent_id),
                self._intent_dir(intent_id), system_prompt, skill_names=self._skills_worker,
                on_finding_recorded=lambda fid, title: self._on_finding(intent_id, title, fid))
            cfg = {"recursion_limit": CONFIG.settle_turns,
                   "configurable": config["configurable"]}
            control = RunControl(parent=self._control, wrapping_up=True)
            with execution_scope(control):
                async with asyncio.timeout(budget):
                    await worker.ainvoke({"messages": [HumanMessage(prompts.SETTLE_WRAPUP)]}, config=cfg)
        except (asyncio.TimeoutError, GraphRecursionError):
            log.warning("[%s] settlement reached its time/step limit for intent #%d", name, intent_id)
        except Exception:  # noqa: BLE001 — settlement is best-effort
            log.exception("[%s] settlement failed for intent #%d", name, intent_id)

    # ---- prompt rendering ------------------------------------------------

    def _render_round(self, overview: dict, triggers: list[dict], todos: list[dict]) -> str:
        parts = []
        if self._settling:
            parts.append("[FINAL WRAP-UP round: the task deadline was reached. Do NOT dispatch new "
                         "intents. Assess the goals one last time from the situation below and, if a "
                         "fact/finding proves a goal, call prove_goal.]")
        if triggers:
            parts.append("[Actual changes that triggered this round — read these first]:")
            for t in triggers:
                if t.get("kind") == "done":
                    parts.append(f"- worker finished intent #{t['intent_id']} ({t.get('summary','')}) "
                                 f"-> {t.get('state')}; new fact ids: {t.get('facts')}")
                elif t.get("kind") == "finding":
                    parts.append(f"- intent #{t['intent_id']} reported a finding: {t.get('summary','')}")
        else:
            parts.append("[Heartbeat wake: no specific change signal; review running work "
                         "and whether new directions are needed.]")
        if todos:
            parts.append("\n[Your planning todolist, retained from the previous wake]:")
            mark = {"pending": "[ ]", "in_progress": "[>]", "completed": "[x]"}
            for it in todos:
                parts.append(f"  {mark.get(it['status'],'[ ]')} {it['content']}")
        parts.append("\n[Current situation: prefetched graph_overview]:")
        parts.append(json.dumps(overview, ensure_ascii=False, default=str))
        if self._settling:
            parts.append("\nAssess only the existing evidence. Leave unproved goals unmet. "
                         "Do not create intents, send requests or run commands; finish this final assessment.")
        else:
            parts.append("\nAssess goals from the situation above. If goals remain unmet and "
                         "frontier_open=0 with no running intents, you MUST produce at least one "
                         "advancing intent; otherwise zero is fine. Do not duplicate existing intents.")
        return self._constraints + "\n".join(parts)

    def _worker_system(self, intent: dict) -> str:
        """Role + operating constraints + PINNED intent mandate — rebuilt each run, never
        compacted (the mandate is pinned in the system prompt for exactly this reason)."""
        payload = intent.get("payload") or {}
        mandate = (
            "\n\n[Your assigned intent — the ONLY task for this run; execute it, record facts, "
            "then stop]:\n"
            f"{json.dumps(payload, ensure_ascii=False)}\n"
            f"Your intent id is {intent['id']} (already bound to record_fact / report_finding).\n"
            "Pass only the relevant asset_ids from this intent or insert_asset to those tools; "
            "omitting asset_ids creates no asset anchors.\n"
            "Execute THIS intent only. Produce facts/assets/findings, then stop."
        )
        constraints = ("\n\n" + self._constraints.strip()) if self._constraints else ""
        return self._worker_body + constraints + mandate

    def _worker_input(self, overview: dict) -> str:
        """Degradable global overview only — safe to compact away in long runs."""
        ov = dict(overview)
        ov.pop("counts", None)      # worker gets awareness-only context,
        ov.pop("coverage", None)    # not the planner's breadth/coverage signals
        return ("[Global situation — read-only awareness so you avoid duplicating others' work]:\n"
                + json.dumps(ov, ensure_ascii=False, default=str))
