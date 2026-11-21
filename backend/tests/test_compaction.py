"""Regression tests for Weaver-style summarization compaction (no Postgres needed).

Covers the bug where the old trim returned an empty list and langgraph silently fell
back to the full untrimmed history: compaction must now bound the model input, never
return empty, keep a valid chat history, and summarize (not discard) the older prefix.
"""
import unittest
from unittest.mock import patch

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import StructuredTool
from langgraph.checkpoint.memory import MemorySaver
from langgraph.prebuilt import create_react_agent
from pydantic import Field

from dream.agents import _shared
from dream.agents._shared import _compact, _count_tokens, _sanitize, make_pre_model_hook
from dream.message_history import complete_invalid_tool_calls


class RecordingModel(BaseChatModel):
    """Records every message batch it receives; returns a fixed reply."""
    reply: str = "done"
    fail: bool = False
    received: list = Field(default_factory=list)
    calls: int = 0

    @property
    def _llm_type(self):
        return "recording-test-model"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.calls += 1
        self.received.append(list(messages))
        if self.fail:
            raise RuntimeError("simulated summarizer outage")
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=self.reply))])


async def _echo(x: str) -> str:
    return "ok"


_TOOL = StructuredTool.from_function(coroutine=_echo, name="echo", description="echo")


def _long_history(pairs=60, size=2000):
    msgs = [HumanMessage("start the intent")]
    for i in range(pairs):
        msgs.append(AIMessage(content="", tool_calls=[
            {"name": "echo", "args": {"x": "a" * size}, "id": f"c{i}"}]))
        msgs.append(ToolMessage(content="b" * size, tool_call_id=f"c{i}"))
    return msgs


def _build_agent(agent_model):
    return create_react_agent(agent_model, [_TOOL], prompt="SYSTEM MANDATE",
                              pre_model_hook=make_pre_model_hook(), checkpointer=MemorySaver())


class CompactionTokenCountTests(unittest.TestCase):
    def test_counts_tool_call_args_not_just_content(self):
        msg = AIMessage(content="", tool_calls=[
            {"name": "run_command", "args": {"command": "x" * 4000}, "id": "t1"}])
        self.assertGreater(_count_tokens([msg]), 1000)  # 4000 chars / 2.5 ≈ 1600

    def test_counts_tool_use_content_blocks(self):
        msg = AIMessage(content=[{"type": "tool_use", "input": {"q": "y" * 4000}}])
        self.assertGreater(_count_tokens([msg]), 1000)


