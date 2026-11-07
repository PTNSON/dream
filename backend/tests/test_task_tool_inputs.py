"""Regressions from the live local smoke: no silently dropped Goals/todo fields."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from unittest.mock import patch
from pydantic import ValidationError
from dream.tools.goals import make_goals_tools
from dream.tools.graph import make_planner_tools


class TaskToolInputTests(unittest.IsolatedAsyncioTestCase):
    def store(self):
        return SimpleNamespace(pool=None, exp_id=1, add_goal=AsyncMock(), add_constraint=AsyncMock(), write_todos=AsyncMock())

    async def test_live_goal_alias_is_saved_and_schema_advertises_text(self):
        store = self.store()
        tool = {t.name: t for t in make_goals_tools(store)}['set_goals']
        self.assertIn('text', tool.get_input_schema().model_json_schema()['$defs']['GoalInput']['required'])
        result = await tool.ainvoke({'goals':[{'goal':'Verify http://127.0.0.1:8890 access', 'vulnclass':'idor'}]})
        self.assertEqual(result, '1 goal(s) registered')
        store.add_goal.assert_awaited_once_with('Verify http://127.0.0.1:8890 access', 'idor')

    async def test_live_constraint_aliases_keep_the_boundary(self):
        store = self.store()
        tool = {t.name: t for t in make_goals_tools(store)}['set_constraints']
        await tool.ainvoke({'constraints':[{'type':'deny','value':'Do not modify local data','description':'Explicit user instruction'}]})
        store.add_constraint.assert_awaited_once_with('deny','Do not modify local data','Explicit user instruction')

    async def test_invalid_batch_is_rejected_before_any_partial_write(self):
        store = self.store(); tools={t.name:t for t in make_goals_tools(store)}
        with self.assertRaises(ValidationError):
            await tools['set_goals'].ainvoke({'goals':[{'text':'valid'},{'text':'  '}]})
        store.add_goal.assert_not_awaited()
        with self.assertRaises(ValidationError):
            await tools['set_constraints'].ainvoke({'constraints':[{'type':'ignore','text':'bad'}]})
        store.add_constraint.assert_not_awaited()

    async def test_todo_items_are_typed_and_unknown_fields_are_not_ignored(self):
        store = self.store(); tool={t.name:t for t in make_planner_tools(store)}['todo_write']
        await tool.ainvoke({'items':[{'step':'Verify control response','status':'pending'}]})
        store.write_todos.assert_awaited_once_with([{'content':'Verify control response','status':'pending'}])
        with self.assertRaises(ValidationError):
            await tool.ainvoke({'items':[{'content':'test','intent':'dispatched'}]})

    async def test_mainagent_directives_receive_canonical_validated_inputs(self):
        from dream.tools.mainagent import make_mainagent_tools
        directives = SimpleNamespace(goals=AsyncMock(return_value={}), constraints=AsyncMock(return_value={}))
        with patch('dream.tools.mainagent.TaskDirectives', return_value=directives):
            tools = {tool.name:tool for tool in make_mainagent_tools(self.store())}
            await tools['set_goals'].ainvoke({'goals':[{'goal':'Verify access'}]})
            await tools['set_constraints'].ainvoke({'constraints':[{'value':'HTTP only','type':'allow'}]})
        directives.goals.assert_awaited_once_with([{'text':'Verify access','vulnclass':''}])
        directives.constraints.assert_awaited_once_with([{'type':'allow','text':'HTTP only','reason':''}])
