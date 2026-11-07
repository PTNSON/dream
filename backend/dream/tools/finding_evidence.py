"""Finding-bound evidence reads; workers may append explicit captured references."""
from typing import Literal, Optional

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ConfigDict, StrictInt, StrictStr


class TrafficRef(BaseModel):
    model_config = ConfigDict(extra='forbid')
    traffic_id: StrictInt
    role: Literal['baseline', 'proof', 'verification', 'supporting'] = 'supporting'
    note: StrictStr = ''


class TraceRef(BaseModel):
    model_config = ConfigDict(extra='forbid')
    activity_id: StrictInt
    role: Literal['baseline', 'proof', 'verification', 'supporting'] = 'supporting'
    note: StrictStr = ''


def ref_dicts(refs):
    return [ref.model_dump() for ref in refs] if refs is not None else None


def make_finding_evidence_tools(store, finding_id=None, *, writable=False):
    async def get_finding_evidence(finding_id: StrictInt, binding_id: Optional[StrictInt] = None,
                                   after_position: StrictInt = -1, limit: StrictInt = 50) -> dict:
        """Read an ordered evidence index, or a preserved full snapshot by binding_id."""
        if assigned_id is not None and finding_id != assigned_id:
            return {'error': 'use the assigned finding ID'}
        try:
            return await store.get_finding_evidence(finding_id, binding_id, after_position=after_position, limit=limit)
        except ValueError as error:
            return {'error': str(error)}

    assigned_id = finding_id
    result = [StructuredTool.from_function(coroutine=get_finding_evidence, name='get_finding_evidence',
        description='Read THIS finding\'s explicitly bound evidence in reproduction order. No binding_id gives '
                    'a lightweight index; follow next_after_position while has_more. Supply a binding_id '
                    'from that index for its preserved HTTP pair or command output. This never sends requests.')]
    if writable:
        async def bind_finding_evidence(finding_id: StrictInt, traffic_refs: Optional[list[TrafficRef]] = None,
                                        trace_refs: Optional[list[TraceRef]] = None,
                                        expected_version: Optional[StrictInt] = None) -> dict:
            """Append inspected proof sources to an existing finding in this task."""
            if assigned_id is not None and finding_id != assigned_id:
                return {'error': 'use the assigned finding ID'}
            try:
                return await store.bind_finding_evidence(finding_id, ref_dicts(traffic_refs), ref_dicts(trace_refs),
                                                         expected_version=expected_version)
            except ValueError as error:
                return {'error': str(error)}
        result.append(StructuredTool.from_function(coroutine=bind_finding_evidence, name='bind_finding_evidence',
            description='Append only stored HTTP/command records you inspected and confirmed support this finding. '
                        'traffic_id comes from traffic_search/get; activity_id comes from get_worker_trace. '
                        'Roles: baseline/proof/verification/supporting. No match: leave refs empty; never guess '
                        'or repeat a probe just to get a record. Existing snapshot links are deduplicated.'))
    return result
