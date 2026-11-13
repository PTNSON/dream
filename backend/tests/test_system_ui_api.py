"""System UI read contracts, credential redaction and installed-skill confinement."""
from dataclasses import replace
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch
import httpx
from dream.registry import ProfileInput, MCPInput
import test_registry as registry_fixture

@unittest.skipUnless(os.environ.get('DREAM_TEST_PG_DSN'), 'dedicated PostgreSQL required')
class SystemUIAPITests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await registry_fixture.RegistryPostgresTests.asyncSetUp(self)
        from api.main import app
        app.state.pool = self.pool
        app.state.agent_runs = set()
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://fixture')
        self.addAsyncCleanup(self.client.aclose)
        self.stack.enter_context(patch.dict(os.environ, {'DREAM_API_TOKEN':'system-ui-test-token'}))

    def authenticate(self):
        self.client.headers['Authorization']='Bearer system-ui-test-token'

    async def test_catalog_has_actual_bindings_and_no_secret_values(self):
        self.assertEqual((await self.client.get('/api/system/catalog')).status_code,401)
        self.authenticate()
        await self.reg.profile(ProfileInput(key='system-fixture',name='Fixture',model='openai:fixture',api_key_env='PROFILE_FIXTURE_SECRET'))
        await self.reg.mcp(MCPInput(key='system-fixture',name='Fixture',transport='stdio',command='fixture',env_refs={'TOKEN':'MCP_FIXTURE_SECRET'}))
        config = replace(self.cfg,llm_api_key='HIDDEN_RUNTIME_CREDENTIAL',llm_base_url='https://user:password@provider.invalid/v1?secret=HIDDEN_QUERY')
        with patch('dream.config.CONFIG',config), patch.dict(os.environ,{'PROFILE_FIXTURE_SECRET':'HIDDEN_PROFILE_CREDENTIAL','MCP_FIXTURE_SECRET':'HIDDEN_MCP_CREDENTIAL'}):
            r=await self.client.get('/api/system/catalog')
        self.assertEqual(r.status_code,200,r.text)
        catalog=r.json()
        self.assertNotIn('HIDDEN_',r.text)
        self.assertNotIn('user:password',r.text)
        self.assertEqual(catalog['runtime']['base_url'],'https://provider.invalid/v1')
        self.assertTrue(catalog['runtime']['credential_configured'])
        self.assertTrue(catalog['profiles'][0]['credential_configured'])
        worker=next(a for a in catalog['agents'] if a['key']=='worker')
        current=await self.reg.get('worker')
        self.assertEqual(worker['tools'],current['tools'])
        self.assertEqual(worker['skills'],current['skills'])
        self.assertTrue(catalog['tools'][0]['input_schema'])
        self.assertIn('playwright-cli',[s['name'] for s in catalog['skills']])

    async def test_full_playwright_reference_and_authentication(self):
        self.assertEqual((await self.client.get('/api/skills/playwright-cli/file')).status_code,401)
        self.authenticate()
        with patch('dream.config.CONFIG',self.cfg):
            detail=await self.client.get('/api/skills/playwright-cli')
            self.assertEqual(detail.status_code,200,detail.text)
            refs=[f['path'] for f in detail.json()['files'] if f['path'].startswith('references/')]
            self.assertEqual(len(refs),9)
            r=await self.client.get('/api/skills/playwright-cli/file',params={'path':'references/storage-state.md'})
        self.assertEqual(r.status_code,200,r.text)
        self.assertIn('localStorage',r.json()['content'])
        self.assertNotIn('directory',detail.json())

    async def test_skill_file_listing_blocks_traversal_dependencies_and_symlinks(self):
        self.authenticate()
        root=Path(self.temp.name)/'skills'/'fixture';root.mkdir(parents=True)
        (root/'SKILL.md').write_text('---\nname: fixture\ndescription: Test package\n---\nInstructions',encoding='utf-8')
        (root/'.env').write_text('PRIVATE_FIXTURE_VALUE')
        (root/'scripts'/'node_modules').mkdir(parents=True)
        (root/'scripts'/'node_modules'/'dependency.js').write_text('Excluded dependency')
        (root/'large.txt').write_text('x'*200001)
        (root/'binary.bin').write_bytes(b'\xff\xfe')
        secret=Path(self.temp.name)/'outside.txt';secret.write_text('PRIVATE_FIXTURE_VALUE')
        if os.name!='nt':(root/'linked.txt').symlink_to(secret)
        cfg=replace(self.cfg,skills_dir=str(root.parent))
        with patch('dream.config.CONFIG',cfg):
            files=(await self.client.get('/api/skills/fixture')).json()['files']
            self.assertEqual({f['path'] for f in files},{'SKILL.md','large.txt','binary.bin','scripts'})
            for path in ('../../outside.txt',str(secret),'.env','linked.txt','scripts/node_modules/dependency.js'):
                r=await self.client.get('/api/skills/fixture/file',params={'path':path})
                self.assertEqual(r.status_code,400,r.text)
                self.assertNotIn('PRIVATE_FIXTURE_VALUE',r.text)
            self.assertEqual((await self.client.get('/api/skills/fixture/file',params={'path':'large.txt'})).status_code,413)
            self.assertEqual((await self.client.get('/api/skills/fixture/file',params={'path':'binary.bin'})).status_code,415)
            self.assertEqual((await self.client.get('/api/skills/missing')).status_code,404)
