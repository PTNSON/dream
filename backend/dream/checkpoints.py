"""Asyncpg-backed LangGraph saver. Full snapshots, no pickle fallback or log replay."""
from importlib.metadata import version

from langgraph.checkpoint.base import BaseCheckpointSaver, CheckpointTuple, WRITES_IDX_MAP, get_checkpoint_metadata

LIBRARY_VERSION = '|'.join(f'{name}={version(name)}' for name in ('langgraph', 'langgraph-checkpoint', 'langchain-core'))


class PostgresCheckpointSaver(BaseCheckpointSaver):
    def __init__(self, store):
        super().__init__()
        self.store = store

    def _config(self, thread, ns, cid):
        return {'configurable': {'thread_id': thread, 'checkpoint_ns': ns, 'checkpoint_id': cid}}

    async def aget_tuple(self, config):
        c = config['configurable']
        thread, ns = c['thread_id'], c.get('checkpoint_ns', '')
        async with self.store.pool.acquire() as con:
            row = await con.fetchrow(
                'SELECT * FROM agent_checkpoints WHERE exploration_id=$1 AND thread_id=$2 AND namespace=$3 '
                'AND ($4::text IS NULL OR checkpoint_id=$4) ORDER BY checkpoint_id DESC LIMIT 1',
                self.store.exp_id, thread, ns, c.get('checkpoint_id'))
            if not row:
                return None
            if row['library_version'] != LIBRARY_VERSION:
                raise ValueError('checkpoint LangGraph version differs; do not replay with a different runtime')
            writes = await con.fetch(
                'SELECT task_id,channel,value_type,value FROM agent_checkpoint_writes '
                'WHERE exploration_id=$1 AND thread_id=$2 AND namespace=$3 AND checkpoint_id=$4 '
                'ORDER BY task_path,task_id,write_index', self.store.exp_id, thread, ns, row['checkpoint_id'])
        return CheckpointTuple(
            config=self._config(thread, ns, row['checkpoint_id']),
            checkpoint=self.serde.loads_typed((row['checkpoint_type'], bytes(row['checkpoint']))),
            metadata=self.serde.loads_typed((row['metadata_type'], bytes(row['metadata']))),
            parent_config=self._config(thread, ns, row['parent_id']) if row['parent_id'] else None,
            pending_writes=[(w['task_id'], w['channel'], self.serde.loads_typed((w['value_type'], bytes(w['value'])))) for w in writes])

    async def aput(self, config, checkpoint, metadata, new_versions):
        c = config['configurable']
        kind, value = self.serde.dumps_typed(checkpoint)
        mkind, mvalue = self.serde.dumps_typed(get_checkpoint_metadata(config, metadata))
        async with self.store.pool.acquire() as con:
            await con.execute(
                'INSERT INTO agent_checkpoints VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10) '
                'ON CONFLICT(exploration_id,thread_id,namespace,checkpoint_id) DO UPDATE SET '
                'checkpoint_type=EXCLUDED.checkpoint_type,checkpoint=EXCLUDED.checkpoint, '
                'metadata_type=EXCLUDED.metadata_type,metadata=EXCLUDED.metadata',
                self.store.exp_id, c['thread_id'], c.get('checkpoint_ns', ''), checkpoint['id'],
                c.get('checkpoint_id'), LIBRARY_VERSION, kind, value, mkind, mvalue)
        return self._config(c['thread_id'], c.get('checkpoint_ns', ''), checkpoint['id'])

    async def aput_writes(self, config, writes, task_id, task_path=''):
        c = config['configurable']
        async with self.store.pool.acquire() as con:
            async with con.transaction():
                for index, (channel, value) in enumerate(writes):
                    index = WRITES_IDX_MAP.get(channel, index)
                    kind, blob = self.serde.dumps_typed(value)
                    conflict = ('DO UPDATE SET channel=EXCLUDED.channel,value_type=EXCLUDED.value_type,value=EXCLUDED.value'
                                if index < 0 else 'DO NOTHING')
                    await con.execute(
                        'INSERT INTO agent_checkpoint_writes VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10) '
                        'ON CONFLICT(exploration_id,thread_id,namespace,checkpoint_id,task_id,write_index) ' + conflict,
                        self.store.exp_id, c['thread_id'], c.get('checkpoint_ns', ''), c['checkpoint_id'],
                        task_id, index, task_path, channel, kind, blob)

    async def alist(self, config, *, filter=None, before=None, limit=None):
        c = (config or {}).get('configurable', {})
        async with self.store.pool.acquire() as con:
            rows = await con.fetch(
                'SELECT thread_id,namespace,checkpoint_id FROM agent_checkpoints WHERE exploration_id=$1 '
                'AND ($2::text IS NULL OR thread_id=$2) AND ($3::text IS NULL OR namespace=$3) '
                'AND ($4::text IS NULL OR checkpoint_id<$4) ORDER BY checkpoint_id DESC',
                self.store.exp_id, c.get('thread_id'), c.get('checkpoint_ns'),
                (before or {}).get('configurable', {}).get('checkpoint_id'))
        count = 0
        for row in rows:
            if limit is not None and count >= limit:
                break
            item = await self.aget_tuple(self._config(row['thread_id'], row['namespace'], row['checkpoint_id']))
            if item and all(item.metadata.get(k) == v for k, v in (filter or {}).items()):
                count += 1
                yield item

    async def adelete_thread(self, thread_id):
        async with self.store.pool.acquire() as con:
            async with con.transaction():
                for table in ('agent_checkpoint_writes', 'agent_checkpoints'):
                    await con.execute(f'DELETE FROM {table} WHERE exploration_id=$1 AND thread_id=$2',
                                      self.store.exp_id, thread_id)
