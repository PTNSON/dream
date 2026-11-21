"""Explicit evidence references and immutable copies of stored HTTP/command output."""
from __future__ import annotations

import hashlib
import json

from .base import scrub, validate_id
from .report import finding_report_metadata

_ROLES = ('baseline', 'proof', 'verification', 'supporting')


def normalize_refs(traffic_refs=None, trace_refs=None):
    refs, seen = [], set()
    for kind, key, values in (('traffic', 'traffic_id', traffic_refs), ('activity', 'activity_id', trace_refs)):
        if values is None:
            continue
        if not isinstance(values, list):
            raise ValueError(f'{kind} refs must be a list')
        for value in values:
            if not isinstance(value, dict) or set(value) - {key, 'role', 'note'}:
                raise ValueError(f'{kind} refs require {key}, optional role/note, and no unknown fields')
            source_id = validate_id(value.get(key), key)
            role = value.get('role', 'supporting')
            if role == '':
                role = 'supporting'
            note = value.get('note', '')
            if role not in _ROLES or not isinstance(note, str):
                raise ValueError('role must be baseline | proof | verification | supporting; note must be text')
            if (kind, source_id) not in seen:
                refs.append({'source_kind': kind, 'source_id': source_id, 'role': role, 'note': scrub(note)})
                seen.add((kind, source_id))
    if len(refs) > 50:
        raise ValueError('bind at most 50 distinct evidence refs per call')
    return refs


def snapshot_id(exp_id, kind, source_id, content):
    data = [exp_id, kind, source_id, content]
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False,
                                    separators=(',', ':')).encode('utf-8')).hexdigest()


