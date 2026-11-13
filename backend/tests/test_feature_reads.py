"""Operator read surfaces added for the missing UI modules: workspace listing + event paging.

Uses an isolated PostgreSQL schema when DREAM_TEST_PG_DSN is set (the Compose verify service).
"""
import os
import tempfile
import unittest
import uuid
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import asyncpg

from dream.config import CONFIG
from dream.events import EventReader
from dream.storage import Store
from dream.storage.db import _SCHEMA, _init_connection
from dream.application_reads import ApplicationReads


@unittest.skipUnless(os.environ.get('DREAM_TEST_PG_DSN'), 'set dedicated DREAM_TEST_PG_DSN')
class FeatureReadTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.schema = 'dream_feature_reads_' + uuid.uuid4().hex
        self.admin = await asyncpg.connect(os.environ['DREAM_TEST_PG_DSN'])
        await self.admin.execute(f'CREATE SCHEMA {self.schema}')
        self.pool = await asyncpg.create_pool(os.environ['DREAM_TEST_PG_DSN'], min_size=1, max_size=3,
            init=_init_connection, server_settings={'search_path': self.schema + ',public'})
        async with self.pool.acquire() as con:
            await con.execute(_SCHEMA)

    async def asyncTearDown(self):
        await self.pool.close()
        await self.admin.execute(f'DROP SCHEMA {self.schema} CASCADE')
        await self.admin.close()

    async def test_event_history_pages_backward(self):
        reader = EventReader(self.pool)
        for i in range(5):
            async with self.pool.acquire() as con:
                await con.execute("INSERT INTO task_events(id,transaction_id,exploration_id,kind,data) "
                                  "VALUES(nextval('task_event_sequence'),txid_current(),NULL,$1,'{}')", f'probe.{i}')
        latest = await reader.page(after_id=0, latest=True, limit=2)
        self.assertEqual(len(latest['events']), 2)
        self.assertTrue(latest['has_older'])
        # Newest-first slice, returned in ascending order for a log feed.
        self.assertLess(int(latest['events'][0]['id']), int(latest['events'][1]['id']))
        older = await reader.page(after_id=0, before_id=latest['next_before_id'], limit=3)
        self.assertTrue(older['events'])
        self.assertLess(int(older['events'][-1]['id']), int(latest['events'][0]['id']))
        forward = await reader.page(after_id=0, limit=100)
        self.assertIn('has_more', forward)
        self.assertTrue(int(forward['events'][-1]['id']) >= int(latest['events'][1]['id']))

    async def test_workspace_listing_and_missing_task(self):
        store = await Store.create_task(self.pool, 'feature reads workspace')
        reads = ApplicationReads(self.pool)
        with tempfile.TemporaryDirectory() as workdir:
            root = Path(workdir) / f'exp{store.exp_id}'
            (root / 'cmd-output').mkdir(parents=True)
            (root / 'cmd-output' / 'a.txt').write_text('hello')
            with patch('dream.config.CONFIG', replace(CONFIG, command_workdir=workdir)):
                listing = await reads.artifacts(store.exp_id)
            paths = [item['path'] for item in listing['items']]
            self.assertIn('cmd-output', paths)
            self.assertIn('cmd-output/a.txt', paths)
            file_item = next(item for item in listing['items'] if item['path'] == 'cmd-output/a.txt')
            self.assertFalse(file_item['is_dir'])
            self.assertEqual(file_item['size'], 5)
            # A task with no workspace yet lists empty rather than erroring.
            other = await Store.create_task(self.pool, 'no workspace')
            with patch('dream.config.CONFIG', replace(CONFIG, command_workdir=workdir)):
                empty = await reads.artifacts(other.exp_id)
            self.assertEqual(empty['items'], [])
            self.assertFalse(empty['truncated'])
        # Unknown task ids are rejected like the artifact file route.
        with self.assertRaises(ValueError):
            await reads.artifacts(9223372036854775807)


if __name__ == '__main__':
    unittest.main()
