"""Keep provider tool-call history complete after malformed model output."""
from __future__ import annotations

from langchain_core.messages import AIMessage, ToolMessage


def complete_invalid_tool_calls(messages):
    """Add a tool error for each invalid call that the tool node could not execute.

    LangChain sends invalid_tool_calls back to OpenAI-compatible providers as ordinary
    tool_calls, while LangGraph's ToolNode executes only parsed tool_calls. The missing
    responses must be inserted immediately after that assistant's tool batch.
    This repairs model input without changing the checkpoint or replay log.
    """
    messages = list(messages)
    repaired = []
    for index, message in enumerate(messages):
        repaired.append(message)
        if not isinstance(message, AIMessage) or not message.invalid_tool_calls:
            continue
        following = set()
        for result in messages[index + 1:]:
            if not isinstance(result, ToolMessage):
                break
            following.add(result.tool_call_id)
        for call in message.invalid_tool_calls:
            call_id = call.get('id')
            if call_id and call_id not in following:
                repaired.append(ToolMessage(
                    content=f"Invalid arguments for {call.get('name') or 'tool'}: tool call could not be parsed as JSON. Retry with valid JSON arguments.",
                    tool_call_id=call_id, name=call.get('name'), status='error'))
                following.add(call_id)
    return repaired
