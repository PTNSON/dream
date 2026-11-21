"""Task-confined traffic metadata, lossless bodies and finding evidence sources.

Proxy and direct HTTP tools share capture storage. Legacy JSON-only rows remain
readable; new captures keep exact bytea bodies and bounded JSON previews.
"""
from __future__ import annotations

import json
import re
from typing import Optional

from .base import scrub, validate_id
from ..traffic import captured_message, url_host, traffic_filter, validate_range, range_result


class EvidenceMixin:
    async def record_evidence(self, method: str, url: str, status: Optional[int],
                              request: dict, response: dict,
                              node_id: Optional[int] = None, *,
                              request_body: bytes | None = None,
                              response_body: bytes | None = None) -> int:
        bodies, indexes = {}, []
        messages = []
        for message, raw in ((request, request_body), (response, response_body)):
            if raw is not None:
                if not isinstance(raw, bytes):
                    raise ValueError('captured bodies must be bytes')
                # Decoded text supplied by the transport is searchable even for
                # compressed wire bodies; original bytes remain unchanged.
                decoded = message.get('body')
                message, index = captured_message(message, raw)
                from ..traffic import headers_list
                compressed = any(k.lower() == 'content-encoding' and v.lower() not in ('','identity')
                                 for k,v in headers_list(message))
                if isinstance(decoded, str) and '\x00' not in decoded and (not message['capture']['binary'] or compressed):
                    from ..traffic import INDEX_BYTES, PREVIEW_BYTES
                    decoded = decoded.encode('utf-8', errors='replace').decode('utf-8')
                    index = decoded.encode('utf-8')[:INDEX_BYTES].decode('utf-8', errors='ignore')
                    if message['capture']['binary'] and decoded:
                        message['body'] = decoded[:PREVIEW_BYTES]
                bodies[message['capture']['sha256']] = raw
                indexes.append(index)
            messages.append(scrub(message))
        request, response = messages
        host, port = url_host(url)
        search = '\n'.join([url, json.dumps(request.get('header_pairs', request.get('headers', {})), ensure_ascii=False),
                            json.dumps(response.get('header_pairs', response.get('headers', {})), ensure_ascii=False),
                            *indexes]) if bodies else None
        async with self.pool.acquire() as con, con.transaction():
            await con.execute('SELECT pg_advisory_xact_lock_shared(1729386721)')
            for sha in sorted(bodies):
                await con.execute('INSERT INTO traffic_bodies(sha256,content) VALUES($1,$2) ON CONFLICT DO NOTHING', sha, bodies[sha])
            return await con.fetchval(
                "INSERT INTO evidence(exploration_id,node_id,method,url,status,request,response,host,port,"
                "request_body_sha,response_body_sha,request_bytes,response_bytes,search_text) "
                "VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14) RETURNING id",
                self.exp_id, node_id, scrub(method), scrub(url), status,
                request, response, host, port,
                request['capture']['sha256'] if request_body is not None else None,
                response['capture']['sha256'] if response_body is not None else None,
                len(request_body) if request_body is not None else None,
                len(response_body) if response_body is not None else None, scrub(search),
            )

    async def search_evidence(self, query: str = '', limit: int = 3, *, host='', contains='', body_contains='', page=0) -> list[dict]:
        """Lightweight index search over THIS task's captured traffic (url + response body).
        Returns only id/method/url/status/resp_len (NO body) and defaults to 3 records, so it
        is cheap to call before every re-request — mirroring ScopeWeaver's traffic_search.
        Call get_evidence(id) for the full pair."""
        result = await self.traffic_page(limit=limit, page=page, order='desc', host=host, q=query,
                                         contains=contains, body_contains=body_contains)
        return [{**{key: row[key] for key in ('method','url','status','resp_len')}, 'id': int(row['id'])}
                for row in result['traffic']]

    async def get_evidence(self, evidence_id: int) -> Optional[dict]:
        """Full request/response for one captured flow in this task (no re-sending)."""
        validate_id(evidence_id, 'evidence_id')
        async with self.pool.acquire() as con:
            row = await con.fetchrow(
                "SELECT id,node_id,exploration_id,method,url,status,request,response,created_at FROM evidence "
                "WHERE id=$1 AND exploration_id=$2",
                evidence_id, self.exp_id)
        if row is None:
            return None
        result = dict(row)
        result['created_at'] = result['created_at'].isoformat()
        return result

    async def list_evidence(self, node_id: Optional[int] = None, limit: int = 50) -> list[dict]:
        async with self.pool.acquire() as con:
            if node_id is None:
                rows = await con.fetch(
                    "SELECT id, node_id, method, url, status FROM evidence "
                    "WHERE exploration_id=$1 ORDER BY id DESC LIMIT $2",
                    self.exp_id, limit)
            else:
                rows = await con.fetch(
                    "SELECT id, node_id, method, url, status FROM evidence "
                    "WHERE exploration_id=$1 AND node_id=$2 ORDER BY id DESC LIMIT $3",
                    self.exp_id, node_id, limit)
        return [dict(r) for r in rows]

    async def traffic_page(self, *, after_id=0, limit=100, page=None, sort='id', order='asc', **filters):
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError('limit must be 1..500')
        if type(after_id) is not int or not 0 <= after_id <= 9223372036854775807:
            raise ValueError('invalid traffic cursor')
        if page is not None and (type(page) is not int or not 0 <= page <= 1000000):
            raise ValueError('page must be 0..1000000')
        columns = {'id': 'id', 'time': 'created_at', 'status': 'status',
                   'size': "COALESCE(response_bytes,octet_length(response->>'body'),0)"}
        if sort not in columns or order not in ('asc','desc'):
            raise ValueError('invalid traffic sort/order')
        where, args = traffic_filter(self.exp_id, **filters)
        async with self.pool.acquire() as con:
            total = await con.fetchval('SELECT count(*) FROM evidence WHERE ' + where, *args)
            if page is None:
                args.append(after_id)
                where += f' AND id>${len(args)}'
            args += [limit + 1, (page or 0) * limit]
            rows = await con.fetch("SELECT id,exploration_id AS task_id,node_id,method,url,status,created_at,host,port,"
                "COALESCE(request_bytes,octet_length(request->>'body')) AS request_length,"
                "COALESCE(response_bytes,octet_length(response->>'body')) AS response_length,"
                "COALESCE(response_bytes,octet_length(response->>'body')) AS resp_len,"
                "COALESCE("
                "(SELECT value FROM jsonb_each_text(CASE WHEN jsonb_typeof(response->'headers')='object' "
                "THEN response->'headers' ELSE '{}'::jsonb END) WHERE lower(key)='content-type' LIMIT 1),"
                "(SELECT pair->>1 FROM jsonb_array_elements(CASE WHEN jsonb_typeof(response->'header_pairs')='array' "
                "THEN response->'header_pairs' ELSE '[]'::jsonb END) AS pair "
                "WHERE jsonb_typeof(pair)='array' AND lower(pair->>0)='content-type' LIMIT 1),"
                "'') AS content_type "
                'FROM evidence WHERE ' + where + f' ORDER BY {columns[sort]} {order},id {order} '
                f'LIMIT ${len(args)-1} OFFSET ${len(args)}', *args)
        items = [dict(r) for r in rows[:limit]]
        for item in items:
            for name in ('id','task_id','node_id'):
                if item.get(name) is not None:
                    item[name] = str(item[name])
        return {'traffic': items, 'total': total, 'has_more': len(rows) > limit,
                'next_after_id': items[-1]['id'] if len(rows) > limit else None,
                'next_page': page + 1 if page is not None and len(rows) > limit else None}

    async def traffic_hosts(self):
        where, args = traffic_filter(self.exp_id)
        async with self.pool.acquire() as con:
            rows = await con.fetch('SELECT host,port,count(*) AS flows,'
                "sum(COALESCE(response_bytes,octet_length(response->>'body'),0)) AS response_bytes "
                'FROM evidence WHERE ' + where + ' GROUP BY host,port ORDER BY flows DESC,host,port', *args)
        return [dict(r) for r in rows]

    async def traffic_body_bytes(self, evidence_id, side, *, con=None):
        validate_id(evidence_id, 'evidence_id'); validate_range(side, 0, 1)
        if con is None:
            async with self.pool.acquire() as connection:
                return await self.traffic_body_bytes(evidence_id, side, con=connection)
        row = await con.fetchrow(f'SELECT e.{side},b.content FROM evidence e LEFT JOIN traffic_bodies b '
            f'ON b.sha256=e.{side}_body_sha WHERE e.id=$1 AND ($2::bigint IS NULL OR e.exploration_id=$2)',
            evidence_id, self.exp_id)
        if not row:
            raise ValueError('traffic not found in this task')
        return bytes(row['content']) if row['content'] is not None else str((row[side] or {}).get('body') or '').encode('utf-8')

    async def traffic_blob(self, sha256, offset=0, length=8192):
        validate_range('response', offset, length)
        if not isinstance(sha256, str) or not re.fullmatch('[0-9a-f]{64}', sha256):
            raise ValueError('invalid body SHA-256')
        async with self.pool.acquire() as con:
            row = await con.fetchrow('SELECT octet_length(content) AS total,substring(content FROM $2::int FOR $3::int) AS data '
                'FROM traffic_bodies b WHERE sha256=$1 AND ('
                'EXISTS(SELECT 1 FROM evidence e WHERE (e.request_body_sha=b.sha256 OR e.response_body_sha=b.sha256) '
                'AND ($4::bigint IS NULL OR e.exploration_id=$4)) OR '
                'EXISTS(SELECT 1 FROM finding_evidence_bodies f JOIN finding_evidence_snapshots s ON s.id=f.snapshot_id '
                'WHERE f.sha256=b.sha256 AND ($4::bigint IS NULL OR s.exploration_id=$4)))',
                sha256, offset + 1, length, self.exp_id)
        if not row:
            raise ValueError('body not found in this task')
        return range_result(bytes(row['data']), row['total'], offset)

    async def delete_traffic_hosts(self, hosts):
        from ..traffic import search_host
        if not isinstance(hosts, list) or not 1 <= len(hosts) <= 100:
            raise ValueError('choose 1..100 exact hosts to remove')
        parsed = sorted(set(search_host(h) for h in hosts), key=lambda p: (p[0],p[1] or 0))
        async with self.pool.acquire() as con, con.transaction():
            await con.execute('SELECT pg_advisory_xact_lock(1729386721)')
            total = 0
            for host, port in parsed:
                rows = await con.fetch('DELETE FROM evidence WHERE host=$1 AND ($2::int IS NULL OR port=$2) '
                    'AND ($3::bigint IS NULL OR exploration_id=$3) RETURNING id', host, port, self.exp_id)
                total += len(rows)
            # FK references protect bytes bound to findings, including deleted sources.
            await con.execute('DELETE FROM traffic_bodies b WHERE NOT EXISTS '
                '(SELECT 1 FROM evidence e WHERE e.request_body_sha=b.sha256 OR e.response_body_sha=b.sha256) '
                'AND NOT EXISTS (SELECT 1 FROM finding_evidence_bodies f WHERE f.sha256=b.sha256)')
        return {'deleted': total}
