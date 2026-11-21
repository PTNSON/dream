"""Exercise real StructuredTool schemas and invocation without an LLM or DB."""
import unittest
from unittest.mock import AsyncMock, Mock

from pydantic import ValidationError

from dream.storage import Store
from dream.tools.graph import make_planner_tools, make_worker_graph_tools


class WorkerGraphToolTests(unittest.IsolatedAsyncioTestCase):
    async def test_optional_assets_forwarded_and_existing_calls_remain_valid(self):
        store = Mock(spec=Store)
        store.record_fact = AsyncMock(return_value=41)
        store.report_finding = AsyncMock(return_value=42)
        store.append_activity = AsyncMock()
        on_finding = Mock()
        tools = {t.name: t for t in make_worker_graph_tools(store, 10, "worker", on_finding)}
        self.assertIn("node_detail", tools)
        self.assertIn("list_findings", tools)
        self.assertNotIn("list_untested_assets", tools)
        for name, args, defaults in (
            ("record_fact", {"summary": "fact"}, (10, "fact", "", "observed", "")),
            ("report_finding", {"title": "issue"}, (10, "issue", "", "", "")),
        ):
            tool = tools[name]
            schema = tool.args_schema.model_json_schema()
            self.assertIn("asset_ids", schema["properties"])
            self.assertNotIn("asset_ids", schema.get("required", []))
            for kwargs in ({}, {"asset_ids": None}, {"asset_ids": []}, {"asset_ids": [7, 7, 8]}):
                with self.subTest(name=name, kwargs=kwargs):
                    result = await tool.ainvoke({**args, **kwargs})
                    self.assertIn("#4", result)
                    refs = {'traffic_refs': None, 'trace_refs': None} if name == 'report_finding' else {}
                    getattr(store, name).assert_awaited_with(*defaults, asset_ids=kwargs.get("asset_ids"), **refs)
        self.assertEqual(store.append_activity.await_count, 8)
        self.assertEqual(on_finding.call_count, 4)

    async def test_validation_errors_are_actionable_without_activity_or_wakeup(self):
        store = Mock(spec=Store)
        store.record_fact = AsyncMock(side_effect=ValueError("asset_ids not in this task: [99]"))
        store.report_finding = AsyncMock(side_effect=ValueError("asset_ids not in this task: [99]"))
        store.append_activity = AsyncMock()
        on_finding = Mock()
        tools = {t.name: t for t in make_worker_graph_tools(store, 10, "worker", on_finding)}
        for name, args in (("record_fact", {"summary": "fact"}), ("report_finding", {"title": "issue"})):
            result = await tools[name].ainvoke({**args, "asset_ids": [99]})
            self.assertEqual(result, "[rejected] asset_ids not in this task: [99]")
        store.append_activity.assert_not_awaited()
        on_finding.assert_not_called()

    async def test_asset_ids_schema_rejects_coercion_to_a_different_asset(self):
        store = Mock(spec=Store)
        store.record_fact = AsyncMock()
        store.report_finding = AsyncMock()
        store.append_activity = AsyncMock()
        tools = {t.name: t for t in make_worker_graph_tools(store, 10, "worker")}
        for name, args in (("record_fact", {"summary": "fact"}), ("report_finding", {"title": "issue"})):
            for ids in ([True], [1.0], ["1"], [None], "1"):
                with self.subTest(name=name, ids=ids):
                    with self.assertRaisesRegex(ValidationError, "asset_ids"):
                        await tools[name].ainvoke({**args, "asset_ids": ids})
        store.record_fact.assert_not_awaited()
        store.report_finding.assert_not_awaited()
        store.append_activity.assert_not_awaited()


class PlannerContextToolTests(unittest.IsolatedAsyncioTestCase):
    async def test_proof_requires_strict_evidence_id_and_forwards_store_rejections(self):
        store = Mock(spec=Store)
        store.prove_goal = AsyncMock(return_value=True)
        tool = next(t for t in make_planner_tools(store) if t.name == "prove_goal")
        self.assertEqual(set(tool.args_schema.model_json_schema()["required"]),
                         {"goal_id", "evidence_id", "reason"})
        for bad in (None, True, "12", 12.0):
            with self.assertRaises(ValidationError):
                await tool.ainvoke({"goal_id": 1, "evidence_id": bad, "reason": "proof"})
        with self.assertRaises(ValidationError):
            await tool.ainvoke({"goal_id": 1, "reason": "proof"})
        store.prove_goal.assert_not_awaited()
        self.assertEqual(await tool.ainvoke({"goal_id": 1, "evidence_id": 12, "reason": "proof"}),
                         "goal #1 marked met")
        store.prove_goal.assert_awaited_once_with(1, 12, "proof")
        store.prove_goal.side_effect = ValueError("confirmed evidence required")
        self.assertEqual(await tool.ainvoke({"goal_id": 1, "evidence_id": 12, "reason": "proof"}),
                         "[rejected] confirmed evidence required")

    async def test_task_bound_lookup_and_trace_tools_are_wired(self):
        store = Mock(spec=Store)
        store.get_worker_trace = AsyncMock(return_value={"steps": []})
        store.get_worker_output = AsyncMock(return_value={"final_text": "saved"})
        store.node_detail = AsyncMock(return_value={"id": 7, "parents": [3]})
        store.list_findings = AsyncMock(return_value=[])
        store.list_assets = AsyncMock(return_value=[])
        store.list_untested_assets = AsyncMock(return_value={"assets": [], "total": 0})
        for factory in (lambda: make_planner_tools(store),
                        lambda: make_worker_graph_tools(store, 10, "worker")):
            tools = {t.name: t for t in factory()}
            for name, args in (("node_detail", {"node_id": 7}),
                               ("list_findings", {}), ("list_assets", {}),
                               ("get_worker_trace", {"intent_id": 7, "step_ids": [41]})):
                await tools[name].ainvoke(args)
            store.get_worker_trace.assert_awaited_with(7, 0, 20, "", [41])
            store.node_detail.assert_awaited_with(7)
        tools = {t.name: t for t in make_planner_tools(store)}
        self.assertEqual((await tools["list_untested_assets"].ainvoke({"page": 1, "page_size": 10}))["total"], 0)
        self.assertEqual(await tools["get_worker_output"].ainvoke({"intent_id": 7}),
                         {"final_text": "saved"})
        store.get_worker_trace.side_effect = ValueError("wrong task")
        self.assertEqual(await tools["get_worker_trace"].ainvoke({"intent_id": 7}),
                         {"error": "wrong task"})


if __name__ == "__main__":
    unittest.main()
