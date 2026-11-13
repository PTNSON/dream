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
from dream.agents._shared import CompactionState, _compact, _count_tokens, make_pre_model_hook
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
                              state_schema=CompactionState,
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
        with patch.object(_shared, "get_model", return_value=RecordingModel(reply="S")):
            out, summary, watermark = await _compact(_long_history(pairs=10), "", 0, 200)
        self.assertTrue(out)
        self.assertIn(out[0].type, ("human", "ai"))
        self.assertTrue(summary)

    async def test_watermark_advances_and_summary_persists(self):
        msgs = _long_history()
        with patch.object(_shared, "get_model", return_value=RecordingModel(reply="S1")):
            out1, summary1, watermark1 = await _compact(msgs, "", 0, 30000)
        self.assertGreater(watermark1, 0)
        self.assertEqual(summary1, "S1")
        # A second step under budget (watermark already past the folded prefix) reuses the
        # summary without re-summarizing, and never starts the window on an orphan tool.
        with patch.object(_shared, "get_model", return_value=RecordingModel(reply="S2")):
            out2, summary2, watermark2 = await _compact(msgs, summary1, watermark1, 30000)
        self.assertEqual(summary2, "S1")
        self.assertIn("S1", out2[0].content)
        self.assertNotEqual(out2[1].type if len(out2) > 1 else "human", "tool")

    async def test_stale_watermark_from_a_reused_agent_resets(self):
        # The planner is built once and re-invoked with a fresh message list each round.
        # A watermark left over from a previous round must not slice the new, shorter list
        # into an orphan-tool window (the DeepSeek 400 bug). It resets to 0 instead.
        fresh_round = [HumanMessage("new round prompt"),
                       AIMessage(content="", tool_calls=[{"name": "echo", "args": {"x": "a"}, "id": "c0"}]),
                       ToolMessage(content="ok", tool_call_id="c0")]
        out, summary, watermark = await _compact(fresh_round, "leftover summary", 99, 30000)
        self.assertEqual(watermark, 0)
        self.assertEqual(summary, "")
        self.assertNotEqual(out[0].type, "tool")


if __name__ == "__main__":
    unittest.main()
