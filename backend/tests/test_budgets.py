"""Zero means unlimited across registry/runtime, while finite limits still work."""
import asyncio
from dataclasses import replace
import sys
import unittest
from unittest.mock import AsyncMock

from pydantic import ValidationError

from dream.budgets import recursion_limit
from dream.config import CONFIG
from dream.registry import AgentConfig
from dream.agent_runtime import RuntimeAgent


class BudgetValidationTests(unittest.TestCase):
    def test_zero_is_valid_but_negative_or_nonfinite_limits_are_not(self):
        replace(CONFIG, deadline_seconds=0, planner_timeout_seconds=0, run_timeout_seconds=0, max_turns=0)
        self.assertEqual(AgentConfig(name='Worker').run_seconds, 0)
        AgentConfig(name='Planner', run_seconds=0, max_turns=0)
        for name in ('deadline_seconds', 'planner_timeout_seconds', 'run_timeout_seconds'):
            for value in (-1, float('nan'), float('inf')):
                with self.assertRaises(ValueError):
                    replace(CONFIG, **{name: value})
        for name in ('run_seconds', 'max_turns'):
            for value in (-1, True):
                with self.assertRaises(ValidationError):
                    AgentConfig(name='Planner', **{name: value})
        with self.assertRaises(ValueError):
            replace(CONFIG, settle_timeout_seconds=0)

    def test_unlimited_does_not_remove_another_explicit_step_limit(self):
        self.assertEqual(recursion_limit(0, 0), sys.maxsize)
        self.assertEqual(recursion_limit(0, 32), 32)
        self.assertEqual(recursion_limit(80, 0), 80)
        self.assertEqual(recursion_limit(80, 32), 32)


class RuntimeBudgetTests(unittest.IsolatedAsyncioTestCase):
    async def test_unlimited_registry_run_executes_instead_of_instant_timeout(self):
        agent = RuntimeAgent.__new__(RuntimeAgent)
        agent.browser_context = None
        agent.settings = AsyncMock(return_value={'run_seconds': 0, 'max_turns': 0})
        graph = AsyncMock()
        graph.ainvoke.return_value = {'messages': ['finished']}
        agent._graph = AsyncMock(return_value=graph)
        result = await agent.ainvoke({'messages': []}, {'recursion_limit': 0})
        self.assertEqual(result, {'messages': ['finished']})
        self.assertEqual(graph.ainvoke.call_args.kwargs['config']['recursion_limit'], sys.maxsize)

    async def test_finite_registry_timeout_still_cancels_an_inflight_run(self):
        agent = RuntimeAgent.__new__(RuntimeAgent)
        agent.browser_context = None
        agent.settings = AsyncMock(return_value={'run_seconds': 0.03, 'max_turns': 20})
        cancelled = asyncio.Event()
        async def hang(*args, **kwargs):
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()
        graph = AsyncMock()
        graph.ainvoke.side_effect = hang
        agent._graph = AsyncMock(return_value=graph)
        with self.assertRaises(TimeoutError):
            await agent.ainvoke({'messages': []})
        self.assertTrue(cancelled.is_set())
