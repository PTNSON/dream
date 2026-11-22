"""Tests for skill/MCP gating and per-request lazy tool binding (no Postgres needed).

Covers: (a) matching skill frontmatter mcps against server key OR display name,
(b) deriving locked MCP tool names from locked server keys, and (c) the dynamic
model callable binding only unlocked tool schemas per request in langgraph.
"""
import asyncio
import unittest

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import StructuredTool
from langgraph.prebuilt import ToolNode, create_react_agent

from dream import agent_runtime
from dream.skillkit import Skill


class GatedServerKeysTests(unittest.TestCase):
    def setUp(self):
        self.servers = [
            {'key': 'browser', 'name': 'Playwright browser'},
            {'key': 'discovery', 'name': 'Pentest Discovery'},
        ]
        self.skills = [
            Skill(name='playwright-cli', description='d', directory='/x', body='',
                  mcps=('Playwright browser',)),
            Skill(name='web-discovery', description='d', directory='/x', body='',
                  mcps=('discovery',)),
        ]

    def test_matches_key_or_display_name(self):
        self.assertEqual(
            agent_runtime.gated_server_keys(self.servers, {'playwright-cli'}, self.skills),
            {'browser'})
        self.assertEqual(
            agent_runtime.gated_server_keys(self.servers, {'web-discovery'}, self.skills),
            {'discovery'})
        self.assertEqual(
            agent_runtime.gated_server_keys(
                self.servers, {'playwright-cli', 'web-discovery'}, self.skills),
            {'browser', 'discovery'})

    def test_unknown_skill_gates_nothing(self):
        self.assertEqual(
            agent_runtime.gated_server_keys(self.servers, {'nope'}, self.skills), set())


class _Named:
    def __init__(self, name):
        self.name = name


class LockedMcpNamesTests(unittest.TestCase):
    def test_prefix_match_per_server(self):
        tools = [_Named('mcp__browser__navigate'), _Named('mcp__browser__click'),
                 _Named('mcp__discovery__ffuf_scan'), _Named('record_fact')]
        self.assertEqual(agent_runtime.locked_mcp_names(tools, {'browser'}),
                         {'mcp__browser__navigate', 'mcp__browser__click'})
        self.assertEqual(agent_runtime.locked_mcp_names(tools, set()), set())
        self.assertEqual(agent_runtime.locked_mcp_names(tools, {'browser', 'discovery'}),
                         {'mcp__browser__navigate', 'mcp__browser__click',
                          'mcp__discovery__ffuf_scan'})
        self.assertEqual(agent_runtime.locked_mcp_names(tools, {'scan'}), set())


class HistorySkillCallsTests(unittest.TestCase):
    def test_replays_skill_calls_from_resume_input(self):
        history = [
            {'type': 'human', 'content': 'hi'},
            {'type': 'ai', 'tool_calls': [
                {'name': 'skill', 'args': {'name': 'web-recon'}, 'id': '1', 'type': 'tool_call'},
                {'name': 'Bash', 'args': {'command': 'ls'}, 'id': '2', 'type': 'tool_call'}]},
            {'type': 'ai', 'tool_calls': [
                {'name': 'skill', 'args': {'name': 'web-scan'}, 'id': '3', 'type': 'tool_call'}]},
        ]
        self.assertEqual(list(agent_runtime._history_skill_calls({'messages': history})),
                         ['web-recon', 'web-scan'])

    def test_ignores_non_skill_calls_and_missing_args(self):
        history = [{'type': 'ai', 'tool_calls': [
            {'name': 'skill', 'args': {}, 'id': '1', 'type': 'tool_call'},
            {'name': 'skill', 'args': {'name': ''}, 'id': '2', 'type': 'tool_call'},
            {'name': 'skill', 'args': {'name': 'x'}, 'id': '3', 'type': 'tool_call'}]}]
        self.assertEqual(list(agent_runtime._history_skill_calls({'messages': history})), ['x'])

    def test_no_inputs(self):
        self.assertEqual(list(agent_runtime._history_skill_calls(None)), [])
        self.assertEqual(list(agent_runtime._history_skill_calls({})), [])


class RecordingModel(BaseChatModel):
    """Records the tool names bound on each resolution."""
    bound: list = []

    @property
    def _llm_type(self):
        return 'recording'

    def bind_tools(self, tools, **kwargs):
        self.bound = [t.name for t in tools]
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content='done'))])

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content='done'))])


class DynamicBindTests(unittest.TestCase):
    def test_bind_tracks_unlock_per_call(self):
        def probe_fn(x: str) -> str:
            """Probe something."""
            return 'ok'

        def navigate_fn() -> str:
            """Navigate a page."""
            return 'ok'

        probe = StructuredTool.from_function(probe_fn, name='probe')
        browser_tool = StructuredTool.from_function(navigate_fn, name='mcp__browser__navigate')
        rec = RecordingModel()
        unlocked = {'browser'}

        async def resolve(state, runtime):
            locked = agent_runtime.locked_mcp_names([probe, browser_tool], unlocked)
            return rec.bind_tools([t for t in (probe, browser_tool) if t.name not in locked])

        graph = create_react_agent(resolve, ToolNode([probe, browser_tool]), prompt='sys')
        asyncio.run(graph.ainvoke({'messages': [HumanMessage('hi')]}))
        self.assertEqual(rec.bound, ['probe'])
        unlocked.clear()
        asyncio.run(graph.ainvoke({'messages': [HumanMessage('hi')]}))
        self.assertEqual(rec.bound, ['probe', 'mcp__browser__navigate'])


if __name__ == '__main__':
    unittest.main()