class FindingEvidenceMixin:
    async def _finding_evidence_node(self, con, finding_id, *, lock=False):
        validate_id(finding_id, 'finding_id')
        row = await con.fetchrow(
            "SELECT id,evidence_version,report_evidence_version,payload->>'report' AS report_markdown "
            "FROM exploration_nodes WHERE id=$1 AND exploration_id=$2 AND kind='finding'"
            + (' FOR UPDATE' if lock else ' FOR SHARE'), finding_id, self.exp_id)
        if not row:
            raise ValueError('finding not found in this task')
        return row

    async def _bind_finding_evidence(self, con, finding_id, traffic_refs=None, trace_refs=None, expected_version=None):
        refs = normalize_refs(traffic_refs, trace_refs)
        node = await self._finding_evidence_node(con, finding_id, lock=True)
        if expected_version is not None:
            if type(expected_version) is not int or expected_version < 0:
                raise ValueError('expected_version must be a nonnegative integer')
            if expected_version != node['evidence_version']:
                raise ValueError('finding evidence changed; read the current version and retry')
        prepared, snapshots = [], {}
        for ref in refs:
            if ref['source_kind'] == 'traffic':
                row = await con.fetchrow(
                    'SELECT id,node_id,method,url,status,request,response,created_at FROM evidence '
                    'WHERE id=$1 AND exploration_id=$2 FOR SHARE', ref['source_id'], self.exp_id)
            else:
                row = await con.fetchrow(
                    "SELECT a.id,a.node_id,a.worker,a.kind,a.summary,a.detail,a.created_at FROM activity a "
                    "JOIN exploration_nodes n ON n.id=a.node_id AND n.exploration_id=$2 AND n.kind='intent' "
                    "WHERE a.id=$1 AND a.exploration_id=$2 AND a.kind='tool_use' AND a.summary LIKE '$ %' FOR SHARE OF a",
                    ref['source_id'], self.exp_id)
            if not row:
                raise ValueError(f"{ref['source_kind']} #{ref['source_id']} is not available evidence in this task")
            content = json.loads(json.dumps(scrub(dict(row)), default=str, ensure_ascii=False))
            sid = snapshot_id(self.exp_id, ref['source_kind'], ref['source_id'], content)
            snapshots[sid] = (ref, content)
            prepared.append((sid, ref))
        # Stable order prevents concurrent findings binding the same snapshots in
        # opposite reproduction order from deadlocking on INSERT conflicts.
        for sid in sorted(snapshots):
            ref, content = snapshots[sid]
            await con.execute(
                'INSERT INTO finding_evidence_snapshots(id,exploration_id,source_kind,source_id,content) '
                'VALUES($1,$2,$3,$4,$5) ON CONFLICT(id) DO NOTHING',
                sid, self.exp_id, ref['source_kind'], ref['source_id'], content)
            if ref['source_kind'] == 'traffic':
                for sha in sorted({content.get(side, {}).get('capture', {}).get('sha256')
                                   for side in ('request', 'response')} - {None}):
                    await con.execute('INSERT INTO finding_evidence_bodies(snapshot_id,sha256) '
                                      'VALUES($1,$2) ON CONFLICT DO NOTHING', sid, sha)
        position = await con.fetchval(
            'SELECT COALESCE(max(position)+1,0) FROM finding_evidence_bindings WHERE finding_id=$1', finding_id)
        added = 0
        for sid, ref in prepared:
            binding = await con.fetchval(
                'INSERT INTO finding_evidence_bindings(finding_id,snapshot_id,role,note,position) '
                'VALUES($1,$2,$3,$4,$5) ON CONFLICT(finding_id,snapshot_id) DO NOTHING RETURNING id',
                finding_id, sid, ref['role'], ref['note'], position)
            if binding is not None:
                added += 1
                position += 1
        version = node['evidence_version']
        if added:
            version = await con.fetchval(
                'UPDATE exploration_nodes SET evidence_version=evidence_version+1,updated_at=now() WHERE id=$1 RETURNING evidence_version',
                finding_id)
        return {'finding_id': finding_id, 'version': version, 'added': added}

    async def bind_finding_evidence(self, finding_id, traffic_refs=None, trace_refs=None, *, expected_version=None):
        async with self.pool.acquire() as con:
            async with con.transaction():
                return await self._bind_finding_evidence(con, finding_id, traffic_refs, trace_refs, expected_version)

    async def unbind_finding_evidence(self, finding_id, binding_id):
        validate_id(binding_id, 'binding_id')
        async with self.pool.acquire() as con:
            async with con.transaction():
                await self._finding_evidence_node(con, finding_id, lock=True)
                row = await con.fetchrow(
                    'SELECT id,snapshot_id FROM finding_evidence_bindings WHERE id=$1 AND finding_id=$2',
                    binding_id, finding_id)
                if not row:
                    raise ValueError('binding not found on this finding in this task')
                await con.execute('DELETE FROM finding_evidence_bindings WHERE id=$1', binding_id)
                # A snapshot with no bindings left pins nothing; its body pins cascade away.
                await con.execute('DELETE FROM finding_evidence_snapshots s WHERE id=$1 '
                                  'AND NOT EXISTS (SELECT 1 FROM finding_evidence_bindings b WHERE b.snapshot_id=s.id)',
                                  row['snapshot_id'])
                # Reclaim bytes no live evidence or remaining snapshot still references.
                await con.execute('SELECT pg_advisory_xact_lock(1729386721)')
                await con.execute('DELETE FROM traffic_bodies b WHERE NOT EXISTS '
                                  '(SELECT 1 FROM evidence e WHERE e.request_body_sha=b.sha256 OR e.response_body_sha=b.sha256) '
                                  'AND NOT EXISTS (SELECT 1 FROM finding_evidence_bodies f WHERE f.sha256=b.sha256)')
                version = await con.fetchval(
                    'UPDATE exploration_nodes SET evidence_version=evidence_version+1,updated_at=now() WHERE id=$1 RETURNING evidence_version',
                    finding_id)
        return {'finding_id': finding_id, 'version': version, 'removed': 1}

    async def get_finding_evidence(self, finding_id, binding_id=None, *, after_position=-1, limit=50):
        if binding_id is not None:
            validate_id(binding_id, 'binding_id')
        if type(after_position) is not int or after_position < -1 or after_position > 2147483647:
            raise ValueError('after_position must be -1 or a valid position cursor')
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError('limit must be between 1 and 100')
        async with self.pool.acquire() as con:
            async with con.transaction():
                node = await self._finding_evidence_node(con, finding_id)
                rows = await con.fetch(
                    'SELECT b.id,b.snapshot_id,b.role,b.note,b.position,s.source_kind,s.source_id,s.content '
                    'FROM finding_evidence_bindings b JOIN finding_evidence_snapshots s ON s.id=b.snapshot_id '
                    'WHERE b.finding_id=$1 AND s.exploration_id=$2 AND ($3::bigint IS NULL OR b.id=$3) '
                    'AND b.position>$4 ORDER BY b.position,b.id LIMIT $5',
                    finding_id, self.exp_id, binding_id, after_position, limit + 1)
        if binding_id is not None and not rows:
            raise ValueError('binding not found on this finding in this task')
        bindings = []
        for row in rows[:limit]:
            item = dict(row)
            content = item.pop('content')
            if snapshot_id(self.exp_id, item['source_kind'], item['source_id'], content) != item['snapshot_id']:
                raise ValueError('stored finding evidence snapshot integrity check failed')
            if binding_id is not None:
                item['content'] = content
            else:
                item['summary'] = ({key: content.get(key) for key in ('method','url','status')}
                                   if item['source_kind'] == 'traffic' else {'command': content.get('summary')})
            bindings.append(item)
        return {**finding_report_metadata(node['report_markdown'], node['evidence_version'], node['report_evidence_version']),
                'finding_id': finding_id, 'version': node['evidence_version'], 'bindings': bindings,
                'has_more': len(rows) > limit, 'next_after_position': bindings[-1]['position'] if len(rows) > limit else None}

    async def finding_evidence_export(self, finding_id):
        """Read a coherent full snapshot set for context/export, without source re-reads."""
        async with self.pool.acquire() as con:
            async with con.transaction():
                node = await self._finding_evidence_node(con, finding_id)
                rows = await con.fetch(
                    'SELECT b.id,b.snapshot_id,b.role,b.note,b.position,s.source_kind,s.source_id,s.content '
                    'FROM finding_evidence_bindings b JOIN finding_evidence_snapshots s ON s.id=b.snapshot_id '
                    'WHERE b.finding_id=$1 AND s.exploration_id=$2 ORDER BY b.position,b.id', finding_id, self.exp_id)
        bindings = [dict(row) for row in rows]
        for item in bindings:
            if snapshot_id(self.exp_id, item['source_kind'], item['source_id'], item['content']) != item['snapshot_id']:
                raise ValueError('stored finding evidence snapshot integrity check failed')
        return {**finding_report_metadata(node['report_markdown'], node['evidence_version'], node['report_evidence_version']),
                'finding_id': finding_id, 'version': node['evidence_version'], 'bindings': bindings,
                'report_markdown': node['report_markdown']}
