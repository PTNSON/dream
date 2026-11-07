"""Retester-agent tools: conclude a retest + the bound domain tools (to reproduce)."""
from __future__ import annotations

from typing import Callable, Optional

from langchain_core.tools import StructuredTool

from ..storage import Store
from ..agent_logging import current_agent_session
from .finding_evidence import make_finding_evidence_tools


def make_retester_tools(store: Store, finding_id: int, domain_tools: list,
                        on_conclude: Optional[Callable[[str], None]] = None) -> list:
    def session_id():
        session = current_agent_session()
        if (session is not None and session.store is store and session.agent == 'retester'
                and session.node_id == finding_id):
            return session.session_id
        return None

    async def get_retest_context() -> dict:
        """Read the assigned finding, its history and original traffic index."""
        finding = await store.get_finding(finding_id)
        if not finding:
            return {'error': 'finding not found in this task'}
        source = await store._source_intent(finding_id)
        return {'finding': finding, 'source_intent': source,
                'historical_evidence': await store.list_evidence(finding_id),
                'intent_evidence': await store.list_evidence(source['id']) if source else [],
                'previous_retests': await store.list_retests(finding_id)}

    async def get_retest_observations() -> dict:
        """Read fresh probe result IDs from THIS retest; use these IDs in the verdict."""
        sid = session_id()
        if sid is None:
            return {'error': 'session history unavailable; use cannot_confirm'}
        observations = await store.retest_observations(finding_id, sid)
        return {'session_id': sid, 'total': len(observations), 'observations': observations[-10:]}

    async def traffic_get(evidence_id: int) -> dict:
        """Read historical HTTP evidence in this task; it cannot prove the new retest."""
        return await store.get_evidence(evidence_id) or {'error': 'evidence not found in this task'}

    async def conclude_retest(conclusion: str, detail: str = '', test_event_id: Optional[int] = None,
                              control_event_id: Optional[int] = None, auth_event_id: Optional[int] = None,
                              authentication: str = 'unknown', prerequisites_verified: bool = False,
                              issue_observed: Optional[bool] = None) -> str:
        """Stage one supported verdict. The Engine applies it after this session completes."""
        sid = session_id()
        if sid is None:
            return '[rejected] session history unavailable; the Engine will record cannot_confirm'
        try:
            rid = await store.add_retest(finding_id, conclusion, detail, session_id=sid,
                test_event_id=test_event_id, control_event_id=control_event_id, auth_event_id=auth_event_id,
                authentication=authentication, prerequisites_verified=prerequisites_verified, issue_observed=issue_observed)
        except ValueError as error:
            return f'[rejected] {error}'
        if on_conclude is not None:
            on_conclude(conclusion)
        return f'retest #{rid} saved for finalization: {conclusion}. Stop now.'

    return [
        StructuredTool.from_function(coroutine=get_retest_context, name='get_retest_context'),
        StructuredTool.from_function(coroutine=get_retest_observations, name='get_retest_observations'),
        StructuredTool.from_function(coroutine=traffic_get, name='traffic_get'),
        StructuredTool.from_function(coroutine=conclude_retest, name="conclude_retest",
            description="Save one retest verdict with fresh probe IDs and prerequisite checks, then stop."),
    ] + make_finding_evidence_tools(store, finding_id) + domain_tools
