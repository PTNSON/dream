"""Time limits, final-round tool admission and cancellation without target/LLM access."""
import asyncio
from dataclasses import replace
from time import monotonic
import unittest
import tempfile
import httpx
from unittest.mock import AsyncMock, Mock, patch

from langchain_core.tools import StructuredTool
from langchain_core.messages import AIMessage

from test_agent_context import ContextChatModel

from dream.config import CONFIG
from dream import main as cli
from dream.engine import engine as engine_module
from dream.execution import RunControl, execution_scope
from dream.storage import Store
from dream.scope import ScopePolicy, ScopeRule
from dream.tools import harden
from dream.tools.graph import make_worker_graph_tools
from dream.tools.shell import make_shell_tools
from dream.tools.web import make_web_tools


def fake_store():
    store = Mock(spec=Store)
    store.exp_id = 901
    status = {"value": "open"}
    store.status = AsyncMock(side_effect=lambda: status["value"])

    async def set_status(value):
        status["value"] = value

    store.set_status = AsyncMock(side_effect=set_status)
    store.constraint_block = AsyncMock(return_value="")
    store.graph_overview = AsyncMock(return_value={
        "counts": {}, "findings_total": 0, "frontier_open": 0, "running_intents": []})
    store.has_open_goal = AsyncMock(return_value=True)
    store.complete_if_goals_met = AsyncMock(return_value=False)
    store.has_active_intent = AsyncMock(return_value=False)
    store.bump_round = AsyncMock(return_value=1)
    store.cold_maintain = AsyncMock(return_value={})
    store.read_todos = AsyncMock(return_value=[])
    store.append_activity = AsyncMock()
    store.recent_target_refusals = AsyncMock(return_value=None)
    store.cas_intent_state = AsyncMock(return_value=True)
    store.facts_yielded = AsyncMock(return_value=[])
    store.claim_next = AsyncMock(return_value=None)
    store.record_fact = AsyncMock(return_value=100)
    store.start_agent_session = AsyncMock(return_value=1)
    store.append_agent_event = AsyncMock(return_value=1)
    store.finish_agent_session = AsyncMock()
    return store


