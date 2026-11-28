"""Reporter behavior: real tools/LangGraph/SQL with a deterministic local chat model."""
import asyncio
import contextlib
import io
import json
import os
import sys
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
import uuid
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from unittest.mock import AsyncMock, Mock, patch

import asyncpg
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field

from dream import main as cli, report
from dream import reporter as runner
from dream.config import CONFIG
from dream.engine import engine as engine_module
from dream.storage import Store
from dream.storage.db import _SCHEMA, _init_connection
from dream.tools.graph import make_worker_graph_tools
from dream.tools.reporter import make_reporter_tools


MARKDOWN = """## Overview
Recorded access-control issue at /api/item.
## Impact
High: another user's recorded item was returned.
## Affected Scope
GET https://example.test/api/item?id=2
## Reproduction Steps
Use the recorded session and request id=2.
## Evidence & Captured Traffic
```http
GET /api/item?id=2 HTTP/1.1
HTTP/1.1 200 OK
```
## Proof of Concept (PoC)
The reproduction request above is the PoC. Session value is unverified.
## Root Cause
Unverified / Needs further inspection: server-side ownership check.
## Remediation & Hardening
Validate the requested item's ownership before returning it.
"""


class ScriptedChatModel(BaseChatModel):
    """Runs actual agent/tool dispatch without an API provider or target access."""
    responses: list[AIMessage]
    bound_tools: list[str] = Field(default_factory=list)
    seen_messages: list = Field(default_factory=list)

    @property
    def _llm_type(self):
        return "reporter-test-script"

    def bind_tools(self, tools, **kwargs):
        self.bound_tools = [tool.name for tool in tools]
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.seen_messages = list(messages)
        return ChatResult(generations=[ChatGeneration(message=self.responses.pop(0))])


def script(finding_id, evidence_id):
    calls = [
        ("get_finding_detail", {"finding_id": finding_id}),
        ("search_worker_traces", {"query": "item"}),
        ("traffic_search", {"query": "/api/item"}),
        ("traffic_get", {"evidence_id": evidence_id}),
        ("update_finding_report", {"finding_id": finding_id, "report_markdown": MARKDOWN}),
    ]
    return ScriptedChatModel(responses=[AIMessage(content="", tool_calls=[{
        "name": name, "args": args, "id": f"call-{i}",
    }]) for i, (name, args) in enumerate(calls)] + [AIMessage(content="Finding documented.")])


