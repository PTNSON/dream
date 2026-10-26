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
from typing import Callable

from langchain_core.messages import HumanMessage
from langgraph.errors import GraphRecursionError

from .. import agents, prompts, proxy as proxymod, skillkit
from ..config import CONFIG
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

    def _on_finding(self, intent_id: int, title: str) -> None:
        # worker reported a finding -> wake the planner NOW, don't wait for it to finish.
        self.notify({"kind": "finding", "intent_id": intent_id, "summary": title})

    # ---- public ----------------------------------------------------------

    def notify(self, trigger: dict | None = None) -> None:
        if trigger:
            self._triggers.append(trigger)
        self._notify.set()

    async def run(self) -> None:
        """Start the planner loop + worker pool and run until the task is terminal."""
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
                scope_hosts = await self.store.scope_hosts()
                await proxymod.start_proxy(self.store, CONFIG.proxy_port, CONFIG.proxy_confdir,
                                           scope_hosts=scope_hosts)
                proxy_on = True
                log.info("[proxy] recording on 127.0.0.1:%d (in-scope hosts: %s)",
                         CONFIG.proxy_port, scope_hosts or "all")
            except Exception:  # noqa: BLE001 — fall back to tool-layer evidence
                log.exception("[proxy] failed to start; using tool-layer evidence instead")
        self.notify()  # kick the first planning round
        try:
            async with asyncio.TaskGroup() as tg:
                tg.create_task(self._planner_loop())
                for i in range(self.n_workers):
                    tg.create_task(self._worker_loop(f"work#{i + 1}"))
                tg.create_task(self._watch_terminal())
                tg.create_task(self._deadline_coordinator())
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
        try:
            await agent.ainvoke({"messages": [HumanMessage(prompt)]}, config=config)
        except GraphRecursionError:
            log.warning("[retester] finding #%d hit step budget", finding_id)
        return await self.store.list_retests(finding_id)

    # ---- loops -----------------------------------------------------------

    async def _watch_terminal(self) -> None:
        while not self._stop.is_set():
            if (await self.store.status()) != "open":
                self._stop.set()
                self._notify.set()
                return
            await asyncio.sleep(1.0)

    async def _deadline_coordinator(self) -> None:
        if CONFIG.deadline_seconds <= 0:
            return
        try:
            await asyncio.wait_for(self._stop.wait(), timeout=CONFIG.deadline_seconds)
            return  # task finished before the deadline
        except asyncio.TimeoutError:
            pass
        if self._stop.is_set():
            return
        self._settling = True
        # Ask every running worker to wrap up: on its next model step the pre-model hook
        # delivers this steer, so the worker saves unsaved results and stops on its own,
        # instead of being hard-cancelled with results still in flight (ScopeWeaver does the
        # same at task deadline). Stragglers still get cancelled after the drain window.
        for iid in list(self._work.keys()):
            self._steer.setdefault(iid, []).append(prompts.SETTLE_WRAPUP)
        log.info("[deadline] reached -> settling (%d worker(s) asked to wrap up)",
                 len(self._work))
        self.notify()  # final planner round (wrap-up)
        for _ in range(60):          # give running workers time to wrap up + settle
            if not self._work:
                break
            await asyncio.sleep(1.0)
        for task in list(self._work.values()):
            task.cancel()
        if (await self.store.status()) == "open":
            # Reaching the wall-clock deadline with goals unmet is a timeout, not a plain
            # failure — keep them distinct so a report does not read as a hard failure.
            final = "achieved" if not await self.store.has_open_goal() else "timeout"
            await self.store.set_status(final)
            log.info("[deadline] task %s finalized as %s", self.store.exp_id, final)
        self._stop.set()
        self._notify.set()

    async def _planner_loop(self) -> None:
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(self._notify.wait(), timeout=CONFIG.heartbeat_seconds)
            except asyncio.TimeoutError:
                pass
            if self._stop.is_set():
                return
            self._notify.clear()
            await asyncio.sleep(CONFIG.debounce_seconds)  # debounce the burst
            self._notify.clear()
            try:
                await self._run_round()
            except Exception:  # a failed round must not kill the loop
                log.exception("planner round failed")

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
        summary = (intent.get("payload") or {}).get("summary", "")
        log.info("[%s] claimed intent #%d: %s", name, iid, summary)
        overview = await self.store.graph_overview()
        system_prompt = self._worker_system(intent)   # role + constraints + PINNED mandate
        worker = agents.build_worker_agent(
            self.store, iid, name, self._domain(iid), self._intent_dir(iid), system_prompt,
            skill_names=self._skills_worker,
            on_finding=lambda title: self._on_finding(iid, title),
            drain_steer=lambda: self._drain_steer(iid),
        )
        user_input = self._worker_input(overview)      # degradable global overview only
        config = {"recursion_limit": CONFIG.max_turns,
                  "configurable": {"thread_id": f"intent-{iid}"}}  # deterministic -> resumable

        task = asyncio.create_task(
            worker.ainvoke({"messages": [HumanMessage(user_input)]}, config=config))
        self._work[iid] = task
        state, reason = "done", ""
        try:
            if CONFIG.run_timeout_seconds > 0:
                await asyncio.wait_for(asyncio.shield(task), CONFIG.run_timeout_seconds)
            else:
                await task
        except asyncio.TimeoutError:
            # per-intent budget hit: cut the main run and force a settlement turn so
            # already-identified facts are written back instead of lost. Wait for the
            # cancelled run to fully unwind before resuming the SAME checkpointer thread,
            # or the two invocations would race on the intent's conversation state.
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await self._settle(iid, name, config, system_prompt)
            state = "exhausted"
        except asyncio.CancelledError:
            if task.cancelled():
                state = "stopped"  # planner kill_work (this work's task was cancelled)
            else:
                task.cancel()      # engine shutdown: propagate and exit the loop
                raise
        except GraphRecursionError:
            await self._settle(iid, name, config, system_prompt)  # out of steps: save findings
            state = "exhausted"
        except Exception as e:  # noqa: BLE001
            state, reason = "blocked", str(e)[:200]
            log.exception("[%s] intent #%d errored", name, iid)
        finally:
            self._work.pop(iid, None)
            self._steer.pop(iid, None)

        ok = await self.store.cas_intent_state(iid, "running", state, blocked_reason=reason)
        facts = await self.store.facts_yielded(iid)
        log.info("[%s] intent #%d -> %s (facts=%s, cas=%s)", name, iid, state, facts, ok)
        self.notify({"kind": "done", "intent_id": iid, "summary": summary,
                     "state": state, "facts": facts})

    async def _settle(self, intent_id: int, name: str, config: dict, system_prompt: str) -> None:
        """Resume the intent's conversation for a short wrap-up turn to save facts."""
        try:
            worker = agents.build_worker_agent(
                self.store, intent_id, name, self._domain(intent_id),
                self._intent_dir(intent_id), system_prompt, skill_names=self._skills_worker)
            cfg = {"recursion_limit": CONFIG.settle_turns,
                   "configurable": config["configurable"]}
            await worker.ainvoke({"messages": [HumanMessage(prompts.SETTLE_WRAPUP)]}, config=cfg)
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
            f"Your intent id is {intent['id']} (pass it to record_fact / report_finding).\n"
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