class DeadlineTests(unittest.IsolatedAsyncioTestCase):
    async def test_unlimited_planner_can_run_until_explicit_cancel(self):
        engine = self.engine()
        started, cancelled = asyncio.Event(), asyncio.Event()
        async def hang():
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()
        engine._run_round = hang
        with patch.object(engine_module, 'CONFIG', self.config(planner_timeout_seconds=0)):
            task = asyncio.create_task(engine._plan_once())
            await asyncio.wait_for(started.wait(), 1)
            self.assertFalse(task.done())
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await asyncio.wait_for(task, 1)
        self.assertTrue(cancelled.is_set())

    async def test_unlimited_planner_still_obeys_task_deadline(self):
        engine = self.engine()
        engine._control.deadline = monotonic() + 0.05
        async def hang():
            await asyncio.Event().wait()
        engine._run_round = hang
        with patch.object(engine_module, 'CONFIG', self.config(planner_timeout_seconds=0)):
            await asyncio.wait_for(engine._plan_once(), 1)

    def engine(self):
        return engine_module.Engine(fake_store(), "objective", lambda *_: [], workers=1)

    def config(self, **values):
        base = dict(proxy_enabled=False, auto_report=False, deadline_seconds=0,
                    planner_timeout_seconds=0.04, settle_timeout_seconds=0.08,
                    run_timeout_seconds=0.03, debounce_seconds=0,
                    heartbeat_seconds=0.02, stagnation_rounds=0)
        base.update(values)
        return replace(CONFIG, **base)

    async def test_planner_and_final_round_have_finite_waits(self):
        for final in (False, True):
            engine = self.engine()
            cancelled = asyncio.Event()

            async def hang(*args, **kwargs):
                try:
                    await asyncio.Event().wait()
                finally:
                    cancelled.set()

            engine._planner = Mock(ainvoke=AsyncMock(side_effect=hang))
            if final:
                engine._settling = True
                engine._control.wrapping_up = True
                engine._settle_deadline = monotonic() + 0.04
            with patch.object(engine_module, "CONFIG", self.config()):
                await asyncio.wait_for(engine._plan_once(final=final), 1)
            self.assertTrue(cancelled.is_set())
            self.assertIsNone(engine._planner_task)
            engine.store.set_status.assert_not_awaited()

    async def test_settlement_blocks_probes_but_saves_facts(self):
        engine = self.engine()
        probe = AsyncMock(return_value="must not run")

        async def domain_probe():
            """Test domain probe."""
            return await probe()

        tools = harden(make_worker_graph_tools(engine.store, 10, "worker") + [
            StructuredTool.from_function(coroutine=domain_probe, name="domain_probe")])
        tools = {t.name: t for t in tools}

        async def settle(*args, **kwargs):
            self.assertIn("[blocked]", await tools["domain_probe"].ainvoke({}))
            self.assertEqual(await tools["record_fact"].ainvoke({"summary": "saved before timeout"}),
                             "fact #100 recorded")

        with patch.object(engine_module.agents, "build_worker_agent",
                          return_value=Mock(ainvoke=AsyncMock(side_effect=settle))):
            await engine._settle(10, "worker", {"configurable": {"thread_id": "test"}}, "system")
        probe.assert_not_awaited()
        engine.store.record_fact.assert_awaited_once()

    async def test_timeout_then_settlement_saves_and_marks_exhausted(self):
        engine = self.engine()
        cancelled = asyncio.Event()

        async def run(*args, **kwargs):
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        async def settle(*args, **kwargs):
            self.assertTrue(cancelled.is_set())
            tools = {t.name: t for t in harden(make_worker_graph_tools(engine.store, 10, "worker"))}
            await tools["record_fact"].ainvoke({"summary": "partial result"})

        with patch.object(engine_module, "CONFIG", self.config()), patch.object(
                engine_module.agents, "build_worker_agent", side_effect=[
                    Mock(ainvoke=AsyncMock(side_effect=run)), Mock(ainvoke=AsyncMock(side_effect=settle))]):
            await asyncio.wait_for(engine._run_intent("worker", {"id": 10, "payload": {}}), 1)
        self.assertEqual(engine.store.cas_intent_state.await_args.args, (10, "running", "exhausted"))
        engine.store.record_fact.assert_awaited_once()
        self.assertFalse(engine._work)

    async def test_kill_during_hung_settlement_releases_worker(self):
        engine = self.engine()
        settling, cancelled = asyncio.Event(), asyncio.Event()

        async def hang(*args, **kwargs):
            await asyncio.Event().wait()

        async def settle(*args, **kwargs):
            settling.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        with patch.object(engine_module, "CONFIG", self.config(settle_timeout_seconds=5)), patch.object(
                engine_module.agents, "build_worker_agent", side_effect=[
                    Mock(ainvoke=AsyncMock(side_effect=hang)), Mock(ainvoke=AsyncMock(side_effect=settle)),
                    Mock(ainvoke=AsyncMock())]):
            task = asyncio.create_task(engine._run_intent("worker", {"id": 10, "payload": {}}))
            await asyncio.wait_for(settling.wait(), 1)
            engine.kill_work(10, "cancel this direction")
            await asyncio.wait_for(task, 1)
            # This assertion checks worker reuse, not a 30ms deadline on a busy CI
            # host. Keep the first intent's short cutoff to enter settlement.
            await engine._run_intent("worker", {"id": 11, "payload": {}, "run_remaining_seconds": 5.0})
        self.assertTrue(cancelled.is_set())
        states = [c.args[2] for c in engine.store.cas_intent_state.await_args_list]
        self.assertEqual(states, ["stopped", "done"])
        self.assertFalse(engine._work)

    async def test_full_engine_deadline_drains_hung_worker_and_final_planner(self):
        engine = self.engine()
        intents = [{"id": 10, "payload": {"summary": "work"}}]
        engine.store.claim_next = AsyncMock(side_effect=lambda _: intents.pop() if intents else None)

        async def hang(*args, **kwargs):
            await asyncio.Event().wait()

        planner = Mock(ainvoke=AsyncMock(side_effect=hang))
        worker = Mock(ainvoke=AsyncMock(side_effect=hang))
        cfg = self.config(deadline_seconds=0.12, planner_timeout_seconds=2,
                          run_timeout_seconds=2, settle_timeout_seconds=0.3)
        with patch.object(engine_module, "CONFIG", cfg), patch.object(
                engine_module.agents, "build_worker_agent", return_value=worker), patch.object(
                engine_module.agents, "build_planner_agent", return_value=planner):
            await asyncio.wait_for(engine.run(), 2)
        self.assertEqual(await engine.store.status(), "timeout")
        self.assertFalse(engine._work)
        self.assertEqual(engine.store.cas_intent_state.await_args.args[2], "exhausted")
        self.assertGreaterEqual(worker.ainvoke.await_count, 2)  # main run and save-only attempt
        final = engine._render_round({}, [], [])
        self.assertIn("Do NOT dispatch", final)
        self.assertNotIn("you MUST produce at least one", final)

    async def test_engine_cancellation_stops_active_worker_and_saves_state(self):
        engine = self.engine()
        started, cancelled = asyncio.Event(), asyncio.Event()
        intents = [{"id": 10, "payload": {}}]
        engine.store.claim_next = AsyncMock(side_effect=lambda _: intents.pop() if intents else None)

        async def hang(*args, **kwargs):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        with patch.object(engine_module, "CONFIG", self.config(run_timeout_seconds=5)), patch.object(
                engine_module.agents, "build_worker_agent", return_value=Mock(ainvoke=AsyncMock(side_effect=hang))), \
                patch.object(engine_module.agents, "build_planner_agent", return_value=Mock(ainvoke=AsyncMock())):
            task = asyncio.create_task(engine.run())
            await asyncio.wait_for(started.wait(), 1)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await asyncio.wait_for(task, 1)
        self.assertTrue(cancelled.is_set())
        self.assertEqual(engine.store.cas_intent_state.await_args.args[2], "stopped")
        self.assertFalse(engine._work)

    async def test_kill_before_worker_first_step_does_not_leave_running_intent(self):
        engine = self.engine()
        with patch.object(engine_module.agents, "build_worker_agent") as build:
            task = asyncio.create_task(engine._run_intent("worker", {"id": 10, "payload": {}}))
            # This callback is queued before the newly-created inner worker's first step.
            asyncio.get_running_loop().call_soon(engine.kill_work, 10)
            await asyncio.wait_for(task, 1)
        build.assert_not_called()
        self.assertEqual(engine.store.cas_intent_state.await_args.args[2], "stopped")
        self.assertFalse(engine._work)

    async def test_budget_expiring_during_scope_lookup_never_sends_request(self):
        store = fake_store()
        control = RunControl()

        async def scope():
            control.wrapping_up = True
            return ScopePolicy((ScopeRule.parse("subdomain", "example.test"),))

        store.scope_policy = AsyncMock(side_effect=scope)
        client_type = httpx.AsyncClient
        sent = []
        def handler(req):
            sent.append(req)
            return httpx.Response(200)
        def client(**kwargs):
            return client_type(transport=httpx.MockTransport(handler), **kwargs)
        with execution_scope(control), patch("dream.tools.web.httpx.AsyncClient", side_effect=client):
            tool = next(t for t in make_web_tools(store, 10, ".") if t.name == "http_request")
            result = await tool.ainvoke({"method": "GET", "url": "https://example.test/"})
        self.assertIn("budget ended", result["error"])
        self.assertFalse(sent)

    async def test_budget_expiring_during_approval_never_starts_command(self):
        control = RunControl()

        async def approve(command):
            control.wrapping_up = True
            return True, "approved too late"

        with execution_scope(control), patch("dream.tools.shell.get_guard") as guard, \
                patch("dream.tools.shell.run_shell", new=AsyncMock()) as run:
            guard.return_value.authorize = AsyncMock(side_effect=approve)
            tool = next(t for t in make_shell_tools(None, None, ".") if t.name == "run_command")
            result = await tool.ainvoke({"command": "must not run"})
        self.assertIn("budget ended", result["error"])
        run.assert_not_awaited()

    async def test_report_tail_is_bounded_at_task_deadline(self):
        engine = self.engine()

        async def hang(*args, **kwargs):
            await asyncio.Event().wait()

        engine._settling = True
        engine._settle_deadline = monotonic() + 0.03
        with patch.object(engine_module, "CONFIG", self.config(auto_report=True)), \
                patch.object(engine_module, "synthesize_finding_report", side_effect=hang):
            engine._on_finding(10, "first", 21)
            engine._on_finding(10, "second", 22)
            await asyncio.wait_for(engine._finish_reports(), 1)
        self.assertFalse(engine._reports)

    async def test_admission_is_local_to_each_run_and_blocks_sync_tools_too(self):
        called = []

        def probe():
            """Test synchronous probe."""
            called.append(True)
            return "ran"

        tool = harden([StructuredTool.from_function(func=probe, name="custom_probe")])[0]
        async def invoke(control):
            with execution_scope(control):
                await asyncio.sleep(0)
                return tool.invoke({})

        blocked, allowed = await asyncio.gather(invoke(RunControl(wrapping_up=True)), invoke(RunControl()))
        self.assertIn("[blocked]", blocked)
        self.assertEqual(allowed, "ran")
        self.assertEqual(called, [True])

    async def test_goal_decomposition_timeout_still_installs_fallback_goal(self):
        store = fake_store()
        store.has_open_goal = AsyncMock(return_value=False)
        store.add_goal = AsyncMock(return_value=1)
        store.scope_hosts = AsyncMock(return_value=["example.test"])

        async def hang(*args, **kwargs):
            await asyncio.Event().wait()

        with patch.object(cli, "CONFIG", self.config()), patch.object(
                cli.agents, "build_goals_agent", return_value=Mock(ainvoke=AsyncMock(side_effect=hang))):
            await asyncio.wait_for(cli._decompose(store, "test existing scope", ""), 1)
        store.add_goal.assert_awaited_once_with("test existing scope")

    async def test_retester_timeout_records_an_inconclusive_interruption(self):
        engine = self.engine()
        engine.store.get_finding = AsyncMock(return_value={"state": "confirmed", "payload": {"title": "old issue"}})
        engine.store.list_retests = AsyncMock(return_value=[])
        engine.store.finalize_retest = AsyncMock()
        cancelled = asyncio.Event()

        async def hang(*args, **kwargs):
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        with patch.object(engine_module, "CONFIG", self.config()), patch.object(
                engine_module.agents, "build_retester_agent", return_value=Mock(ainvoke=AsyncMock(side_effect=hang))):
            self.assertEqual(await asyncio.wait_for(engine.retest(10), 1), [])
        self.assertTrue(cancelled.is_set())
        engine.store.finalize_retest.assert_awaited_once()
        self.assertIn('limit', engine.store.finalize_retest.await_args.args[2])

    async def test_real_langgraph_wrapup_cannot_run_network_shell_or_domain_tools(self):
        engine = self.engine()
        probe = AsyncMock(return_value="must not run")

        async def domain_probe():
            """Test custom domain action."""
            return await probe()

        engine._domain_factory = lambda *_: [StructuredTool.from_function(
            coroutine=domain_probe, name="domain_probe")]
        calls = [("http_request", {"method": "GET", "url": "https://example.test/"}),
                 ("run_command", {"command": "must not run"}), ("domain_probe", {}),
                 ("record_fact", {"summary": "already observed partial result"})]
        model = ContextChatModel(responses=[
            AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"stop-{i}"}
                                               for i, (name, args) in enumerate(calls[:3])]),
            AIMessage(content="", tool_calls=[{"name": calls[3][0], "args": calls[3][1], "id": "save"}]),
            AIMessage(content="Saved existing result and stopped.")])
        with tempfile.TemporaryDirectory() as workdir, \
                patch.object(engine_module, "CONFIG", replace(CONFIG, settle_turns=20)), \
                patch("dream.agents.worker.get_model", return_value=model), \
                patch("dream.tools.web.httpx.AsyncClient") as http, \
                patch("dream.tools.shell.run_shell", new=AsyncMock()) as shell:
            engine._taskdir = workdir
            await engine._settle(10, "worker", {"configurable": {"thread_id": "stop-tools-test"}}, "save only")
        http.assert_not_called()
        shell.assert_not_awaited()
        probe.assert_not_awaited()
        engine.store.record_fact.assert_awaited_once()
        self.assertEqual(model.responses, [])


if __name__ == "__main__":
    unittest.main()
