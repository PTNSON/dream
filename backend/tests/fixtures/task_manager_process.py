"""Managed subprocess fixture: real owner/queue/CLI runner, local graph writes only."""
import asyncio
import functools
import os
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from dream import main as cli
from dream.storage.db import _init_connection
from dream import task_process
import asyncpg


async def create_pool(dsn):
    # Schema was bootstrapped by the parent; keep this fixture fast and isolated.
    return await asyncpg.create_pool(dsn, init=_init_connection, min_size=2, max_size=6)


async def decompose(store, *_):
    await store.add_goal('local fixture outcome')


class Engine:
    def __init__(self, store, *args, **kwargs): self.store = store
    async def run(self):
        await self.store.record_fact(0, 'committed local observation')
        if os.environ.get('DREAM_FIXTURE_WAIT') == '1':
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                if os.environ.get('DREAM_FIXTURE_IGNORE_CANCEL') != '1':
                    raise
                await asyncio.Event().wait()
        await self.store.set_status('achieved')


if __name__ == '__main__':
    run = functools.partial(task_process.run_admitted, grace_seconds=0.2)
    with patch.object(cli, '_decompose', decompose), patch.object(cli, 'Engine', Engine), \
            patch.object(cli, '_finish_task', return_value=None), patch.object(task_process, 'create_pool', create_pool), \
            patch.object(task_process, 'run_admitted', run):
        task_process.main()
