"""Persist finalized model/tool events and optionally echo them for the CLI operator.

This is an audit log, not a LangGraph checkpoint or a raw provider wire capture.
"""
from __future__ import annotations

import asyncio
from contextvars import ContextVar
import json
import logging
import sys

from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.messages import BaseMessage, message_to_dict
from langgraph.errors import GraphRecursionError

from .config import CONFIG

log = logging.getLogger('dream.agent_log')
_live = ContextVar('dream_live_agent_log', default=False)
_session = ContextVar('dream_agent_session', default=None)
_WRITE_TIMEOUT = 2.0


def configure_trace(enabled: bool) -> None:
    _live.set(enabled)


def current_agent_session():
    return _session.get()


def _json(value):
    def encode(obj):
        return message_to_dict(obj) if isinstance(obj, BaseMessage) else str(obj)
    return json.loads(json.dumps(value, default=encode, ensure_ascii=False))


def format_event(event: dict) -> str:
    label = 'intent' if event['agent'] == 'worker' else 'finding'
    owner = f" {label}#{event['node_id']}" if event.get('node_id') is not None else ''
    prefix = f"[task#{event['task_id']} {event['agent']}{owner} session#{event.get('session_id') or '?'}]"
    data = event.get('data') or {}
    if event['kind'] == 'model_request':
        content = 'calling model (input saved; use JSON replay to inspect)'
    elif event['kind'] == 'session_start':
        content = f"phase={event.get('phase', 'run')}"
    else:
        content = json.dumps(data, ensure_ascii=False, default=str)
    if len(content) > 2000:
        content = content[:2000] + ' ... [preview; use --logs with --format json for full data]'
    return f"{prefix} {event['kind']} {event.get('name') or ''} {content}"


class AgentRecorder(AsyncCallbackHandler):
    run_inline = True  # Await writes; don't leave callback tasks behind the pool lifecycle.

    def __init__(self, store, agent: str, node_id: int | None, phase: str):
        self.store, self.agent, self.node_id, self.phase = store, agent, node_id, phase
        self.session_id = None
        self.complete = True
        self.closed = False
        self.echo = _live.get() or CONFIG.trace_agents

    def _failed(self, error):
        if self.complete:
            log.warning('agent history incomplete: task=%s agent=%s session=%s (%s); testing continues',
                        self.store.exp_id, self.agent, self.session_id, type(error).__name__)
        self.complete = False

    def _echo(self, kind, name, data):
        if self.echo:
            event = {'task_id': self.store.exp_id, 'agent': self.agent, 'node_id': self.node_id,
                     'session_id': self.session_id, 'phase': self.phase, 'kind': kind, 'name': name, 'data': data}
            try:
                print(format_event(event), file=sys.stderr, flush=True)
            except (OSError, UnicodeError):
                self.echo = False  # Console failure must not turn a successful probe into failure.

    async def start(self, inputs):
        try:
            async with asyncio.timeout(_WRITE_TIMEOUT):
                self.session_id = await self.store.start_agent_session(self.agent, self.node_id, self.phase)
        except Exception as error:
            self._failed(error)
        await self.emit('session_start', 'session', None, None, {'input': inputs})

    async def emit(self, kind, run_id, parent_run_id, name, data):
        if self.closed:
            return
        try:
            data = _json(data)
        except Exception as error:
            self._failed(error)
            data = {'serialization_error': type(error).__name__}
        if self.session_id is not None and self.complete:
            try:
                async with asyncio.timeout(_WRITE_TIMEOUT):
                    await self.store.append_agent_event(self.session_id, kind, str(run_id),
                                                        str(parent_run_id) if parent_run_id else None, name, data)
            except Exception as error:
                self._failed(error)
        self._echo(kind, name, data)

    async def finish(self, state, error):
        self.closed = True
        data = {'state': state, 'log_complete': self.complete}
        if error is not None:
            data['error'] = {'type': type(error).__name__, 'message': str(error)}
        if self.session_id is not None:
            try:
                async with asyncio.timeout(_WRITE_TIMEOUT):
                    await self.store.finish_agent_session(self.session_id, state, self.complete, data)
            except Exception as failure:
                self._failed(failure)
        data['log_complete'] = self.complete
        self._echo('session_end', None, data)

    async def on_chat_model_start(self, serialized, messages, *, run_id, parent_run_id=None, **kwargs):
        # Do NOT persist serialized provider configuration, kwargs, invocation_params or API keys.
        await self.emit('model_request', run_id, parent_run_id, None, {'messages': messages})

    async def on_llm_start(self, serialized, prompts, *, run_id, parent_run_id=None, **kwargs):
        await self.emit('model_request', run_id, parent_run_id, None, {'prompts': prompts})

    async def on_llm_end(self, response, *, run_id, parent_run_id=None, **kwargs):
        generations = [[getattr(g, 'message', None) or {'text': g.text} for g in group]
                       for group in response.generations]
        await self.emit('model_response', run_id, parent_run_id, None, {'generations': generations})

    async def on_llm_error(self, error, *, run_id, parent_run_id=None, **kwargs):
        await self.emit('model_error', run_id, parent_run_id, None,
                        {'type': type(error).__name__, 'message': str(error)})

    async def on_tool_start(self, serialized, input_str, *, run_id, parent_run_id=None, inputs=None, **kwargs):
        await self.emit('tool_start', run_id, parent_run_id, (serialized or {}).get('name'),
                        {'input': inputs if inputs is not None else input_str})

    async def on_tool_end(self, output, *, run_id, parent_run_id=None, **kwargs):
        await self.emit('tool_end', run_id, parent_run_id, getattr(output, 'name', None), {'output': output})

    async def on_tool_error(self, error, *, run_id, parent_run_id=None, **kwargs):
        await self.emit('tool_error', run_id, parent_run_id, None,
                        {'type': type(error).__name__, 'message': str(error)})


async def invoke_agent(agent, inputs: dict | None, *, store, role: str, node_id: int | None = None,
                        phase: str = 'run', config: dict | None = None, durability: str | None = None,
                        on_session=None):
    recorder = AgentRecorder(store, role, node_id, phase)
    token = _session.set(recorder)
    state, error = 'completed', None
    try:
        await recorder.start(inputs)
        if on_session is not None:
            on_session(recorder.session_id)
        cfg = dict(config or {})
        callbacks = cfg.get('callbacks')
        if callbacks is None or isinstance(callbacks, (list, tuple)):
            cfg['callbacks'] = [*(callbacks or []), recorder]
        else:
            callbacks = callbacks.copy()
            callbacks.add_handler(recorder, inherit=True)
            cfg['callbacks'] = callbacks
        kwargs = {'durability': durability} if durability else {}
        return await agent.ainvoke(inputs, config=cfg, **kwargs)
    except BaseException as failure:
        state = 'interrupted' if isinstance(failure, (asyncio.CancelledError, TimeoutError, GraphRecursionError)) else 'error'
        error = failure
        raise
    finally:
        _session.reset(token)
        # Bounded shutdown: persist an interrupted session before the caller closes the pool.
        finish = asyncio.create_task(recorder.finish(state, error))
        try:
            await asyncio.wait_for(asyncio.shield(finish), _WRITE_TIMEOUT + 0.5)
        except BaseException as failure:
            if not finish.done():
                finish.cancel()
            await asyncio.gather(finish, return_exceptions=True)
            recorder._failed(failure)
            if isinstance(failure, (asyncio.CancelledError, KeyboardInterrupt, SystemExit)):
                raise
