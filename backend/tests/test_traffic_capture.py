"""Lossless capture, body isolation, preserved proof and real loopback MITM tests."""
import asyncio
import base64
import gzip
import hashlib
import importlib.util
import json
import os
import ssl
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import asyncpg
import httpx
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from api.data import router as data_router
from api.traffic import router as traffic_router
from dream import proxy
from dream.graph_reader import GraphNotFound
from dream.storage import Store
from dream.storage.db import _SCHEMA, _init_connection
from dream.traffic import body_capture, search_host, traffic_filter, validate_range


class TrafficHelperTests(unittest.TestCase):
    def test_host_port_validation_and_literal_search(self):
        self.assertEqual(search_host('https://Example.test:8443/path'), ('example.test',8443))
        self.assertEqual(search_host('[::1]:8080'), ('::1',8080))
        for value in ('', 'http://user:pass@example.test', 'bad:99999', 'file:///tmp/x'):
            with self.assertRaises(ValueError): search_host(value)
        where,args = traffic_filter(1, host='example.test:8443', body_contains='_%', status='4xx')
        self.assertIn('host=$2',where)
        self.assertIn('%\\_\\%%',args)
        for offset,length in ((-1,1),(True,2),(0,8193),(2**31,1)):
            with self.assertRaises(ValueError): validate_range('response',offset,length)

    def test_binary_and_large_unicode_have_exact_pointers(self):
        for body,ct in ((b'\x00\xff'*200000,'application/octet-stream'), ('đ'*200000,'text/plain')):
            raw = body.encode() if isinstance(body,str) else body
            meta,preview,index = body_capture(raw,ct)
            self.assertEqual(meta['sha256'],hashlib.sha256(raw).hexdigest())
            self.assertTrue(meta['preview_only'])
            self.assertLess(len(preview),8193)
            self.assertEqual(bool(index),isinstance(body,str))


class TrafficFixture:
    async def asyncSetUp(self):
        self.schema = 'dream_traffic_' + uuid.uuid4().hex
        self.admin = await asyncpg.connect(os.environ['DREAM_TEST_PG_DSN'])
        self.addAsyncCleanup(self.admin.close)
        await self.admin.execute(f'CREATE SCHEMA "{self.schema}"')
        self.addAsyncCleanup(self.admin.execute,f'DROP SCHEMA "{self.schema}" CASCADE')
        self.pool = await asyncpg.create_pool(os.environ['DREAM_TEST_PG_DSN'],init=_init_connection,min_size=2,max_size=6,
                                             server_settings={'search_path':f'"{self.schema}",pg_catalog'})
        self.addAsyncCleanup(self.pool.close)
        async with self.pool.acquire() as con:
            await con.execute(_SCHEMA)
            await con.execute(_SCHEMA)
        self.store = await Store.create_task(self.pool,'local traffic test')
        self.other = await Store.create_task(self.pool,'unrelated local task')

    async def record(self, body=b'ok', url='https://example.test:8443/path', status=200, store=None):
        return await (store or self.store).record_evidence('POST',url,status,
            {'headers':{'Content-Type':'text/plain'},'body':'request content'},
            {'headers':{'Content-Type':'application/octet-stream' if b'\x00' in body else 'text/plain'},
             'header_pairs':[['Set-Cookie','a=1'],['Set-Cookie','b=2']],
             'body':body.decode('utf-8',errors='replace')},
            request_body=b'request content',response_body=body)