class ReporterEngineTests(unittest.IsolatedAsyncioTestCase):
    def engine(self):
        store = Mock(spec=Store)
        store.exp_id = 7
        store.start_agent_session = AsyncMock(return_value=1)
        store.append_agent_event = AsyncMock(return_value=1)
        store.finish_agent_session = AsyncMock()
        store.constraint_block = AsyncMock(return_value="")
        store.complete_if_goals_met = AsyncMock(return_value=False)
        return engine_module.Engine(store, "objective", lambda *_: [], workers=1)

    async def test_opt_in_exact_ids_and_duplicate_titles(self):
        engine = self.engine()
        with patch.object(engine_module, "CONFIG", replace(CONFIG, auto_report=False)):
            engine._on_finding(10, "same title", 21)
        self.assertTrue(engine._notify.is_set())
        self.assertFalse(engine._reports)
        synthesize = AsyncMock(return_value=MARKDOWN)
        with patch.object(engine_module, "CONFIG", replace(CONFIG, auto_report=True)), \
                patch.object(engine_module, "synthesize_finding_report", synthesize):
            engine._on_finding(10, "same title", 21)
            engine._on_finding(10, "same title", 21)
            engine._on_finding(10, "same title", 22)
            engine._on_finding(10, "legacy callback without ID")
            await engine._finish_reports()
        self.assertEqual([c.args[1] for c in synthesize.await_args_list], [21, 22])
        self.assertFalse(engine._reports)

    async def test_failure_does_not_stop_exploration(self):
        engine = self.engine()
        with patch.object(engine_module, "CONFIG", replace(CONFIG, auto_report=True)), \
                patch.object(engine_module, "synthesize_finding_report", AsyncMock(side_effect=RuntimeError("offline"))), \
                self.assertLogs("dream.engine", level="ERROR"):
            engine._on_finding(10, "title", 21)
            await engine._finish_reports()
        self.assertFalse(engine._stop.is_set())

    async def test_run_drains_reports_before_returning(self):
        engine = self.engine()
        finished = []

        async def synthesize(*args):
            await asyncio.sleep(0.01)
            finished.append(True)

        async def planner():
            engine._on_finding(10, "title", 21)
            engine._stop.set()

        with patch.object(engine_module, "CONFIG", replace(CONFIG, auto_report=True, proxy_enabled=False)), \
                patch.object(engine_module, "synthesize_finding_report", side_effect=synthesize), \
                patch.object(engine_module.agents, "build_planner_agent", return_value=Mock()), \
                patch.object(engine, "_planner_loop", side_effect=planner), \
                patch.object(engine, "_worker_loop", new=AsyncMock()), \
                patch.object(engine, "_watch_terminal", new=AsyncMock()), \
                patch.object(engine, "_deadline_coordinator", new=AsyncMock()):
            await engine.run()
        self.assertEqual(finished, [True])
        self.assertFalse(engine._reports)

    async def test_engine_cancellation_cancels_and_drains_reporters(self):
        engine = self.engine()
        started, cancelled = asyncio.Event(), asyncio.Event()

        async def synthesize(*args):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        async def planner():
            engine._on_finding(10, "title", 21)
            await asyncio.Event().wait()

        with patch.object(engine_module, "CONFIG", replace(CONFIG, auto_report=True, proxy_enabled=False)), \
                patch.object(engine_module, "synthesize_finding_report", side_effect=synthesize), \
                patch.object(engine_module.agents, "build_planner_agent", return_value=Mock()), \
                patch.object(engine, "_planner_loop", side_effect=planner), \
                patch.object(engine, "_worker_loop", new=AsyncMock()), \
                patch.object(engine, "_watch_terminal", new=AsyncMock()), \
                patch.object(engine, "_deadline_coordinator", new=AsyncMock()):
            task = asyncio.create_task(engine.run())
            await asyncio.wait_for(started.wait(), 2)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertTrue(cancelled.is_set())
        self.assertFalse(engine._reports)

    async def test_settlement_wires_the_exact_finding_callback(self):
        engine = self.engine()
        agent = Mock(ainvoke=AsyncMock())
        with patch.object(engine_module.agents, "build_worker_agent", return_value=agent) as build, \
                patch.object(engine_module, "CONFIG", replace(CONFIG, auto_report=False)):
            await engine._settle(10, "worker", {"configurable": {"thread_id": "intent-10"}}, "system")
            build.call_args.kwargs["on_finding_recorded"](21, "title")
        self.assertEqual(engine._triggers[-1], {"kind": "finding", "intent_id": 10, "summary": "title"})

    async def test_worker_callback_keeps_legacy_callback_and_passes_saved_id(self):
        store = Mock(spec=Store)
        store.report_finding = AsyncMock(return_value=21)
        store.append_activity = AsyncMock()
        legacy, recorded = Mock(), Mock()
        tools = {t.name: t for t in make_worker_graph_tools(store, 10, "worker", legacy, recorded)}
        await tools["report_finding"].ainvoke({"title": "title"})
        legacy.assert_called_once_with("title")
        recorded.assert_called_once_with(21, "title")
        store.report_finding.side_effect = ValueError("invalid assets")
        await tools["report_finding"].ainvoke({"title": "invalid"})
        self.assertEqual(recorded.call_count, 1)


