"""Goal proof, lineage and real agent context against an isolated PostgreSQL schema."""
import asyncio
import json
import os
import tempfile
import unittest
import uuid
from unittest.mock import patch

import asyncpg
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from dream.agents.planner import build_planner_agent
from dream.execution import RunControl, execution_scope
from dream.storage import Store
from dream.storage.db import _SCHEMA, _init_connection
from dream.tools.graph import make_planner_tools, make_worker_graph_tools


class ContextChatModel(BaseChatModel):
    responses: list[AIMessage]

    @property
    def _llm_type(self):
        return "context-contract-test"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        return ChatResult(generations=[ChatGeneration(message=self.responses.pop(0))])


@unittest.skipUnless(os.environ.get("DREAM_TEST_PG_DSN"), "set a dedicated DREAM_TEST_PG_DSN")
class GoalContextPostgresTests(unittest.IsolatedAsyncioTestCase):
    async def test_overview_keeps_description_and_exact_scope_for_planner_and_worker(self):
        description = 'Only HTTP testing against http://127.0.0.1:8890; use the published demo accounts.'
        async with self.pool.acquire() as con:
            await con.execute('UPDATE explorations SET description=$2 WHERE id=$1', self.store.exp_id, description)
        await self.store.add_task_scope('url', 'http://127.0.0.1:8890/')
        other = await Store.create_task(self.pool, 'unrelated task', 'Do not copy this background')
        await other.add_task_scope('url', 'http://127.0.0.1:9999/')
        local = await self.store.graph_overview()
        context = await self.store.context_overview()
        self.assertEqual(local['description'], description)
        self.assertEqual(context['description'], description)
        self.assertEqual(context['scope'], [{'kind':'url','value':'http://127.0.0.1:8890'}])
        self.assertNotIn('9999', json.dumps(context['scope']))
        self.assertEqual(context['coverage'], local['coverage'])

    async def asyncSetUp(self):
        self.schema = "dream_context_test_" + uuid.uuid4().hex
        self.admin = await asyncpg.connect(os.environ["DREAM_TEST_PG_DSN"])
        self.addAsyncCleanup(self.admin.close)
        await self.admin.execute(f'CREATE SCHEMA "{self.schema}"')
        self.addAsyncCleanup(self.admin.execute, f'DROP SCHEMA "{self.schema}" CASCADE')

        async def init(con):
            await _init_connection(con)

        self.pool = await asyncpg.create_pool(
            os.environ["DREAM_TEST_PG_DSN"], init=init, min_size=2, max_size=4,
            server_settings={"search_path": f'"{self.schema}", pg_catalog'})
        self.addAsyncCleanup(self.pool.close)
        async with self.pool.acquire() as con:
            await con.execute(_SCHEMA)
        self.store = await Store.create_task(self.pool, "context contracts")
        self.intent = await self.store.add_intent("original intent")
        self.fact = await self.store.record_fact(self.intent, "observed behavior", evidence="recorded output")
        self.finding = await self.store.report_finding(self.intent, "confirmed issue", poc="recorded PoC")

    async def test_confirmed_fact_and_finding_prove_goal_with_preserved_metadata(self):
        for evidence in (self.fact, self.finding):
            goal = await self.store.add_goal("required outcome", "access-control")
            self.assertTrue(await self.store.prove_goal(goal, evidence, "  matches observed result\x00  "))
            detail = await self.store.node_detail(goal)
            self.assertEqual(detail["state"], "met")
            self.assertEqual(detail["payload"], {
                "text": "required outcome", "vulnclass": "access-control",
                "proof": {"evidence_id": evidence, "reason": "matches observed result"}})
            async with self.pool.acquire() as con:
                self.assertEqual(await con.fetchval(
                    "SELECT src_id FROM exploration_edges WHERE dst_id=$1 AND rel='proves'", goal), evidence)
                self.assertIsNotNone(await con.fetchval(
                    "SELECT completed_at FROM exploration_nodes WHERE id=$1", goal))
            self.assertFalse(await self.store.prove_goal(goal, self.fact, "must not overwrite"))
            self.assertEqual((await self.store.node_detail(goal))["payload"], detail["payload"])

    async def test_invalid_proof_never_changes_goal_or_creates_edges(self):
        goal = await self.store.add_goal("still unmet")
        other = await Store.create_task(self.pool, "foreign task")
        foreign_goal = await other.add_goal("foreign goal")
        foreign_fact = await other.record_fact(0, "foreign evidence")
        dismissed = await self.store.record_fact(self.intent, "dismissed evidence")
        async with self.pool.acquire() as con:
            await con.execute("UPDATE exploration_nodes SET state='dismissed' WHERE id=$1", dismissed)
        invalid = [None, True, "1", 1.0, 0, -1, 2**63, 999999999,
                   self.intent, goal, foreign_fact, dismissed]
        for ev in invalid:
            with self.subTest(evidence=ev), self.assertRaises(ValueError):
                await self.store.prove_goal(goal, ev, "reason")
        for gid in (self.fact, self.intent, foreign_goal, 999999999, True):
            with self.subTest(goal=gid), self.assertRaises(ValueError):
                await self.store.prove_goal(gid, self.fact, "reason")
        for reason in ("", " \n", "\x00", None):
            with self.subTest(reason=reason), self.assertRaises(ValueError):
                await self.store.prove_goal(goal, self.fact, reason)
        detail = await self.store.node_detail(goal)
        self.assertEqual(detail["state"], "open")
        self.assertNotIn("proof", detail["payload"])
        async with self.pool.acquire() as con:
            self.assertEqual(await con.fetchval("SELECT count(*) FROM exploration_edges WHERE rel='proves'"), 0)

    async def test_proof_edge_failure_rolls_back_state_payload_and_timestamps(self):
        goal = await self.store.add_goal("rollback")
        async with self.pool.acquire() as con:
            before = await con.fetchrow("SELECT * FROM exploration_nodes WHERE id=$1", goal)
        with patch.object(self.store, "_add_edge", side_effect=RuntimeError("edge failure")):
            with self.assertRaisesRegex(RuntimeError, "edge failure"):
                await self.store.prove_goal(goal, self.fact, "must roll back")
        async with self.pool.acquire() as con:
            self.assertEqual(await con.fetchrow("SELECT * FROM exploration_nodes WHERE id=$1", goal), before)
            self.assertEqual(await con.fetchval("SELECT count(*) FROM exploration_edges WHERE rel='proves'"), 0)

    async def test_competing_proofs_commit_exactly_one_winner(self):
        goal = await self.store.add_goal("concurrent outcome")
        results = await asyncio.gather(
            self.store.prove_goal(goal, self.fact, "fact proof"),
            self.store.prove_goal(goal, self.finding, "finding proof"))
        self.assertEqual(sorted(results), [False, True])
        proof = (await self.store.node_detail(goal))["payload"]["proof"]
        async with self.pool.acquire() as con:
            edges = await con.fetch("SELECT src_id FROM exploration_edges WHERE dst_id=$1 AND rel='proves'", goal)
        self.assertEqual([r["src_id"] for r in edges], [proof["evidence_id"]])
        self.assertEqual(proof["reason"], "fact proof" if results[0] else "finding proof")

    async def test_finding_parents_and_invalid_parent_rollback(self):
        goal = await self.store.add_goal("parent")
        child = await self.store.add_intent(
            "follow joint evidence", parent_ids=[self.fact, self.finding, self.fact, goal, self.intent])
        detail = await self.store.node_detail(child)
        self.assertEqual(detail["parents"], sorted([self.fact, self.finding, goal, self.intent]))
        async with self.pool.acquire() as con:
            rel = await con.fetchval(
                "SELECT rel FROM exploration_edges WHERE src_id=$1 AND dst_id=$2", self.finding, child)
            self.assertEqual(rel, "derived_from")
        other = await Store.create_task(self.pool, "other")
        foreign = await other.record_fact(0, "foreign")
        hint = await self.store.add_constraint("deny", "no destructive tests")
        for parents in ([self.fact, foreign], [hint], [999999999], [True], ["1"], "bad"):
            async with self.pool.acquire() as con:
                before = await con.fetchval("SELECT count(*) FROM exploration_nodes")
            with self.subTest(parents=parents), self.assertRaises(ValueError):
                await self.store.add_intent("invalid", parent_ids=parents)
            async with self.pool.acquire() as con:
                self.assertEqual(await con.fetchval("SELECT count(*) FROM exploration_nodes"), before)

    async def test_overview_and_detail_supply_lineage_without_cross_task_edges(self):
        await self.store.add_task_scope("url", "https://example.test")
        target = (await self.store.campaign_target())["id"]
        exposure = (await self.store.add_exposure(target, "https://example.test/item", asset_type="endpoint"))["id"]
        child = await self.store.add_intent("follow finding", [self.fact, self.finding], exposure_id=exposure)
        observed = await self.store.record_fact(child, "new observation")
        other = await Store.create_task(self.pool, "other")
        foreign = await other.record_fact(0, "never leak this")
        async with self.pool.acquire() as con:
            # Legacy malformed links must not leak IDs into any task's context.
            await self.store._add_edge(con, foreign, child, "derived_from")
            await self.store._add_edge(con, child, foreign, "yields")
        detail = await self.store.node_detail(child)
        self.assertEqual(detail["parents"], [self.fact, self.finding])
        self.assertEqual(detail["yields"], [observed])
        self.assertEqual(detail["exposure_id"], exposure)
        overview = await self.store.graph_overview()
        intent = next(n for n in overview["open_intents"] if n["id"] == child)
        self.assertEqual(intent["parents"], detail["parents"])
        self.assertEqual(intent["yields"], [observed])
        fact = next(n for n in overview["recent_facts"] if n["id"] == observed)
        self.assertEqual(fact["from_intent"], child)
        self.assertEqual(fact["summary"], "new observation")
        self.assertEqual(fact["confidence"], "observed")
        self.assertIsNone(await self.store.node_detail(foreign))

    async def test_frontier_count_is_not_limited_to_overview_sample(self):
        for i in range(25):
            await self.store.add_intent(f"direction {i}")
        high = await self.store.add_intent("priority direction", priority=10)
        overview = await self.store.graph_overview()
        self.assertEqual(overview["frontier_open"], 27)
        self.assertEqual(len(overview["open_intents"]), 20)
        self.assertEqual(overview["open_intents"][0]["id"], high)

    async def test_trace_pages_and_selected_full_details_are_lossless(self):
        full = "recorded-output-" * 5000
        for i in range(55):
            await self.store.append_activity("worker", "tool_use", f"step {i}",
                                             full if i == 54 else f"output {i}", self.intent)
        ids, cursor = [], 0
        while True:
            page = await self.store.get_worker_trace(self.intent, after_id=cursor, limit=20)
            self.assertTrue(all("detail" not in step for step in page["steps"]))
            ids.extend(step["id"] for step in page["steps"])
            if not page["has_more"]:
                break
            cursor = page["next_after_id"]
        self.assertEqual(len(ids), 55)
        self.assertEqual(ids, sorted(set(ids)))
        detail = await self.store.get_worker_trace(self.intent, step_ids=[ids[-1], ids[0], ids[-1]])
        self.assertEqual([s["id"] for s in detail["steps"]], [ids[-1], ids[0]])
        self.assertEqual(detail["steps"][0]["detail"], full)
        worker = {t.name: t for t in make_worker_graph_tools(self.store, self.intent, "worker")}
        self.assertEqual((await worker["get_worker_trace"].ainvoke({
            "intent_id": self.intent, "step_ids": [ids[-1]]}))["steps"][0]["detail"], full)

    async def test_trace_lookup_is_literal_and_checks_task_intent_and_step(self):
        literal = r"/api/a.b?value=50%_\tail"
        await self.store.append_activity("worker", "tool_use", "match", literal, self.intent)
        await self.store.append_activity("worker", "tool_use", "noise", "/api/axb?value=50000ztail", self.intent)
        async with self.pool.acquire() as con:
            good_id = await con.fetchval("SELECT min(id) FROM activity")
        self.assertEqual(len((await self.store.get_worker_trace(self.intent, query=literal))["steps"]), 1)
        self.assertEqual([s["id"] for s in await self.store.search_worker_traces(literal)], [good_id])
        second = await self.store.add_intent("second")
        other = await Store.create_task(self.pool, "foreign task")
        foreign = await other.add_intent("foreign intent")
        for store, iid in ((self.store, second), (other, foreign)):
            await store.append_activity("other", "result", "not visible here", "private", iid)
        async with self.pool.acquire() as con:
            foreign_steps = [r["id"] for r in await con.fetch("SELECT id FROM activity WHERE node_id<>$1", self.intent)]
        for iid in (self.fact, foreign, 999999999):
            with self.assertRaises(ValueError):
                await self.store.get_worker_trace(iid)
        for args in ({"step_ids": foreign_steps}, {"step_ids": [999999999]},
                     {"step_ids": [good_id], "query": "match"}, {"after_id": -1},
                     {"limit": 0}, {"step_ids": [True]}, {"step_ids": list(range(1, 7))}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                await self.store.get_worker_trace(self.intent, **args)

    async def test_latest_saved_output_and_empty_trace_are_explicit(self):
        self.assertIsNone((await self.store.get_worker_output(self.intent))["activity_id"])
        self.assertEqual((await self.store.get_worker_trace(self.intent))["steps"], [])
        await self.store.append_activity("worker", "text", "initial", "text detail", self.intent)
        self.assertEqual((await self.store.get_worker_output(self.intent))["final_text"], "text detail")
        await self.store.append_activity("worker", "result", "first result", "first", self.intent)
        await self.store.append_activity("worker", "result", "second result", "second", self.intent)
        await self.store.append_activity("worker", "text", "later text", "later", self.intent)
        self.assertEqual((await self.store.get_worker_output(self.intent))["final_text"], "second")
        for iid in (self.fact, 999999999):
            with self.assertRaises(ValueError):
                await self.store.get_worker_output(iid)

    async def test_real_planner_reads_saved_context_then_commits_proof(self):
        goal = await self.store.add_goal("demonstrated outcome")
        await self.store.append_activity("worker", "result", "saved observation", "recorded evidence", self.intent)
        calls = [("node_detail", {"node_id": self.fact}),
                 ("get_worker_output", {"intent_id": self.intent}),
                 ("get_worker_trace", {"intent_id": self.intent}),
                 ("prove_goal", {"goal_id": goal, "evidence_id": self.fact,
                                 "reason": "matches recorded observation"})]
        model = ContextChatModel(responses=[AIMessage(content="", tool_calls=[{
            "name": name, "args": args, "id": f"ctx-{i}"}]) for i, (name, args) in enumerate(calls)]
            + [AIMessage(content="Goal proved from stored evidence.")])
        with tempfile.TemporaryDirectory() as workdir, patch("dream.agents.planner.get_model", return_value=model):
            agent = build_planner_agent(self.store, "Use stored evidence only.", workdir)
            result = await agent.ainvoke({"messages": [HumanMessage("Review the recorded outcome.")]},
                                        config={"recursion_limit": 20})
        responses = {m.name: m.content for m in result["messages"] if isinstance(m, ToolMessage)}
        self.assertEqual(json.loads(responses["node_detail"])["from_intent"], self.intent)
        self.assertEqual(json.loads(responses["get_worker_output"])["final_text"], "recorded evidence")
        self.assertEqual(responses["prove_goal"], f"goal #{goal} marked met")
        self.assertEqual((await self.store.node_detail(goal))["payload"]["proof"]["evidence_id"], self.fact)

    async def test_wrapup_refuses_dispatch_and_claim_but_keeps_saved_results(self):
        with execution_scope(RunControl(wrapping_up=True)):
            with self.assertRaisesRegex(ValueError, "budget ended"):
                await self.store.add_intent("must not dispatch")
            self.assertIsNone(await self.store.claim_next("must not claim"))
            fact = await self.store.record_fact(self.intent, "saved during wrap-up")
        self.assertEqual((await self.store.node_detail(fact))["payload"]["summary"], "saved during wrap-up")

    async def test_budget_expiring_during_intent_writes_rolls_back_node_and_edges(self):
        control = RunControl()
        original = self.store._add_edge

        async def expires(con, src, dst, rel):
            await original(con, src, dst, rel)
            control.wrapping_up = True

        async with self.pool.acquire() as con:
            nodes = await con.fetchval("SELECT count(*) FROM exploration_nodes")
            edges = await con.fetchval("SELECT count(*) FROM exploration_edges")
        with execution_scope(control), patch.object(self.store, "_add_edge", side_effect=expires):
            with self.assertRaisesRegex(ValueError, "budget ended"):
                await self.store.add_intent("expires before commit", parent_ids=[self.fact])
        async with self.pool.acquire() as con:
            self.assertEqual(await con.fetchval("SELECT count(*) FROM exploration_nodes"), nodes)
            self.assertEqual(await con.fetchval("SELECT count(*) FROM exploration_edges"), edges)


if __name__ == "__main__":
    unittest.main()