@unittest.skipUnless(os.environ.get('DREAM_TEST_PG_DSN'),'dedicated PostgreSQL required')
class TrafficPostgresTests(TrafficFixture, unittest.IsolatedAsyncioTestCase):
    async def test_full_large_and_binary_bodies_search_dedup_and_isolation(self):
        body = ('đ'*160000 + 'ONLY_AT_THE_END').encode()
        first = await self.record(body)
        await self.record(body)
        row = await self.store.get_evidence(first)
        self.assertTrue(row['response']['capture']['preview_only'])
        self.assertEqual(row['response']['header_pairs'][1],['Set-Cookie','b=2'])
        self.assertEqual(await self.store.traffic_body_bytes(first,'response'),body)
        found = await self.store.search_evidence(host='example.test:8443',body_contains='ONLY_AT_THE_END')
        self.assertEqual(len(found),2)
        self.assertIsInstance(found[0]['id'],int)  # Existing finding-ref tool contract.
        self.assertFalse(await self.store.search_evidence(host='example.test:443'))
        sha = row['response']['capture']['sha256']
        chunk = await self.store.traffic_blob(sha,len(body)-20,20)
        self.assertEqual(base64.b64decode(chunk['base64']),body[-20:])
        with self.assertRaisesRegex(ValueError,'not found'): await self.other.traffic_blob(sha)
        binary = b'\x00\xff\x80'*100000
        bid = await self.record(binary)
        self.assertEqual(await self.store.traffic_body_bytes(bid,'response'),binary)
        async with self.pool.acquire() as con:
            self.assertEqual(await con.fetchval('SELECT count(*) FROM traffic_bodies'),3)

    async def test_filters_pagination_status_size_and_legacy_upgrade(self):
        ids = [await self.record(b'x'*n,status=400+n) for n in range(1,5)]
        await self.record(b'neighbour',url='https://example.test.evil/path')
        page = await self.store.traffic_page(host='example.test',status='4xx',sort='size',order='desc',page=0,limit=2)
        self.assertEqual(page['total'],4)
        self.assertEqual([int(r['id']) for r in page['traffic']],ids[::-1][:2])
        self.assertEqual(page['traffic'][0]['content_type'],'text/plain')
        self.assertTrue(page['has_more'])
        next_page = await self.store.traffic_page(host='example.test',status='4xx',sort='size',order='desc',page=1,limit=2)
        self.assertEqual([int(r['id']) for r in next_page['traffic']],ids[::-1][2:])
        async with self.pool.acquire() as con:
            legacy = await con.fetchval("INSERT INTO evidence(exploration_id,method,url,response) VALUES($1,'GET','https://[::1]:8443/old',$2) RETURNING id",
                self.store.exp_id,{'body':'legacy stored content'})
            await con.execute(_SCHEMA)
        old = await self.store.search_evidence(host='[::1]:8443',query='legacy')
        self.assertEqual(old[0]['id'],legacy)
        self.assertEqual(await self.store.traffic_body_bytes(legacy,'response'),b'legacy stored content')

    async def test_cleanup_keeps_pinned_proof_and_exact_host_boundaries(self):
        eid = await self.record(b'\x00complete proof'*30000)
        neighbor = await self.record(url='https://example.test.evil/path')
        intent = await self.store.add_intent('local verification')
        finding = await self.store.report_finding(intent,'local proof',traffic_refs=[{'traffic_id':eid}])
        saved = await self.store.get_finding_evidence(finding)
        binding = saved['bindings'][0]['id']
        snapshot = await self.store.get_finding_evidence(finding,binding)
        sha = snapshot['bindings'][0]['content']['response']['capture']['sha256']
        self.assertEqual((await self.store.delete_traffic_hosts(['example.test:8443']))['deleted'],1)
        self.assertIsNone(await self.store.get_evidence(eid))
        self.assertIsNotNone(await self.store.get_evidence(neighbor))
        self.assertEqual(base64.b64decode((await self.store.traffic_blob(sha,length=15))['base64']),b'\x00complete proof')
        snapshot_again = await self.store.get_finding_evidence(finding,binding)
        self.assertEqual(snapshot_again['bindings'][0]['snapshot_id'],snapshot['bindings'][0]['snapshot_id'])

    async def test_http_api_download_har_auth_and_task_isolation(self):
        binary = b'\x00\xffbytes\r\n'*40000
        eid = await self.record(binary)
        foreign = await self.record(b'private other task',store=self.other)
        app = FastAPI(); app.state.pool = self.pool
        app.include_router(data_router); app.include_router(traffic_router)
        app.add_exception_handler(ValueError,lambda r,e: JSONResponse({'detail':str(e)},status_code=400))
        app.add_exception_handler(GraphNotFound,lambda r,e: JSONResponse({'detail':str(e)},status_code=404))
        with patch.dict(os.environ,{'DREAM_API_TOKEN':'traffic-test-only'}):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
                self.assertEqual((await client.get('/api/traffic')).status_code,401)
                client.headers['Authorization']='Bearer traffic-test-only'
                route=f'/api/tasks/{self.store.exp_id}/traffic/{eid}/body'
                download=await client.get(route+'?download=true')
                self.assertEqual(download.content,binary)
                self.assertIn('attachment',download.headers['content-disposition'])
                raw=await client.get(route+'?download=true&raw=true')
                self.assertTrue(raw.content.endswith(binary))
                self.assertEqual(raw.content.count(b'Set-Cookie:'),2)
                self.assertEqual((await client.get(route+'?offset=-1')).status_code,400)
                self.assertEqual((await client.get(f'/api/tasks/{self.store.exp_id}/traffic/{foreign}/body')).status_code,404)
                har=(await client.get(f'/api/traffic/export?task_id={self.store.exp_id}')).json()['log']
                self.assertEqual(len(har['entries']),1)
                self.assertIn('T',har['entries'][0]['startedDateTime'])
                self.assertEqual(base64.b64decode(har['entries'][0]['response']['content']['text']),binary)
                self.assertEqual(len(har['entries'][0]['response']['headers']),2)
                filtered=(await client.get(f'/api/traffic/export?task_id={self.store.exp_id}&method=POST&status=200')).json()['log']
                self.assertEqual(len(filtered['entries']),1)
                empty=(await client.get(f'/api/traffic/export?task_id={self.store.exp_id}&status=404')).json()['log']
                self.assertEqual(len(empty['entries']),0)
                sized=(await client.get(f'/api/traffic/export?task_id={self.store.exp_id}&resp_max=1')).json()['log']
                self.assertEqual(len(sized['entries']),0)
                page=(await client.get('/api/traffic?sort=size&order=desc')).json()
                self.assertEqual(page['total'],2)
                self.assertEqual((await client.request('DELETE',f'/api/traffic/hosts?task_id={self.store.exp_id}',
                    json={'hosts':['example.test']})).status_code,200)
                self.assertIsNotNone(await self.other.get_evidence(foreign))

    async def test_http_api_bind_unbind_and_snapshot_body(self):
        eid = await self.record(b'pinned proof bytes')
        intent = await self.store.add_intent('local verification')
        finding = await self.store.report_finding(intent,'local proof')
        foreign_finding = await self.other.report_finding(await self.other.add_intent('x'),'x')
        app = FastAPI(); app.state.pool = self.pool
        app.include_router(data_router); app.include_router(traffic_router)
        app.add_exception_handler(ValueError,lambda r,e: JSONResponse({'detail':str(e)},status_code=400))
        app.add_exception_handler(GraphNotFound,lambda r,e: JSONResponse({'detail':str(e)},status_code=404))
        with patch.dict(os.environ,{'DREAM_API_TOKEN':'traffic-test-only'}):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
                client.headers['Authorization']='Bearer traffic-test-only'
                base=f'/api/tasks/{self.store.exp_id}/findings/{finding}/evidence'
                bound=await client.post(base,json={'traffic_refs':[{'traffic_id':eid,'role':'proof','note':'manual link'}]})
                self.assertEqual(bound.status_code,200)
                self.assertEqual(bound.json()['added'],1)
                again=await client.post(base,json={'traffic_refs':[{'traffic_id':eid}]})
                self.assertEqual(again.status_code,200)
                self.assertEqual(again.json()['added'],0)  # Existing snapshot link deduplicated.
                wrong_task=await client.post(f'/api/tasks/{self.store.exp_id}/findings/{foreign_finding}/evidence',
                    json={'traffic_refs':[{'traffic_id':eid}]})
                self.assertEqual(wrong_task.status_code,400)
                listing=(await client.get(base)).json()
                self.assertEqual(len(listing['bindings']),1)
                binding_id=listing['bindings'][0]['id']
                self.assertEqual(listing['bindings'][0]['role'],'proof')
                body=await client.get(base+f'/{binding_id}/body')
                self.assertEqual(body.status_code,200)
                self.assertEqual(base64.b64decode(body.json()['base64']),b'pinned proof bytes')
                removed=await client.delete(base+f'/{binding_id}')
                self.assertEqual(removed.status_code,200)
                self.assertEqual((await client.get(base)).json()['bindings'],[])
                self.assertEqual((await client.delete(base+f'/{binding_id}')).status_code,400)

    async def test_http_api_resend_records_and_enforces_scope(self):
        seen=[]
        async def serve(reader,writer):
            try:
                head=await reader.readuntil(b'\r\n\r\n')
                length=0
                for line in head.split(b'\r\n'):
                    if line.lower().startswith(b'content-length:'):
                        length=int(line.split(b':',1)[1])
                body=await reader.readexactly(length) if length else b''
                seen.append(head+body)
                if b' /redirect' in head.split(b'\r\n')[0]:
                    writer.write(f'HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1:{port+1}/blocked\r\n'
                                 'Content-Length: 0\r\nConnection: close\r\n\r\n'.encode())
                else:
                    payload=b'echo:'+head.split(b'\r\n')[0].split(b' ')[1]+b':'+body
                    writer.write('HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n'
                                 f'Content-Length: {len(payload)}\r\nConnection: close\r\n\r\n'.encode()+payload)
                await writer.drain()
            finally:
                writer.close(); await writer.wait_closed()
        server=await asyncio.start_server(serve,'127.0.0.1',0)
        async def close():server.close();await server.wait_closed()
        self.addAsyncCleanup(close)
        port=server.sockets[0].getsockname()[1]
        await self.store.add_task_scope('url',f'http://127.0.0.1:{port}')
        app=FastAPI(); app.state.pool=self.pool
        app.include_router(traffic_router)
        app.add_exception_handler(ValueError,lambda r,e: JSONResponse({'detail':str(e)},status_code=400))
        app.add_exception_handler(GraphNotFound,lambda r,e: JSONResponse({'detail':str(e)},status_code=404))
        with patch.dict(os.environ,{'DREAM_API_TOKEN':'traffic-test-only'}):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
                client.headers['Authorization']='Bearer traffic-test-only'
                route=f'/api/tasks/{self.store.exp_id}/traffic/resend'
                sent=await client.post(route,json={'method':'PUT','url':f'http://127.0.0.1:{port}/echo',
                    'headers':[['X-Test','abc'],['X-Test','def']],'body':'payload body'})
                self.assertEqual(sent.status_code,200)
                result=sent.json()
                self.assertEqual(result['status'],200)
                self.assertEqual(result['body'],'echo:/echo:payload body')
                self.assertIsNotNone(result['evidence_id'])
                self.assertIn(b'PUT /echo HTTP/1.1',seen[0])
                self.assertIn(b'X-Test: abc',seen[0])
                self.assertIn(b'X-Test: def',seen[0])
                self.assertTrue(seen[0].endswith(b'payload body'))
                row=await self.store.get_evidence(result['evidence_id'])
                self.assertEqual(row['method'],'PUT')
                self.assertIn(['x-test','abc'],row['request']['header_pairs'])
                self.assertIn(['x-test','def'],row['request']['header_pairs'])
                self.assertEqual(await self.store.traffic_body_bytes(result['evidence_id'],'response'),
                                 b'echo:/echo:payload body')
                out=await client.post(route,json={'method':'GET','url':f'http://127.0.0.1:{port+1}/x'})
                self.assertEqual(out.status_code,400)
                self.assertIn('outside the registered task scope',out.json()['detail'])
                redirect=await client.post(route,json={'method':'GET','url':f'http://127.0.0.1:{port}/redirect'})
                self.assertEqual(redirect.status_code,400)  # Redirect hop checked before send.
                self.assertIn('outside the registered task scope',redirect.json()['detail'])
                bad=await client.post(route,json={'method':'GET','url':f'http://127.0.0.1:{port}/x',
                                                  'headers':[['Bad Header','x']]})
                self.assertEqual(bad.status_code,400)
                missing=await client.post('/api/tasks/999999999/traffic/resend',
                                          json={'method':'GET','url':'http://127.0.0.1:1/'})
                self.assertEqual(missing.status_code,404)

    async def test_concurrent_capture_and_cleanup_preserve_references(self):
        async def capture():
            for _ in range(8): await self.record(b'same body')
        async def clean():
            for _ in range(4): await self.store.delete_traffic_hosts(['example.test'])
        await asyncio.gather(capture(),capture(),clean())
        async with self.pool.acquire() as con:
            broken = await con.fetchval('SELECT count(*) FROM evidence e LEFT JOIN traffic_bodies b '
                                       'ON b.sha256=e.response_body_sha WHERE b.sha256 IS NULL')
        self.assertEqual(broken,0)


