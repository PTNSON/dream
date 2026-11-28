"""Exercise real StructuredTool schemas and invocation without an LLM or DB."""
import unittest
from unittest.mock import AsyncMock, Mock

from pydantic import ValidationError

from dream.storage import Store
from dream.tools.graph import make_planner_tools, make_worker_graph_tools


class WorkerGraphToolTests(unittest.IsolatedAsyncioTestCase):
    async def test_results_are_forwarded_without_asset_parameters(self):
        store = Mock(spec=Store)
        store.record_fact = AsyncMock(return_value=41)
        store.report_finding = AsyncMock(return_value=42)
        store.append_activity = AsyncMock()
        on_finding = Mock()
        tools = {t.name: t for t in make_worker_graph_tools(store, 10, "worker", on_finding)}
        for gone in ("insert_asset", "list_assets", "list_untested_assets"):
            self.assertNotIn(gone, tools)
        self.assertIn("register_surface_exposure", tools)
        for name in ("record_fact", "report_finding"):
            self.assertNotIn("asset_ids", tools[name].args_schema.model_json_schema()["properties"])
        self.assertIn("#41", await tools["record_fact"].ainvoke({"summary": "fact"}))
        store.record_fact.assert_awaited_with(10, "fact", "", "observed", "")
        self.assertIn("#42", await tools["report_finding"].ainvoke({"title": "issue"}))
        store.report_finding.assert_awaited_with(10, "issue", "", "", "", "", traffic_refs=None, trace_refs=None)
        self.assertEqual(store.append_activity.await_count, 2)
        on_finding.assert_called_once_with("issue")

    async def test_validation_errors_are_actionable_without_activity_or_wakeup(self):
        store = Mock(spec=Store)
        store.record_fact = AsyncMock(side_effect=ValueError("intent_id 99 is not an intent in this task"))
        store.report_finding = AsyncMock(side_effect=ValueError("intent_id 99 is not an intent in this task"))
        store.append_activity = AsyncMock()
        on_finding = Mock()
        tools = {t.name: t for t in make_worker_graph_tools(store, 10, "worker", on_finding)}
        for name, args in (("record_fact", {"summary": "fact"}), ("report_finding", {"title": "issue"})):
            result = await tools[name].ainvoke(args)
            self.assertEqual(result, "[rejected] intent_id 99 is not an intent in this task")
        store.append_activity.assert_not_awaited()
        on_finding.assert_not_called()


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
        store.list_exposures = AsyncMock(return_value=[])
        for factory in (lambda: make_planner_tools(store),
                        lambda: make_worker_graph_tools(store, 10, "worker")):
            tools = {t.name: t for t in factory()}
            for name, args in (("node_detail", {"node_id": 7}),
                               ("list_findings", {}),
                               ("get_worker_trace", {"intent_id": 7, "step_ids": [41]})):
                await tools[name].ainvoke(args)
            store.get_worker_trace.assert_awaited_with(7, 0, 20, "", [41])
            store.node_detail.assert_awaited_with(7)
        tools = {t.name: t for t in make_planner_tools(store)}
        self.assertEqual(await tools["list_attack_surface"].ainvoke({"min_score": 70}), [])
        store.list_exposures.assert_awaited_once_with(test_status="untested", min_score=70, tech=None, limit=20)
        self.assertEqual(await tools["get_worker_output"].ainvoke({"intent_id": 7}),
                         {"final_text": "saved"})
        store.get_worker_trace.side_effect = ValueError("wrong task")
        self.assertEqual(await tools["get_worker_trace"].ainvoke({"intent_id": 7}),
                         {"error": "wrong task"})


if __name__ == "__main__":
    unittest.main()
