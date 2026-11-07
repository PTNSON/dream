"""Read saved source results without expanding scope or granting mutation rights."""
from langchain_core.tools import StructuredTool
from pydantic import StrictInt


def make_context_tools(store):
    async def list_source_results(kind: str = 'fact', after_id: StrictInt = 0,
                                  limit: StrictInt = 20, query: str = '') -> dict:
        """Page local/direct-source facts or findings. Source entries are read-only."""
        try:
            return await store.context_nodes(kind, after_id=after_id, limit=limit, query=query)
        except ValueError as error:
            return {'error': str(error)}

    async def get_source_evidence(finding_id: StrictInt, binding_id: StrictInt | None = None,
                                  after_position: StrictInt = -1, limit: StrictInt = 50) -> dict:
        """Read original immutable evidence snapshots for a local or direct-source finding.
        Omit binding_id to page the binding index; supply an inspected ID for full content.
        This does not copy evidence, send requests, or allow editing a source finding.
        """
        try:
            return await store.context_evidence(finding_id, binding_id, after_position=after_position, limit=limit)
        except ValueError as error:
            return {'error': str(error)}

    return [StructuredTool.from_function(coroutine=fn) for fn in (list_source_results, get_source_evidence)]