@unittest.skipUnless(os.environ.get('DREAM_TEST_PG_DSN') and importlib.util.find_spec('mitmproxy'),
                     'dedicated PostgreSQL and mitmproxy required')
class TrafficMitmTests(TrafficFixture, unittest.IsolatedAsyncioTestCase):
    async def test_http_upstream_chain_uses_configured_local_proxy(self):
        from dataclasses import replace
        from dream.config import CONFIG
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        seen=[]
        async def upstream(reader,writer):
            try:
                seen.append(await reader.readuntil(b'\r\n\r\n'))
                writer.write(b'HTTP/1.1 200 OK\r\nContent-Length: 13\r\nConnection: close\r\n\r\nfrom upstream')
                await writer.drain()
            finally:writer.close();await writer.wait_closed()
        server=await asyncio.start_server(upstream,'127.0.0.1',0)
        async def close():server.close();await server.wait_closed()
        self.addAsyncCleanup(close)
        port=server.sockets[0].getsockname()[1]
        await self.store.add_task_scope('url','http://127.0.0.1:1')
        with patch('dream.config.CONFIG',replace(CONFIG,proxy_upstream=f'http://127.0.0.1:{port}')):
            env=await proxy.start_proxy(self.store,0,temp.name)
        self.addAsyncCleanup(proxy.stop_proxy)
        async with httpx.AsyncClient(proxy=env['_URL'],trust_env=False) as client:
            result=await client.get('http://127.0.0.1:1/upstream-check')
        self.assertEqual(result.text,'from upstream')
        self.assertIn(b'http://127.0.0.1:1/upstream-check',seen[0])
        self.assertEqual((await self.store.traffic_page())['total'],1)

    async def test_passthrough_fails_open_without_capture_and_scope_stays_enforced(self):
        from types import SimpleNamespace
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID
        import ipaddress
        from mitmproxy.proxy.layers.http import HttpErrorHook
        temp=tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        subject=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'localhost')])
        cert=(x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
              .serial_number(x509.random_serial_number()).not_valid_before(datetime.now(timezone.utc)-timedelta(days=1))
              .not_valid_after(datetime.now(timezone.utc)+timedelta(days=1))
              .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address('127.0.0.1'))]),False)
              .sign(key,hashes.SHA256()))
        certfile=Path(temp.name)/'target.crt'; keyfile=Path(temp.name)/'target.key'
        certfile.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        keyfile.write_bytes(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
        context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(certfile,keyfile)
        hits=[]
        async def serve(reader,writer):
            try:
                hits.append(await reader.readuntil(b'\r\n\r\n'))
                writer.write(b'HTTP/1.1 200 OK\r\nContent-Length: 7\r\nConnection: close\r\n\r\nreached')
                await writer.drain()
            finally:writer.close();await writer.wait_closed()
        server=await asyncio.start_server(serve,'127.0.0.1',0,ssl=context)
        async def close():server.close();await server.wait_closed()
        self.addAsyncCleanup(close)
        port=server.sockets[0].getsockname()[1]
        url=f'https://127.0.0.1:{port}'
        await self.store.add_task_scope('url',url)
        self.addCleanup(proxy._PASSTHROUGH.clear)  # Process-lifetime state; isolate other tests.
        env=await proxy.start_proxy(self.store,0,str(Path(temp.name)/'ca'))
        self.addAsyncCleanup(proxy.stop_proxy)
        trust=ssl.create_default_context(cafile=env['_CA'])
        async with httpx.AsyncClient(proxy=env['_URL'],verify=trust,trust_env=False) as client:
            self.assertEqual((await client.get(url+'/captured')).text,'reached')
        self.assertEqual((await self.store.traffic_page())['total'],1)
        self.assertEqual(len(hits),1)
        # A proxy-caused protocol error marks the host for passthrough.
        flow=SimpleNamespace(error='HTTP/2 protocol error: malformed frame',
                             request=SimpleNamespace(host='127.0.0.1',pretty_host='127.0.0.1'))
        await proxy._master.addons.trigger_event(HttpErrorHook(flow))
        self.assertIn('127.0.0.1',proxy._PASSTHROUGH)
        # A plain target-unreachable error must NOT mark the host.
        flow2=SimpleNamespace(error='Connection refused',
                              request=SimpleNamespace(host='other.test',pretty_host='other.test'))
        await proxy._master.addons.trigger_event(HttpErrorHook(flow2))
        self.assertNotIn('other.test',proxy._PASSTHROUGH)
        # Later requests are tunneled raw: they reach the target but are not captured.
        async with httpx.AsyncClient(proxy=env['_URL'],verify=False,trust_env=False) as client:
            self.assertEqual((await client.get(url+'/tunneled')).text,'reached')
        self.assertEqual(len(hits),2)
        self.assertEqual((await self.store.traffic_page())['total'],1)
        # Scope still blocks an out-of-scope tunnel even for a passthrough host.
        async with httpx.AsyncClient(proxy=env['_URL'],verify=False,trust_env=False) as client:
            try:
                result=await client.get(f'https://127.0.0.1:{port+1}/blocked')
                self.assertEqual(result.status_code,403)
            except httpx.ProxyError:
                pass  # CONNECT refused before opening a tunnel.
        self.assertEqual(len(hits),2)

    async def test_real_https_gzip_binary_and_live_scope_revoke(self):
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID
        import ipaddress
        temp=tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        subject=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'localhost')])
        cert=(x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
              .serial_number(x509.random_serial_number()).not_valid_before(datetime.now(timezone.utc)-timedelta(days=1))
              .not_valid_after(datetime.now(timezone.utc)+timedelta(days=1))
              .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address('127.0.0.1'))]),False)
              .sign(key,hashes.SHA256()))
        certfile=Path(temp.name)/'target.crt'; keyfile=Path(temp.name)/'target.key'
        certfile.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        keyfile.write_bytes(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
        context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(certfile,keyfile)
        text=('hello '*12000+'END_MARKER').encode(); compressed=gzip.compress(text)
        binary=b'\x00\xfftarget-bytes'*30000; hits=[]
        async def serve(reader,writer):
            try:
                headers=await reader.readuntil(b'\r\n\r\n');hits.append(headers)
                is_binary=b'/binary' in headers.split(b'\r\n')[0]
                data=binary if is_binary else compressed
                head=(b'Content-Type: application/octet-stream\r\n' if is_binary else
                      b'Content-Type: text/plain\r\nContent-Encoding: gzip\r\n')
                writer.write(b'HTTP/1.1 200 OK\r\n'+head+b'Set-Cookie: a=1\r\nSet-Cookie: b=2\r\n'+
                             f'Content-Length: {len(data)}\r\nConnection: close\r\n\r\n'.encode()+data)
                await writer.drain()
            finally:writer.close();await writer.wait_closed()
        server=await asyncio.start_server(serve,'127.0.0.1',0,ssl=context)
        async def close():server.close();await server.wait_closed()
        self.addAsyncCleanup(close)
        url=f'https://127.0.0.1:{server.sockets[0].getsockname()[1]}'
        await self.store.add_task_scope('url',url)
        env=await proxy.start_proxy(self.store,0,str(Path(temp.name)/'ca'))
        self.addAsyncCleanup(proxy.stop_proxy)
        trust=ssl.create_default_context(cafile=env['_CA'])
        async with httpx.AsyncClient(proxy=env['_URL'],verify=trust,trust_env=False) as client:
            self.assertEqual((await client.get(url+'/gzip')).content,text)
            self.assertEqual((await client.get(url+'/binary')).content,binary)
            flows=(await self.store.traffic_page())['traffic']
            gzip_flow=next(f for f in flows if f['url'].endswith('/gzip'))
            binary_flow=next(f for f in flows if f['url'].endswith('/binary'))
            self.assertEqual(await self.store.traffic_body_bytes(int(gzip_flow['id']),'response'),compressed)
            self.assertEqual(await self.store.traffic_body_bytes(int(binary_flow['id']),'response'),binary)
            self.assertTrue(await self.store.search_evidence(body_contains='END_MARKER'))
            # Operator revokes the campaign target's scope mid-run; the proxy must refuse from now on.
            await self.store.set_asm_target_scope((await self.store.campaign_target())['id'], [])
            try:
                result=await client.get(url+'/blocked')
                self.assertEqual(result.status_code,403)
            except httpx.ProxyError:
                pass  # CONNECT refused before opening a tunnel.
            self.assertEqual(len(hits),2)