class CompactionHookTests(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_parallel_tool_call_receives_matching_error_before_next_model_call(self):
        assistant = AIMessage(content="", tool_calls=[
            {"name": "echo", "args": {"x": "ok"}, "id": "valid"}],
            invalid_tool_calls=[{"name": "echo", "args": "{broken", "id": "invalid",
                                 "error": "JSONDecodeError"}])
        history = [HumanMessage("start"), assistant,
                   ToolMessage(content="ok", tool_call_id="valid"),
                   AIMessage(content="continue")]
        repaired = complete_invalid_tool_calls(history)
        self.assertEqual([m.tool_call_id for m in repaired if isinstance(m, ToolMessage)],
                         ["invalid", "valid"])
        self.assertEqual(repaired[2].status, "error")
        self.assertEqual(complete_invalid_tool_calls(repaired), repaired)
        self.assertEqual(len(history), 4)
        hook = make_pre_model_hook()
        result = await hook({"messages": history})
        self.assertEqual([m.tool_call_id for m in result["llm_input_messages"]
                          if isinstance(m, ToolMessage)], ["invalid", "valid"])
        model = RecordingModel()
        await _build_agent(model).ainvoke(
            {"messages": history}, config={"configurable": {"thread_id": "invalid-call"}})
        self.assertEqual([m.tool_call_id for m in model.received[0]
                          if isinstance(m, ToolMessage)], ["invalid", "valid"])

    async def test_short_history_is_not_summarized(self):
        agent_model = RecordingModel()
        summarizer = RecordingModel(reply="COMPACTED SUMMARY")
        msgs = [HumanMessage("hi"),
                AIMessage(content="", tool_calls=[{"name": "echo", "args": {"x": "a"}, "id": "c0"}]),
                ToolMessage(content="ok", tool_call_id="c0")]
        with patch.object(_shared, "get_model", return_value=summarizer):
            await _build_agent(agent_model).ainvoke(
                {"messages": msgs}, config={"configurable": {"thread_id": "short"}})
        self.assertEqual(summarizer.calls, 0)
        seen = agent_model.received[-1]
        self.assertEqual(len(seen), 4)  # system + human + ai + tool, untouched
        self.assertNotIn("[Compacted history summary]", str(seen[1].content))

    async def test_long_history_is_bounded_nonempty_and_summarized(self):
        agent_model = RecordingModel()
        summarizer = RecordingModel(reply="COMPACTED SUMMARY")
        msgs = _long_history()
        full_tokens = _count_tokens(msgs)
        self.assertGreater(full_tokens, 30000)
        with patch.object(_shared, "get_model", return_value=summarizer):
            await _build_agent(agent_model).ainvoke(
                {"messages": msgs}, config={"configurable": {"thread_id": "long"}})
        self.assertGreaterEqual(summarizer.calls, 1)
        seen = agent_model.received[-1]
        self.assertTrue(seen)                                   # never empty (the old bug)
        self.assertLess(_count_tokens(seen), full_tokens)       # actually compacted
        self.assertLessEqual(_count_tokens(seen), 30000)        # within budget
        self.assertEqual(seen[0].type, "system")
        self.assertEqual(seen[1].type, "human")                 # valid start, no orphan tool
        self.assertIn("[Compacted history summary]", seen[1].content)
        self.assertIn("COMPACTED SUMMARY", seen[1].content)

    async def test_summarizer_outage_falls_back_without_crashing(self):
        agent_model = RecordingModel()
        summarizer = RecordingModel(fail=True)
        msgs = _long_history()
        with patch.object(_shared, "get_model", return_value=summarizer):
            await _build_agent(agent_model).ainvoke(
                {"messages": msgs}, config={"configurable": {"thread_id": "fail"}})
        seen = agent_model.received[-1]
        self.assertTrue(seen)
        self.assertLessEqual(_count_tokens(seen), 30000)
        self.assertIn("[Compacted history summary]", seen[1].content)  # deterministic fallback

    async def test_compact_never_empty_with_tiny_budget(self):
        state = {"summary": "", "watermark": 0}
        with patch.object(_shared, "get_model", return_value=RecordingModel(reply="S")):
            result = await _compact(_long_history(pairs=10), state, budget=200)
        self.assertTrue(result)
        self.assertIn(result[0].type, ("human", "ai"))
        self.assertTrue(state["summary"])

    async def test_watermark_advances_and_summary_persists(self):
        state = {"summary": "", "watermark": 0}
        msgs = _long_history()
        with patch.object(_shared, "get_model", return_value=RecordingModel(reply="S1")):
            await _compact(msgs, state, budget=30000)
        first_watermark = state["watermark"]
        self.assertGreater(first_watermark, 0)
        self.assertEqual(state["summary"], "S1")
        # A second step under budget reuses the summary without re-summarizing.
        with patch.object(_shared, "get_model", return_value=RecordingModel(reply="S2")) as m:
            result = await _compact(msgs, state, budget=30000)
        self.assertEqual(state["summary"], "S1")
        self.assertIn("S1", result[0].content)


class SanitizeTests(unittest.TestCase):
    """_sanitize is the provider-400 guard (Weaver PairToolBlocks parity)."""

    def test_orphan_leading_tool_messages_are_dropped(self):
        msgs = [ToolMessage(content="orphan", tool_call_id="ghost"),
                HumanMessage("hi"),
                AIMessage(content="", tool_calls=[{"name": "echo", "args": {"x": "a"}, "id": "c1"}]),
                ToolMessage(content="ok", tool_call_id="c1")]
        out = _sanitize(msgs)
        self.assertEqual([m.type for m in out], ["human", "ai", "tool"])
        self.assertEqual(out[0].content, "hi")

    def test_unpaired_tool_calls_stripped_and_emptied_ai_dropped(self):
        msgs = [HumanMessage("hi"),
                AIMessage(content="", tool_calls=[{"name": "echo", "args": {"x": "a"}, "id": "c9"}]),
                AIMessage(content="done")]
        out = _sanitize(msgs)
        self.assertEqual([m.type for m in out], ["human", "ai"])
        self.assertEqual(out[-1].content, "done")
        self.assertEqual(out[-1].tool_calls, [])

    def test_invalid_tool_call_repair_is_not_an_orphan(self):
        assistant = AIMessage(content="", tool_calls=[
            {"name": "echo", "args": {"x": "ok"}, "id": "valid"}],
            invalid_tool_calls=[{"name": "echo", "args": "{broken", "id": "invalid",
                                 "error": "JSONDecodeError"}])
        msgs = complete_invalid_tool_calls([HumanMessage("start"), assistant])
        out = _sanitize(msgs)
        self.assertEqual([m.tool_call_id for m in out if isinstance(m, ToolMessage)],
                         ["invalid"])

    def test_pass_through_when_history_is_well_formed(self):
        msgs = _long_history(pairs=3)
        self.assertEqual(_sanitize(msgs), msgs)


class CompactionStaleWatermarkTests(unittest.IsolatedAsyncioTestCase):
    """The planner 400: a stale watermark cuts a new round to orphan ToolMessages."""

    async def _overflow_once(self, hook, budget):
        from dataclasses import replace
        small = replace(_shared.CONFIG, compaction_tokens=budget)
        with patch.object(_shared, "get_model", return_value=RecordingModel(reply="S1")), \
                patch.object(_shared, "CONFIG", small):
            await hook({"messages": _long_history(pairs=10)})

    async def test_stale_watermark_orphans_are_sanitized(self):
        hook = make_pre_model_hook()
        await self._overflow_once(hook, budget=2000)  # watermark=21, summary="S1"
        # New round under budget whose stale slice (messages[21:]) would start on an
        # orphan ToolMessage (index 21 is a tool: 2 lead messages + 15 complete pairs).
        round2 = [HumanMessage("round 2"), HumanMessage("note")]
        for i in range(15):
            round2.append(AIMessage(content="", tool_calls=[
                {"name": "echo", "args": {"x": "a"}, "id": f"r{i}"}]))
            round2.append(ToolMessage(content="ok", tool_call_id=f"r{i}"))
        out = await hook({"messages": round2})
        sent = out["llm_input_messages"]
        self.assertEqual(sent[0].type, "human")          # summary/placeholder first
        self.assertNotEqual(sent[1].type, "tool")        # never begin on an orphan tool
        seen_results = {m.tool_call_id for m in sent if isinstance(m, ToolMessage)}
        for m in sent:
            for call in getattr(m, "tool_calls", None) or []:
                self.assertIn(call["id"], seen_results)  # every call keeps its result

    async def test_watermark_resets_on_new_session_summary_carried(self):
        hook = make_pre_model_hook()
        with patch.object(_shared, "current_agent_session",
                          return_value=_FakeRecorder(1)):
            await self._overflow_once(hook, budget=2000)
        rec = RecordingModel(reply="S2")
        with patch.object(_shared, "current_agent_session",
                          return_value=_FakeRecorder(2)), \
                patch.object(_shared, "get_model", return_value=rec):
            out = await hook({"messages": [HumanMessage("fresh round prompt")]})
        sent = out["llm_input_messages"]
        self.assertEqual(rec.calls, 0)                 # under budget: no re-summarize
        self.assertEqual(sent[0].content, "[Compacted history summary]\nS1")
        self.assertEqual(sent[1].content, "fresh round prompt")


class _FakeRecorder:
    def __init__(self, session_id):
        self.session_id = session_id


if __name__ == "__main__":
    unittest.main()
