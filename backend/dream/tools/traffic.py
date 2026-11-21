"""Task-confined, read-only captured-traffic tools shared by agent roles."""
from langchain_core.tools import StructuredTool
from pydantic import StrictInt


def make_traffic_tools(store, workdir=None):
    async def traffic_search(query: str = '', limit: StrictInt = 3, host: str = '',
                             contains: str = '', body_contains: str = '', page: StrictInt = 0) -> list | dict:
        """Search saved traffic in this task; optional exact host[:port], URL/body substrings.
        Returns metadata only. page is zero-based; maximum 10 records per page.
        Search includes captured headers and up to 4 MiB of each decoded text body.
        Inspect traffic_get before binding an ID as evidence. Does not send requests.
        """
        try:
            if not 1 <= limit <= 10:
                raise ValueError('limit must be 1..10')
            if host or contains or body_contains or page:
                return await store.search_evidence(query, limit=limit, host=host, contains=contains,
                                                    body_contains=body_contains, page=page)
            return await store.search_evidence(query, limit=limit)
        except ValueError as error:
            return {'error': str(error)}

    async def traffic_get(evidence_id: StrictInt) -> dict:
        """Read one stored exchange in this task. Large/binary bodies have capture.sha256
        pointers; use traffic_blob to page the exact bytes. Historical traffic does not
        prove a fresh retest, and task traffic is not automatically finding evidence.
        """
        try:
            row = await store.get_evidence(evidence_id)
        except ValueError as error:
            return {'error': str(error)}
        if row is None:
            return {'error': 'evidence not found in this task'}
        if workdir:
            from ._spill import spill
            for side in ('request','response'):
                body = (row.get(side) or {}).get('body')
                if isinstance(body, str):
                    row[side]['body'] = spill(body, workdir, f'traffic-{evidence_id}-{side}')
        return row

    async def traffic_blob(hash: str, offset: StrictInt = 0, length: StrictInt = 8192) -> dict:
        """Read up to 8192 original body bytes by capture.sha256 from traffic_get.
        Only this task's traffic or pinned finding snapshots grant access. Returns
        exact base64, a text preview and next_offset; never re-sends the request.
        """
        try:
            return await store.traffic_blob(hash, offset, length)
        except ValueError as error:
            return {'error': str(error)}

    return [StructuredTool.from_function(coroutine=fn) for fn in (traffic_search,traffic_get,traffic_blob)]
