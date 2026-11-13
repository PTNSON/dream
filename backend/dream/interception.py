"""Evaluate Weaver-style rules before a LangGraph tool call reaches its implementation."""
from __future__ import annotations

import asyncio
import json
import logging

from langchain_core.messages import ToolMessage

from .execution import tool_block_reason
from .recovery import FencedPool, verify_owner
from .storage.base import scrub
from .storage.interception import Interception, compile_pattern

log = logging.getLogger(__name__)


def match_rule(rules, name: str, tool_input: str):
    for rule in rules:
        subject = name if rule['match_target'] == 'tool_name' else tool_input
        pattern = rule['pattern']
        if rule['match_type'] == 'regex':
            matches = compile_pattern(pattern).search(subject) is not None
        else:
            matches = pattern in subject
        if matches:
            return rule
    return None


async def _wait_for_approval(storage, approval_id, name, timeout_action):
    resolved = False
    try:
        while not tool_block_reason(name):
            decision = await storage.poll(approval_id, timeout_action)
            if decision is None or decision['status'] != 'pending':
                resolved = True
                return decision is not None and decision['effective_action'] == 'allow'
            await asyncio.sleep(0.75)
        return False
    finally:
        # Release pending approvals even when Pause or Stop has fenced off the task.
        if not resolved:
            pool = storage.pool
            cleanup = Interception(pool.owner.raw_pool) if isinstance(pool, FencedPool) else storage
            try:
                async with asyncio.timeout(2):
                    await cleanup.cancel(approval_id)
            except Exception:
                log.warning('Could not cancel interception approval %s', approval_id, exc_info=True)


def intercept_tool_calls(store, agent: str):
    async def intercept(request, execute):
        call = request.tool_call
        name = call['name']

        def blocked(reason):
            return ToolMessage(content=f'[blocked] {reason}', name=name, tool_call_id=call['id'], status='error')

        reason = tool_block_reason(name)
        if reason:
            return blocked(reason)
        if request.tool is None:
            return await execute(request)

        approval_id = None
        try:
            storage = Interception(store.pool)
            rules = await storage.rules_for(name)
            if rules:
                tool_input = json.dumps(call['args'], ensure_ascii=False, separators=(',', ':'))
                rule = match_rule(rules, name, tool_input)
                if rule is not None:
                    action = rule['action']
                    message = rule['message'] or f"Interception rule [{rule['name']}] matched this tool call."
                    approval_id = await storage.record(rule, store.exp_id, agent, name, tool_input, message)
                    if action == 'deny':
                        return blocked(message)
                    if action == 'ask' and not await _wait_for_approval(
                        storage, approval_id, name, rule['timeout_action'],
                    ):
                        return blocked(f'Approval #{approval_id} did not grant execution. {message}')
        except Exception:
            log.exception('Could not evaluate interception policy for tool %s', name)
            return blocked('Interception policy is unavailable.')

        await verify_owner()
        reason = tool_block_reason(name)
        result = blocked(reason) if reason else await execute(request)
        if approval_id is not None and isinstance(result, ToolMessage):
            try:
                text = result.content if isinstance(result.content, str) else json.dumps(result.content, ensure_ascii=False)
                status = result.status
                if text.startswith('[blocked]'):
                    status = 'blocked'
                elif text.startswith('[tool ') and ' failed]' in text:
                    status = 'error'
                preview = scrub(text[:12000]) + ('\n… [preview truncated]' if len(text) > 12000 else '')
                await storage.record_result(approval_id, status, preview)
            except Exception:
                log.warning('Could not record tool result for approval %s', approval_id, exc_info=True)
        return result

    return intercept
