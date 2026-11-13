"""Durable, commit-safe event paging and SSE; no database connection held while sending."""
import asyncio
import json
from fastapi.encoders import jsonable_encoder
from .graph_reader import GraphReader,_cursor_id,_limit,_nonnegative


class EventReader(GraphReader):
    async def cursor(self,task_id=None):
        async with self._snapshot(task_id) as con:
            value=await con.fetchval('SELECT COALESCE(max(id),0) FROM task_events WHERE ($1::bigint IS NULL OR exploration_id=$1) AND transaction_id<txid_snapshot_xmin(txid_current_snapshot())',task_id)
        return {'task_id':str(task_id) if task_id is not None else None,'cursor':str(value)}

    async def page(self,task_id=None,*,after_id=0,before_id=None,latest=False,limit=100):
        after_id=_cursor_id(after_id,'after_id');_limit(limit,'limit')
        if before_id is not None:before_id=_cursor_id(before_id,'before_id')
        reverse=latest or before_id is not None
        async with self._snapshot(task_id) as con:
            rows=await con.fetch('SELECT id,exploration_id,kind,data,created_at FROM task_events '
                'WHERE id>$1 AND ($2::bigint IS NULL OR exploration_id=$2) AND ($4::bigint IS NULL OR id<$4) '
                'AND transaction_id<txid_snapshot_xmin(txid_current_snapshot()) '
                'ORDER BY id '+('DESC' if reverse else 'ASC')+' LIMIT $3',after_id,task_id,limit+1,before_id)
        items=[{**dict(r),'id':str(r['id']),'exploration_id':str(r['exploration_id']) if r['exploration_id'] is not None else None} for r in rows[:limit]]
        result={'events':items,'has_more':len(rows)>limit,'next_after_id':items[-1]['id'] if items else str(after_id)}
        if reverse:
            items.reverse()
            result={'events':items,'has_more':False,'next_after_id':items[-1]['id'] if items else str(after_id),
                    'has_older':len(rows)>limit,'next_before_id':items[0]['id'] if items else str(before_id if before_id is not None else after_id)}
        return result

    async def stream(self,request,task_id=None,*,after_id=0,poll_seconds=0.25,heartbeat_seconds=15):
        cursor=after_id;last=asyncio.get_running_loop().time()
        try:
            yield ': connected\n\n'
            while not await request.is_disconnected():
                page=await self.page(task_id,after_id=cursor,limit=200)
                for item in page['events']:
                    cursor=int(item['id'])
                    yield f'id: {cursor}\nevent: change\ndata: '+json.dumps(jsonable_encoder(item),ensure_ascii=False,separators=(',',':'))+'\n\n'
                    last=asyncio.get_running_loop().time()
                if page['has_more']:continue
                if asyncio.get_running_loop().time()-last>=heartbeat_seconds:
                    yield ': heartbeat\n\n';last=asyncio.get_running_loop().time()
                await asyncio.sleep(poll_seconds)
        except asyncio.CancelledError:raise

