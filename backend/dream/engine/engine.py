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
import re
import uuid
from time import monotonic
from typing import Callable

from langchain_core.messages import HumanMessage
from langgraph.errors import GraphRecursionError

from .. import agents, bgtasks, prompts, proxy as proxymod, skillkit
from ..config import CONFIG
from ..budgets import recursion_limit
from ..agent_logging import invoke_agent
from ..execution import RunControl, execution_scope
from ..reporter import synthesize_finding_report
from ..storage import Store
from ..storage.coldgraph_algo import ColdParams
from ..agents.coldcompactor import ColdCompactor
from ..recovery import TaskOwner, TaskBusy, RecoveryRequired, current_owner, worker_resume_input

log = logging.getLogger("dream.engine")


def _fmt_goal(body: str, goal: str) -> str:
    """Substitute {goal} in a (possibly user-edited) prompt body, robustly.

    Prefer str.format (the default template doubles literal JSON braces); fall back to a
    plain {goal} replace if a hand-edit left unescaped braces that would break format."""
    try:
        return body.format(goal=goal)
    except (KeyError, IndexError, ValueError):
        return body.replace("{goal}", goal)


def _infrastructure_failure(error: BaseException) -> bool:
    """Recognize provider payment/rate errors and refused target connections."""
    pending = [error]
    while pending:
        current = pending.pop()
        status = getattr(current, 'status_code', None)
        message = str(current).lower()
        if status in (402, 429) or re.search(r'(?<!\d)(?:402|429)(?!\d)', message) or any(marker in message for marker in (
            'payment required', 'rate limit',
            'econnrefused', 'connection refused', 'connecterror: [errno 111]')):
            return True
        pending.extend(getattr(current, 'exceptions', ()))
        if current.__cause__:
            pending.append(current.__cause__)
    return False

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
        self._stop_reason = ""
        self._control = RunControl()
        self._settle_deadline: float | None = None
        self._planner_lock = asyncio.Lock()
        self._planner_task: asyncio.Task | None = None
        self._infra_failures = 0
        self._infra_tripped = False
        # Background cold-graph compaction (minor/major): maintain runs sync per
        # round; the LLM fold runs off the hot path, one at a time, with a cooldown.
        self._compactor = ColdCompactor(
            store, params=ColdParams(r=CONFIG.cold_fold_rounds, k=max(2, CONFIG.cold_fold_min)),
            n=CONFIG.cold_minor_threshold, m=CONFIG.cold_major_threshold,
            max_fold=CONFIG.cold_fold_max, should_stop=self._stop.is_set)

    async def _record_infrastructure_failure(self, error: BaseException) -> None:
        if not _infrastructure_failure(error):
            self._infra_failures = 0
            return
        self._infra_failures += 1
        if self._infra_failures < 3 or self._infra_tripped:
            return
        await self._pause_for_infrastructure(
            f"Repeated provider or target connection failure: {str(error)[:300]}")

    async def _pause_for_infrastructure(self, reason: str) -> None:
        if self._infra_tripped:
            return
        self._infra_tripped = True
        log.error("[circuit-breaker] pausing task %s: %s", self.store.exp_id, reason)
        if isinstance(self.store, Store) and getattr(self.store, 'pool', None) is not None:
            from ..task_control import request_control
            try:
                await request_control(self.store.pool, self.store.exp_id, 'pause', reason)
            except Exception:
                log.exception("[circuit-breaker] could not persist pause request")
        self._stop_execution(reason)

    async def _check_target_refusals(self) -> None:
        if not isinstance(self.store, Store) or self._infra_tripped:
            return
        refusal = await self.store.recent_target_refusals()
        if refusal:
            await self._pause_for_infrastructure(
                f"Target {refusal[0]} refused {refusal[1]} connections within two minutes")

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
            if isinstance(self.store, Store) and getattr(self.store, 'pool', None) is not None:
                async with self.store.pool.acquire() as con:
                    configured_trigger = await con.fetchval(
                        "SELECT EXISTS(SELECT 1 FROM registry_triggers t JOIN registry_agents a ON a.key=t.agent_key "
                        "WHERE t.agent_key='reporter' AND t.event='finding.created' AND t.enabled AND a.enabled)")
                if configured_trigger:
                    return  # registry job owns automatic reporting; avoid the legacy callback duplicate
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

    async def run(self, *, resume: bool = False) -> None:
        if current_owner() is not None and current_owner().store is not self.store:
            raise TaskBusy('Engine must use the active owner Store; create a separate owned run for another task')
        if current_owner() is None and getattr(self.store, 'pool', None) is not None:
            async with TaskOwner(self.store, resume=resume):
                await self._run_controlled()
        else:
            await self._run_controlled()

    async def _run_controlled(self) -> None:
        """Start the planner loop + worker pool and run until the task is terminal."""
        owner = current_owner()
        remaining = await owner.prepare_budget() if owner else (CONFIG.deadline_seconds if CONFIG.deadline_seconds > 0 else None)
        self._control.deadline = monotonic() + remaining if remaining is not None else None
        self._control.owner_guard = owner.execution_allowed if owner else None
        with execution_scope(self._control):
            try:
                await self._run()
            finally:
                self._control.stopped = True
                # The planner's book (no owning intent, so it never holds background jobs).
                bgtasks.close_dir(self._taskdir)

    async def _run(self) -> None:
        self._constraints = await self.store.constraint_block()
        # Visible skills per agent — a code constant (skillkit.DEFAULT_SKILL_VISIBILITY);
        # api-recon is bound to the worker.
        self._skills_worker = skillkit.visible_for("worker")
        skills_planner = skillkit.visible_for("planner")
        # Prompts come straight from the code constants (edit code -> applies next run).
        self._worker_body = prompts.WORKER_SYSTEM
        planner_body = prompts.PLANNER_SYSTEM
        owner = current_owner()
        if owner and owner.resume:
            # An expired task never receives a fresh work or grace budget on restart.
            if self._control.deadline is not None and monotonic() >= self._control.deadline:
                async with self.store.pool.acquire() as con:
                    await con.execute("UPDATE exploration_nodes SET state='exhausted',owner=NULL,completed_at=now(), "
                                      "blocked_reason='task expired while interrupted' WHERE exploration_id=$1 "
                                      "AND kind='intent' AND state IN ('open','running')", self.store.exp_id)
                await self.store.set_status('timeout' if await self.store.has_open_goal() else 'achieved')
                return
            await self._recover_intents(owner)
            self._constraints = await self.store.constraint_block()
        completed = await self._complete_goals()
        if not completed:
            self._planner = agents.build_planner_agent(
                self.store, _fmt_goal(planner_body, self.goal), self._taskdir,
                skill_names=skills_planner, kill_work=self.kill_work, steer_work=self.steer_work)
        if owner and owner.resume and CONFIG.auto_report:
            for fid in await self.store.confirmed_finding_ids():
                finding = await self.store.get_finding(fid)
                if finding.get('report_status') != 'current':
                    self._reports[fid] = asyncio.create_task(self._report_finding(fid))
        if completed:
            await self._schedule_registry_jobs()
            await self._finish_reports()
            return
        # Recording MITM proxy: capture ALL tool traffic as evidence (best-effort).
        proxy_on = False
        if CONFIG.proxy_enabled:
            try:
                scope_policy = await self.store.scope_policy()
                proxy_settings = await proxymod.start_proxy(self.store, CONFIG.proxy_port, CONFIG.proxy_confdir,
                                           scope_policy=scope_policy)
                proxy_on = True
                log.info("[proxy] recording on %s (scope rules: %s)",
                         proxy_settings['_URL'], [r.value for r in scope_policy.rules])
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
                if isinstance(self.store, Store) and getattr(self.store, 'pool', None) is not None:
                    loops.append(tg.create_task(self._registry_loop()))
                    if issubclass(type(self.store), Store):
                        loops.append(tg.create_task(self._operator_loop()))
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
                if isinstance(self.store, Store) and getattr(self.store, 'pool', None) is not None and not asyncio.current_task().cancelling():
                    try:
                        await self._schedule_registry_jobs()
                    except Exception:
                        log.exception('Could not schedule remaining registry jobs; persisted events remain available')
                await self._finish_reports()
            finally:
                await self._compactor.aclose()
                if proxy_on:
                    await proxymod.stop_proxy()

    async def _schedule_registry_jobs(self):
        if not isinstance(self.store, Store) or getattr(self.store, 'pool', None) is None:
            return
        from ..registry_jobs import enqueue, claim, run_job
        await enqueue(self.store.pool)
        while (job := await claim(self.store)) is not None:
            self._reports[-job['id']] = asyncio.create_task(run_job(self.store, job), name=f"registry-job-{job['id']}")

    async def _registry_loop(self):
        while not self._stop.is_set():
            try:
                await self._schedule_registry_jobs()
            except Exception:
                log.exception('Registry scheduling failed; retrying persisted events')
            await asyncio.sleep(0.5)

    async def _operator_loop(self):
        from ..task_directives import deliver
        while not self._stop.is_set():
            try:
                await deliver(self)
            except Exception:
                log.exception('Operator directive delivery failed; retrying persisted commands')
            await asyncio.sleep(0.2)

    async def _recover_intents(self, owner) -> None:
        """Restore worker conversations; pending tools no longer require manual skip."""
        for iid in owner.candidates:
            intent = await self.store.node_detail(iid)
            assets = await self.store.assets_by_ids((intent.get('payload') or {}).get('asset_ids') or [])
            worker = agents.build_worker_agent(self.store, iid, 'recovery', self._domain(iid),
                self._intent_dir(iid), self._worker_system(intent, assets), skill_names=self._skills_worker)
            config = {'configurable': {'thread_id': f'intent-{iid}'}}
            try:
                async with asyncio.timeout(10):
                    snapshot = await worker.aget_state(config)
                exists = bool(snapshot.config.get('configurable', {}).get('checkpoint_id'))
                if not exists:
                    async with self.store.pool.acquire() as con:
                        await con.execute("UPDATE exploration_nodes SET payload=payload-'_resume_pending' WHERE id=$1", iid)
                elif not snapshot.next:
                    await self.store.cas_intent_state(iid, 'open', 'done', blocked_reason='recovered completed checkpoint')
            except (ValueError, asyncio.TimeoutError) as error:
                raise RecoveryRequired(f'cannot read checkpoint for intent #{iid}; use the original runtime and database') from error
            finally:
                # This agent only read the checkpoint; a later run of the intent opens its own book.
                bgtasks.close_dir(self._intent_dir(iid))

    async def retest(self, finding_id: int, notes: str = '') -> list | None:
        if current_owner() is not None and current_owner().store is not self.store:
            raise TaskBusy('Retester must use the active owner Store')
        if current_owner() is None and getattr(self.store, 'pool', None) is not None:
            async with TaskOwner(self.store, auxiliary=True):
                return await self._retest(finding_id, notes)
        return await self._retest(finding_id, notes)

    async def _retest(self, finding_id: int, notes: str = '') -> list | None:
        """Run the retester agent once against one finding; return its retest history."""
        finding = await self.store.get_finding(finding_id)
        if finding is None:
            return None
        self._constraints = await self.store.constraint_block()
        retester_body = prompts.RETESTER_SYSTEM
        payload = finding.get("payload") or {}
        prompt = self._constraints + (
            "[Finding to re-verify]:\n"
            f"{json.dumps(payload, ensure_ascii=False)}\n"
            f"Finding id: {finding_id}. Reproduce the original steps and conclude with conclude_retest."
        )
        if notes:prompt += '\nOperator retest notes (within the existing scope):\n' + notes
        config = {"recursion_limit": recursion_limit(CONFIG.max_turns),
                  "configurable": {"thread_id": f"retest-{finding_id}-{uuid.uuid4().hex}"}}
        budget = (CONFIG.run_timeout_seconds if CONFIG.run_timeout_seconds > 0
                  else CONFIG.planner_timeout_seconds)
        control = RunControl(deadline=monotonic() + budget if budget > 0 else None)
        sessions = []
        interruption = ''
        try:
            agent = agents.build_retester_agent(
                self.store, finding_id, self._domain(finding_id),
                os.path.join(self._taskdir, f"retest{finding_id}"), retester_body)
            with execution_scope(control):
                async with asyncio.timeout_at(control.deadline):
                    await invoke_agent(agent, {"messages": [HumanMessage(prompt)]}, store=self.store,
                                       role="retester", node_id=finding_id, config=config, durability='sync',
                                       on_session=sessions.append)
        except (GraphRecursionError, asyncio.TimeoutError):
            interruption = 'Retester time/step limit reached; verification could not be completed.'
            log.warning("[retester] finding #%d reached its time/step limit; recording cannot_confirm", finding_id)
        except asyncio.CancelledError:
            interruption = 'Retester cancelled before successful completion.'
            raise
        except Exception as error:
            interruption = f'Retester failed: {type(error).__name__}: {str(error)[:300]}'
            log.exception('[retester] finding #%d failed; recording cannot_confirm', finding_id)
        finally:
            control.stopped = True
            try:
                await bgtasks.close_dir_and_wait(os.path.join(self._taskdir, f"retest{finding_id}"))
            finally:
                async with asyncio.timeout(5):
                    await self.store.finalize_retest(finding_id, sessions[0] if sessions else None, interruption)
        return await self.store.list_retests(finding_id)

    # ---- loops -----------------------------------------------------------

    async def _watch_terminal(self) -> None:
        while not self._stop.is_set():
            if (await self.store.status()) != "open":
                self._stop_execution()
                if self._planner_task is not None:
                    self._planner_task.cancel()
                return
            await asyncio.sleep(1.0)

    def _stop_execution(self, reason: str = "") -> None:
        if reason:
            self._stop_reason = reason
        self._control.stopped = True
        self._stop.set()
        self._notify.set()
        for task in list(self._work.values()):
            task.cancel()

    async def _complete_goals(self) -> bool:
        if not await self.store.complete_if_goals_met():
            return False
        # save success, close admission and cancel active workers
        # immediately, without waiting for the frontier or the terminal poll.
        self._stop_execution("all goals met")
        log.info("task %s complete (all goals met)", self.store.exp_id)
        return True

    async def _deadline_coordinator(self) -> None:
        if self._control.deadline is None:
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
        owner = current_owner()
        grace = await owner.wrapup_remaining() if owner else CONFIG.settle_timeout_seconds
        self._settle_deadline = monotonic() + grace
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
            budget = CONFIG.planner_timeout_seconds or None
            if final:
                remaining = self._wrapup_budget()
                budget = min(budget, remaining) if budget is not None else remaining
            elif self._control.deadline is not None:
                remaining = max(0.0, self._control.deadline - monotonic())
                budget = min(budget, remaining) if budget is not None else remaining
            if budget is not None and budget <= 0:
                return
            control = RunControl(deadline=monotonic() + budget if budget is not None else None, parent=self._control,
                                 wrapping_up=final)
            with execution_scope(control):
                task = asyncio.create_task(self._run_round())
            self._planner_task = task
            try:
                await asyncio.wait_for(task, budget)
                self._infra_failures = 0
            except asyncio.TimeoutError:
                log.warning("[planner] round stopped at its time limit (final=%s)", final)
            except asyncio.CancelledError:
                if asyncio.current_task().cancelling():
                    raise
                # The deadline/terminal coordinator cancelled this round, not its loop.
            except Exception as error:
                log.exception("planner round failed")
                await self._record_infrastructure_failure(error)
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
        if await self._complete_goals():
            return
        if not await self.store.has_open_goal():  # goalless: finish by frontier exhaustion
            self._triggers.clear()
            if not await self.store.has_active_intent():
                await self.store.set_status("achieved")
                log.info("task %s complete (goalless: frontier empty)", self.store.exp_id)
            return

        self._round = await self.store.bump_round()
        # cold-graph: sync maintain (stamp/clear hot-cold) before we read the overview, then
        # trigger background LLM compaction (minor/major) off the planner hot path.
        try:
            stats = await self.store.cold_maintain(
                self._round, CONFIG.cold_fold_rounds, CONFIG.cold_fold_min, CONFIG.cold_fold_max)
            self._compactor.on_round(self._round, stats)
        except Exception:  # noqa: BLE001 — compaction is best-effort, never block a round
            log.exception("cold-graph maintenance failed")
        triggers = self._triggers
        self._triggers = []
        overview = await self.store.context_overview() if issubclass(type(self.store), Store) else await self.store.graph_overview()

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
            await invoke_agent(self._planner, {"messages": [HumanMessage(prompt)]}, store=self.store,
                               role="planner", phase="final" if self._settling else f"round-{self._round}",
                               config={"recursion_limit": recursion_limit(CONFIG.max_turns)})
            await self._check_target_refusals()
        except GraphRecursionError:
            log.warning("[planner] round %d hit step budget", self._round)

        await self._complete_goals()

    async def _worker_loop(self, name: str) -> None:
        while not self._stop.is_set():
            if (await self.store.status()) != "open":
                return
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
            if intent.get('run_remaining_seconds') is not None and intent['run_remaining_seconds'] <= 0:
                state, reason = 'exhausted', 'original intent time budget expired'
                return
            overview = await self.store.context_overview() if issubclass(type(self.store), Store) else await self.store.graph_overview()
            assets = await self.store.assets_by_ids((intent.get('payload') or {}).get('asset_ids') or [])
            system_prompt = self._worker_system(intent, assets)
            worker = agents.build_worker_agent(
                self.store, iid, name, self._domain(iid), self._intent_dir(iid), system_prompt,
                skill_names=self._skills_worker,
                on_finding_recorded=lambda fid, title: self._on_finding(iid, title, fid),
                drain_steer=lambda: self._drain_steer(iid))
            config = {"recursion_limit": recursion_limit(CONFIG.max_turns),
                      "configurable": {"thread_id": f"intent-{iid}"}}
            deadline = self._control.deadline
            remaining = intent.get('run_remaining_seconds') if 'run_remaining_seconds' in intent else (
                CONFIG.run_timeout_seconds if CONFIG.run_timeout_seconds > 0 else None)
            if remaining is not None:
                own_deadline = monotonic() + remaining
                deadline = min(deadline, own_deadline) if deadline is not None else own_deadline
            control = RunControl(deadline=deadline, parent=self._control)
            try:
                with execution_scope(control):
                    async with asyncio.timeout_at(deadline):
                        resuming = bool((intent.get('payload') or {}).get('_resume_pending'))
                        if resuming:
                            snapshot = await worker.aget_state(config)
                            inputs = worker_resume_input(snapshot.values.get('messages', []))
                        else:
                            inputs = {"messages": [HumanMessage(self._worker_input(overview))]}
                        await invoke_agent(worker, inputs, store=self.store, role="worker", node_id=iid,
                                           phase='resume' if resuming else 'run', config=config, durability='sync')
                await self._check_target_refusals()
                self._infra_failures = 0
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
            await self._record_infrastructure_failure(e)
        finally:
            try:
                await bgtasks.close_dir_and_wait(self._intent_dir(iid))
            finally:
                await self._save_intent_state(name, intent, state, reason)

    def _interrupted_state(self) -> tuple[str, str]:
        if self._stop_reason == "all goals met":
            return "stopped", "task completed: all goals met"
        expired = self._settling or (self._control.deadline is not None
                                     and monotonic() >= self._control.deadline)
        return ("exhausted", "task budget ended") if expired else ("stopped", "worker cancelled")

    async def _save_intent_state(self, name: str, intent: dict, state: str, reason: str) -> None:
        iid = intent["id"]
        try:
            async with asyncio.timeout(5):
                ok = await self.store.cas_intent_state(iid, "running", state, blocked_reason=reason,
                                                       recoverable=state == 'stopped' and self._control.stopped)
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
                    await invoke_agent(worker, {"messages": [HumanMessage(prompts.SETTLE_WRAPUP)]},
                                       store=self.store, role="worker", node_id=intent_id,
                                       phase="settlement", config=cfg, durability='sync')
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
                elif t.get('kind') == 'operator':
                    parts.append(f"- operator directive #{t.get('directive_id')}: {t.get('message','')}")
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

    def _worker_system(self, intent: dict, assets: list[dict] | None = None) -> str:
        """Role + operating constraints + PINNED intent mandate — rebuilt each run, never
        compacted (the mandate is pinned in the system prompt for exactly this reason)."""
        payload = intent.get("payload") or {}
        mandate = (
            "\n\n[Your assigned intent — the ONLY task for this run; execute it, record facts, "
            "then stop]:\n"
            f"{json.dumps(payload, ensure_ascii=False)}\n"
            f"Target asset details: {json.dumps(assets or [], ensure_ascii=False, default=str)}\n"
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