@unittest.skipUnless(os.environ.get("DREAM_TEST_PG_DSN"), "set a dedicated DREAM_TEST_PG_DSN")
class ReporterPostgresTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.schema = "dream_reporter_test_" + uuid.uuid4().hex
        self.admin = await asyncpg.connect(os.environ["DREAM_TEST_PG_DSN"])
        self.addAsyncCleanup(self.admin.close)
        await self.admin.execute(f'CREATE SCHEMA "{self.schema}"')
        self.addAsyncCleanup(self.admin.execute, f'DROP SCHEMA "{self.schema}" CASCADE')
        self.pool = await self.new_pool()
        self.addAsyncCleanup(self.pool.close)
        async with self.pool.acquire() as con:
            await con.execute(_SCHEMA)
        self.store = await Store.create_task(self.pool, "reporter regression")
        await self.store.add_task_scope("root_domain", "example.test")
        initial = await self.store.add_intent("initial reconnaissance")
        self.fact = await self.store.record_fact(initial, "item endpoint found")
        target = (await self.store.campaign_target())["id"]
        self.exposure = (await self.store.add_exposure(target, "https://example.test/api/item", asset_type="api_route"))["id"]
        self.intent = await self.store.add_intent("validate item authorization", parent_ids=[self.fact],
                                                  exposure_id=self.exposure)
        self.finding = await self.store.report_finding(
            self.intent, "item access control", "original worker detail", "high", "original worker PoC")
        self.evidence = await self.store.record_evidence(
            "GET", "https://example.test/api/item?id=2", 200,
            {"method": "GET", "body": "", "headers": {"Cookie": "session=fixture"}},
            {"status": 200, "body": "another user's recorded item"}, node_id=self.intent)
        await self.store.append_activity(
            "worker", "tool_use", "request item", "full recorded ownership validation output", self.intent)
        self.tools = {t.name: t for t in make_reporter_tools(self.store, self.finding)}

    async def new_pool(self, *_):
        return await asyncpg.create_pool(
            os.environ["DREAM_TEST_PG_DSN"], init=_init_connection, min_size=1, max_size=2,
            server_settings={"search_path": f'"{self.schema}", pg_catalog'})

    async def dismiss_fixture(self, finding_id):
        # These tests exercise reporting of an already dismissed finding, not retesting.
        async with self.pool.acquire() as con:
            await con.execute("UPDATE exploration_nodes SET state='dismissed' WHERE id=$1 AND exploration_id=$2",
                              finding_id, self.store.exp_id)

    async def invoke_cli(self, *args):
        output = io.StringIO()
        with patch.object(cli, "create_pool", side_effect=self.new_pool), \
                patch("sys.argv", ["dream", *map(str, args)]), contextlib.redirect_stdout(output):
            await cli.amain()
        return output.getvalue()

    async def test_finding_context_contains_lineage_exposure_and_intent_evidence(self):
        detail = await self.tools["get_finding_detail"].ainvoke({"finding_id": self.finding})
        self.assertEqual(detail["payload"]["detail"], "original worker detail")
        self.assertEqual(detail["source_intent"]["id"], self.intent)
        self.assertEqual([p["id"] for p in detail["intent_parents"]], [self.fact])
        self.assertEqual((detail["exposure"]["id"], detail["exposure"]["test_status"]), (self.exposure, "exploited"))
        self.assertEqual([e["id"] for e in detail["intent_evidence"]], [self.evidence])
        traces = await self.tools["search_worker_traces"].ainvoke({"query": "item"})
        self.assertEqual(traces[0]["detail"], "full recorded ownership validation output")
        self.assertEqual(traces[0]["node_id"], self.intent)
        # Existing planner/worker search responses stay lightweight.
        self.assertNotIn("detail", (await self.store.search_worker_traces("item"))[0])

    async def test_report_update_preserves_payload_exposure_and_rejects_wrong_nodes(self):
        before = await self.store.node_detail(self.finding)
        saved = await self.tools["update_finding_report"].ainvoke({
            "finding_id": self.finding, "report_markdown": " \n" + MARKDOWN + "\x00 "})
        self.assertEqual(saved, f"report saved for finding #{self.finding}")
        after = await self.store.node_detail(self.finding)
        self.assertEqual(after["payload"], {**before["payload"], "report": MARKDOWN.strip()})
        self.assertEqual(after["state"], before["state"])
        await self.tools["update_finding_report"].ainvoke({"finding_id": self.finding, "report_markdown": MARKDOWN})
        async with self.pool.acquire() as con:
            self.assertEqual(await con.fetchval(
                "SELECT exposure_id FROM exploration_nodes WHERE id=$1", self.finding), self.exposure)
        unbound = {t.name: t for t in make_reporter_tools(self.store)}
        other = await Store.create_task(self.pool, "another task")
        foreign = await other.report_finding(0, "foreign")
        for fid in (foreign, self.intent, 999999999):
            self.assertIn("error", await unbound["get_finding_detail"].ainvoke({"finding_id": fid}))
            self.assertTrue((await unbound["update_finding_report"].ainvoke({
                "finding_id": fid, "report_markdown": MARKDOWN})).startswith("[rejected]"))
        other_finding = await self.store.report_finding(self.intent, "different assignment")
        self.assertIn("error", await self.tools["get_finding_detail"].ainvoke({"finding_id": other_finding}))
        self.assertIn("assigned", await self.tools["update_finding_report"].ainvoke({
            "finding_id": other_finding, "report_markdown": MARKDOWN}))
        for empty in ("", " \n", "\x00"):
            self.assertIn("blank", await self.tools["update_finding_report"].ainvoke({
                "finding_id": self.finding, "report_markdown": empty}))
        await self.dismiss_fixture(other_finding)
        self.assertFalse(await self.store.update_finding_report(other_finding, MARKDOWN))

    async def test_task_wide_proxy_traffic_is_readable_but_other_tasks_are_excluded(self):
        wide = await self.store.record_evidence("GET", "https://example.test/proxy", 200,
                                                {"body": "request"}, {"body": "proxy raw"})
        other = await Store.create_task(self.pool, "other")
        foreign = await other.record_evidence("GET", "https://example.test/foreign", 200, {}, {})
        results = await self.tools["traffic_search"].ainvoke({"query": "example.test"})
        self.assertEqual({e["id"] for e in results}, {self.evidence, wide})
        full = await self.tools["traffic_get"].ainvoke({"evidence_id": wide})
        self.assertEqual(full["response"]["body"], "proxy raw")
        self.assertIn("error", await self.tools["traffic_get"].ainvoke({"evidence_id": foreign}))
        await other.append_activity("worker", "tool_use", "item foreign", "not this task")
        traces = await self.tools["search_worker_traces"].ainvoke({"query": "item"})
        self.assertEqual(len(traces), 1)
        # Historical cross-task edge anomalies must not expose another task's lineage.
        foreign_intent = await other.add_intent("foreign intent")
        orphan = await self.store.report_finding(0, "no source intent")
        async with self.pool.acquire() as con:
            await self.store._add_edge(con, foreign_intent, orphan, "yields")
        context = await self.store.finding_report_context(orphan)
        self.assertIsNone(context["source_intent"])
        self.assertEqual(context["intent_evidence"], [])

    async def test_real_langgraph_saves_report_with_only_the_reporter_tools(self):
        model = script(self.finding, self.evidence)
        with patch("dream.agents.reporter.get_model", return_value=model):
            markdown = await runner.synthesize_finding_report(self.store, self.finding)
        self.assertEqual(markdown, MARKDOWN.strip())
        self.assertEqual(set(model.bound_tools), {
            "get_finding_detail", "update_finding_report", "search_worker_traces", "traffic_search", "traffic_get", "traffic_blob", "get_finding_evidence"})
        tool_messages = [m for m in model.seen_messages if isinstance(m, ToolMessage)]
        self.assertEqual(len(tool_messages), 5)
        self.assertIn("full recorded ownership validation output", str(tool_messages))

    async def test_missing_save_timeout_and_nonconfirmed_do_not_claim_success(self):
        await self.store.update_finding_report(self.finding, "previous report")
        model = ScriptedChatModel(responses=[AIMessage(content="I wrote it (without saving).")])
        with patch("dream.agents.reporter.get_model", return_value=model):
            with self.assertRaisesRegex(RuntimeError, "did not save"):
                await runner.synthesize_finding_report(self.store, self.finding)
        blocked_agent = Mock(ainvoke=AsyncMock(side_effect=lambda *_a, **_k: None))

        async def blocked(*_a, **_k):
            await asyncio.Event().wait()

        blocked_agent.ainvoke.side_effect = blocked
        with patch.object(runner, "build_reporter_agent", return_value=blocked_agent), \
                patch.object(runner, "CONFIG", replace(CONFIG, report_timeout_seconds=0.01)):
            with self.assertRaises(asyncio.TimeoutError):
                await runner.synthesize_finding_report(self.store, self.finding)
        self.assertEqual((await self.store.get_finding(self.finding))["payload"]["report"], "previous report")
        await self.dismiss_fixture(self.finding)
        with self.assertRaisesRegex(ValueError, "confirmed finding"):
            await runner.synthesize_finding_report(self.store, self.finding)

    async def test_cli_synthesis_and_markdown_json_export(self):
        model = script(self.finding, self.evidence)
        with patch("dream.agents.reporter.get_model", return_value=model), \
                patch.object(cli, "_install_command_approver") as approver:
            output = await self.invoke_cli("--report-findings", self.store.exp_id)
        self.assertIn("Saved reports: 1/1", output)
        approver.assert_not_called()
        with tempfile.TemporaryDirectory() as temp:
            md_path, json_path = Path(temp) / "report.md", Path(temp) / "report.json"
            with patch("dream.agents.reporter.get_model", side_effect=AssertionError("export must not call LLM")):
                await self.invoke_cli("--report", self.store.exp_id, "--out", md_path)
                await self.invoke_cli("--report", self.store.exp_id, "--format", "json", "--out", json_path)
            markdown = md_path.read_text(encoding="utf-8")
            self.assertIn(MARKDOWN.strip(), markdown)
            self.assertNotIn("original worker detail", markdown)
            self.assertNotIn("original worker PoC", markdown)
            self.assertIn("**Severity:** high", markdown)
            self.assertIn("**From intent:** validate item authorization", markdown)
            data = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(data["findings"][0]["report"], MARKDOWN.strip())
            self.assertEqual(data["findings"][0]["detail"], "original worker detail")

    async def test_legacy_rendering_empty_cli_and_all_confirmed_findings(self):
        legacy = report.render_markdown(await self.store.report_data())
        self.assertIn("original worker detail", legacy)
        self.assertIn("original worker PoC", legacy)
        empty = await Store.create_task(self.pool, "no findings")
        with patch.object(cli, "synthesize_finding_report") as synthesize:
            self.assertIn("Saved reports: 0/0", await self.invoke_cli("--report-findings", empty.exp_id))
        synthesize.assert_not_called()
        ids = [self.finding]
        for i in range(22):
            ids.append(await self.store.report_finding(self.intent, f"confirmed {i}"))
        dismissed = await self.store.report_finding(self.intent, "dismissed")
        await self.dismiss_fixture(dismissed)
        self.assertEqual(await self.store.confirmed_finding_ids(), ids)

    async def test_cli_continues_after_failure_and_returns_nonzero(self):
        second = await self.store.report_finding(self.intent, "second")
        synthesize = AsyncMock(side_effect=[RuntimeError("offline"), MARKDOWN])
        with patch.object(cli, "synthesize_finding_report", synthesize), \
                self.assertLogs("dream", level="ERROR"), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as exc:
                await self.invoke_cli("--report-findings", self.store.exp_id)
        self.assertEqual(exc.exception.code, 1)
        self.assertEqual([c.args[1] for c in synthesize.await_args_list], [self.finding, second])

    async def test_cli_entrypoints_use_real_pool_in_isolated_schema(self):
        empty = await Store.create_task(self.pool, "empty CLI smoke task")
        parts = urlsplit(os.environ["DREAM_TEST_PG_DSN"])
        query = [p for p in parse_qsl(parts.query) if p[0] != "search_path"]
        query.append(("search_path", f"{self.schema},pg_catalog"))
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "LANGSMITH_TRACING": "false",
               "DREAM_PG_DSN": urlunsplit(parts._replace(query=urlencode(query)))}

        async def command(*args):
            process = await asyncio.create_subprocess_exec(
                sys.executable, "-B", "-m", "dream.main", *map(str, args), env=env,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            try:
                stdout, stderr = await asyncio.wait_for(process.communicate(), 30)
            finally:
                if process.returncode is None:
                    process.kill()
                    await process.wait()
            return process.returncode, stdout.decode("utf-8"), stderr.decode("utf-8")

        code, output, errors = await command("--report-findings", empty.exp_id)
        self.assertEqual(code, 0, errors)
        self.assertIn("Saved reports: 0/0", output)
        code, output, errors = await command("--report", self.store.exp_id, "--format", "json")
        self.assertEqual(code, 0, errors)
        self.assertEqual(json.loads(output)["findings"][0]["detail"], "original worker detail")
        code, output, errors = await command("--report", 999999999)
        self.assertEqual(code, 2)
        self.assertIn("task #999999999 not found", errors)


if __name__ == "__main__":
    unittest.main()
