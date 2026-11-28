"""Cross-task finding browsing against real saved graph fixtures."""
import os
import unittest
from unittest.mock import patch

import httpx

from dream.storage import Store
import test_registry as fixture


@unittest.skipUnless(os.environ.get('DREAM_TEST_PG_DSN'), 'dedicated PostgreSQL required')
class FindingsReadTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await fixture.RegistryPostgresTests.asyncSetUp(self)
        await self.store.add_task_scope('url', 'https://example.test')
        target = (await self.store.campaign_target())['id']
        self.exposure = (await self.store.add_exposure(target, 'https://example.test/item', asset_type='endpoint'))['id']
        self.iid = await self.store.add_intent('Review saved application settings', exposure_id=self.exposure)
        from api.main import app
        app.state.pool = self.pool
        self.enterContext(patch.dict(os.environ, {'DREAM_API_TOKEN': 'findings-test'}))
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url='http://fixture',
        ))

    async def test_authenticated_filters_groups_exposure_and_detail(self):
        self.assertEqual((await self.client.get('/api/findings')).status_code, 401)
        self.client.headers['Authorization'] = 'Bearer findings-test'
        primary = await self.store.report_finding(
            self.iid, 'Saved observation 100%', 'Review the configuration.', ' HIGH ',
        )
        other = await Store.create_task(self.pool, 'Separate workstream')
        secondary = await other.report_finding(None, 'Second observation', severity='info')
        private = await Store.create_task(self.pool, 'Private conversation')
        hidden = await private.report_finding(None, 'Conversation-only observation', severity='critical')
        async with self.pool.acquire() as con:
            await con.execute('UPDATE explorations SET conversation_only=true WHERE id=$1', private.exp_id)
            await con.execute("UPDATE exploration_nodes SET state='dismissed' WHERE id=$1", secondary)
            await con.execute("UPDATE exploration_nodes SET payload=payload || '{\"category\":\"Configuration\"}' WHERE id=$1", primary)

        meta = (await self.client.get('/api/findings/meta')).json()
        self.assertEqual(meta['total'], 2)
        self.assertEqual(meta['severity']['high'], 1)
        self.assertEqual(meta['state'], {'confirmed': 1, 'dismissed': 1})
        response = await self.client.get('/api/findings', params={'limit': 1})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['items'][0]['id'], str(primary))
        self.assertTrue(response.json()['has_more'])
        latest = (await self.client.get('/api/findings', params={'limit':1, 'order':'latest'})).json()
        self.assertEqual(latest['items'][0]['id'], str(secondary))
        filtered = (await self.client.get('/api/findings', params={'q':'%', 'category':'Configuration'})).json()
        self.assertEqual([row['id'] for row in filtered['items']], [str(primary)])
        groups = (await self.client.get('/api/findings/groups', params={'state':'dismissed'})).json()
        self.assertEqual([row['id'] for row in groups['items']], [str(other.exp_id)])

        filtered = (await self.client.get('/api/findings', params={'exposure_id': self.exposure})).json()
        self.assertEqual([row['id'] for row in filtered['items']], [str(primary)])
        self.assertEqual(filtered['items'][0]['exposure']['identifier'], 'https://example.test/item')
        exported = (await self.client.get('/api/findings/export', params={'unlinked':True})).json()
        self.assertEqual([row['id'] for row in exported['items']], [str(secondary)])

        detail = (await self.client.get('/api/findings/' + str(primary))).json()
        self.assertEqual(detail['from_intent'], str(self.iid))
        self.assertEqual((detail['exposure']['id'], detail['exposure']['test_status']), (str(self.exposure), 'exploited'))
        self.assertEqual((await self.client.get('/api/findings/' + str(self.iid))).status_code, 404)
        self.assertEqual((await self.client.get('/api/findings/' + str(hidden))).status_code, 404)
