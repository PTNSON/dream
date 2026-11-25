"""Context-size levers (ScopeWeaver parity): overview text budget + universal tool valve.

Pure helper/valve tests need no DB. The overview integration test uses an isolated
PostgreSQL schema when DREAM_TEST_PG_DSN is set (the Compose verify service).
"""
import json
import os
import tempfile
import unittest
import uuid
from dataclasses import replace
from unittest.mock import patch

from langchain_core.tools import StructuredTool

from dream.config import CONFIG
from dream.storage.exploration import _TextBudget, _slim_payload
from dream.tools import harden


class BudgetHelperTests(unittest.TestCase):
    def test_long_fields_capped_summary_gets_larger_cap(self):
        budget = _TextBudget(100000)
        payload = {"summary": "s" * 2000, "evidence": "e" * 2000, "detail": "d" * 2000,
                   "confidence": "observed", "asset_ids": [1, 2, 3]}
        slim = _slim_payload(payload, budget)
        self.assertEqual(len(slim["summary"]), 801)      # 800 cap + ellipsis
        self.assertEqual(len(slim["evidence"]), 401)     # 400 cap + ellipsis
        self.assertEqual(len(slim["detail"]), 401)
        self.assertEqual(slim["confidence"], "observed")  # short, untouched
        self.assertEqual(slim["asset_ids"], [1, 2, 3])    # non-string preserved
        self.assertTrue(budget.truncated)

    def test_total_budget_exhausts_and_flags(self):
        budget = _TextBudget(500)
        a = _slim_payload({"evidence": "a" * 400}, budget)   # takes 400
        b = _slim_payload({"evidence": "b" * 400}, budget)   # only 100 left
        self.assertEqual(len(a["evidence"]), 400)
        self.assertEqual(len(b["evidence"]), 101)            # 100 + ellipsis
        self.assertTrue(budget.truncated)

    def test_short_payload_not_truncated(self):
        budget = _TextBudget(48000)
        slim = _slim_payload({"summary": "short", "asset_ids": [7]}, budget)
        self.assertEqual(slim["summary"], "short")
        self.assertFalse(budget.truncated)

    def test_non_dict_payload_passthrough(self):
        budget = _TextBudget(100)
        self.assertIsNone(_slim_payload(None, budget))


class ValveTests(unittest.IsolatedAsyncioTestCase):
    def _limit(self, n):
        return patch("dream.tools._harden.CONFIG", replace(CONFIG, tool_output_chars=n))

    async def test_small_result_keeps_type(self):
        async def small():
            """Small result."""
            return {"ok": True, "n": 5}
        tool = harden([StructuredTool.from_function(coroutine=small, name="small")])[0]
        with self._limit(100):
            self.assertEqual(await tool.ainvoke({}), {"ok": True, "n": 5})

    async def test_large_string_spilled_full_to_workdir(self):
        big = "x" * 50000
        async def dump():
            """Large output."""
            return big
        with tempfile.TemporaryDirectory() as wd:
            tool = harden([StructuredTool.from_function(coroutine=dump, name="dump")], workdir=wd)[0]
            with self._limit(100):
                out = await tool.ainvoke({})
            self.assertIn("Read", out)
            self.assertLess(len(out), 31000)  # _HEAD=30000 head slice + pointer; proves truncation from 50000
            files = os.listdir(os.path.join(wd, "cmd-output"))
            self.assertEqual(len(files), 1)
            with open(os.path.join(wd, "cmd-output", files[0]), encoding="utf-8") as fh:
                self.assertEqual(fh.read(), big)

    async def test_large_dict_spilled_and_recoverable(self):
        async def dump():
            """Large dict."""
            return {"evidence": "y" * 50000, "id": 9}
        with tempfile.TemporaryDirectory() as wd:
            tool = harden([StructuredTool.from_function(coroutine=dump, name="node_detail")], workdir=wd)[0]
            with self._limit(100):
                out = await tool.ainvoke({})
            self.assertIsInstance(out, str)
            self.assertIn("Read", out)
            files = os.listdir(os.path.join(wd, "cmd-output"))
            with open(os.path.join(wd, "cmd-output", files[0]), encoding="utf-8") as fh:
                recovered = json.load(fh)
            self.assertEqual(len(recovered["evidence"]), 50000)
            self.assertEqual(recovered["id"], 9)

    async def test_no_workdir_head_tail_cut(self):
        async def dump():
            """Large string, no workdir."""
            return "z" * 50000
        tool = harden([StructuredTool.from_function(coroutine=dump, name="dump")])[0]
        with self._limit(100):
            out = await tool.ainvoke({})
        self.assertIn("truncated", out)
        self.assertLess(len(out), 250)
        self.assertTrue(out.startswith("z"))
        self.assertTrue(out.endswith("z"))

    async def test_sync_tool_is_bounded_too(self):
        def dump():
            """Large sync output."""
            return "w" * 50000
        with tempfile.TemporaryDirectory() as wd:
            tool = harden([StructuredTool.from_function(func=dump, name="dump")], workdir=wd)[0]
            with self._limit(100):
                out = tool.invoke({})
            self.assertIn("Read", out)
            self.assertLess(len(out), 31000)  # _HEAD=30000 head slice + pointer; proves truncation from 50000

    async def test_zero_limit_disables_valve(self):
        big = "q" * 50000
        async def dump():
            """Large output."""
            return big
        tool = harden([StructuredTool.from_function(coroutine=dump, name="dump")])[0]
        with self._limit(0):
            self.assertEqual(await tool.ainvoke({}), big)


@unittest.skipUnless(os.environ.get("DREAM_TEST_PG_DSN"), "set a dedicated DREAM_TEST_PG_DSN")
class OverviewBudgetDBTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import asyncpg
        from dream.storage import Store
        from dream.storage.db import _SCHEMA, _init_connection
        self.schema = "dream_budget_test_" + uuid.uuid4().hex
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
        self.store = await Store.create_task(self.pool, "overview budget")

    async def test_overview_caps_evidence_but_node_detail_returns_full(self):
        intent = await self.store.add_intent("probe")
        huge = "E" * 60000
        fact = await self.store.record_fact(intent, "a conclusion", evidence=huge)
        ov = await self.store.graph_overview()
        row = next(f for f in ov["recent_facts"] if f["id"] == fact)
        self.assertLessEqual(len(row["payload"]["evidence"]), 401)
        self.assertEqual(row["summary"], "a conclusion")
        self.assertTrue(ov["overview_truncated"])
        # Full content remains available on demand.
        detail = await self.store.node_detail(fact)
        self.assertEqual(len(detail["payload"]["evidence"]), 60000)

    async def test_small_overview_not_truncated(self):
        intent = await self.store.add_intent("probe")
        await self.store.record_fact(intent, "short conclusion", evidence="small")
        ov = await self.store.graph_overview()
        self.assertFalse(ov["overview_truncated"])
        # Engine-facing fields are preserved.
        self.assertIn("counts", ov)
        self.assertIn("frontier_open", ov)
        self.assertIn("running_intents", ov)


if __name__ == "__main__":
    unittest.main()