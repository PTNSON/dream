"""ASM recon V2: OpenAPI parsing, passive header analysis, vuln-scan signals, scheduled scans.

No network: fake fetch / fake tool runners; the scope gate uses a real mitmproxy on loopback only.
DB parts use DREAM_TEST_PG_DSN."""
import asyncio
import importlib.util
import json
import os
import sys
import tempfile
import unittest
import uuid
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from urllib.parse import urlsplit

import asyncpg
import httpx

from dream.asm import openapi, vulnscan
from dream.asm.headers import hygiene_factors, waf_names
from dream.asm.prescan import run_prescan
from dream.asm.profiles import VulnScan, load_profile, parse_profile
from dream.asm.scanner import scan_surface
from dream.asm.schedule import claim_due
from dream.asm.scoring import score_exposure
from dream.config import CONFIG
from dream.scope import ScopePolicy, ScopeRule
from dream.storage import Store
from dream.storage.db import _SCHEMA, _init_connection

BASE = "http://juice:3000"
INDEX = '<html><app-root></app-root><script src="main.js"></script></html>'
SWAGGER2 = {"swagger": "2.0", "basePath": "/api", "paths": {
    "/Users/{id}": {"parameters": [{"name": "id", "in": "path"}],
                    "get": {"security": [{"bearer": []}]},
                    "put": {"parameters": [{"name": "body", "in": "body",
                                            "schema": {"properties": {"email": {}, "role": {}}}},
                                           {"name": "Authorization", "in": "header"}]}},
    "/login": {"post": {}}}}
OAS3 = {"openapi": "3.0.0", "servers": [{"url": "https://evil.example/v1"}], "security": [{"k": []}], "paths": {
    "/orders": {"post": {"requestBody": {"content": {"application/json": {
        "schema": {"properties": {"items": {}, "coupon": {}}}}}}, "security": []},
                "get": {"parameters": [{"name": "page", "in": "query"}]}}}}
JUICE_INIT = ('window.onload = function() {\n  var options = {\n  "customOptions": {},\n  "swaggerDoc": '
              + json.dumps({"openapi": "3.0.0", "paths": {"/b2b/v2/orders": {"post": {
                  "requestBody": {"content": {"application/json": {"schema": {
                      "properties": {"cid": {}, "orderLinesData": {}}}}}}}}}})
              + ',\n  "customOptionsUrl": null\n};')


def nuclei_line(tid, severity, url):
    return json.dumps({"template-id": tid, "info": {"name": tid, "severity": severity}, "matched-at": url})


class OpenApiTests(unittest.TestCase):
    def test_swagger2_operations_params_and_auth(self):
        ops = {(o["path"], o["method"]): o for o in openapi.operations(SWAGGER2)}
        self.assertEqual(set(ops), {("/api/Users/{id}", "GET"), ("/api/Users/{id}", "PUT"), ("/api/login", "POST")})
        self.assertIs(ops[("/api/Users/{id}", "GET")]["auth_required"], True)
        self.assertIsNone(ops[("/api/login", "POST")]["auth_required"])  # undeclared is not "public"
        self.assertEqual(ops[("/api/Users/{id}", "PUT")]["params"], ["email", "id", "role"])  # no header params

    def test_oas3_off_origin_server_is_rebased_and_operation_security_overrides_global(self):
        ops = {(o["path"], o["method"]): o for o in openapi.operations(OAS3)}
        self.assertEqual(set(ops), {("/v1/orders", "POST"), ("/v1/orders", "GET")})
        self.assertEqual(ops[("/v1/orders", "POST")]["params"], ["coupon", "items"])
        self.assertIsNone(ops[("/v1/orders", "POST")]["auth_required"])
        self.assertIs(ops[("/v1/orders", "GET")]["auth_required"], True)

    def test_local_refs_are_resolved_and_remote_refs_ignored(self):
        doc = {"openapi": "3.0.0", "components": {
            "schemas": {"Order": {"allOf": [{"$ref": "#/components/schemas/Base"}, {"properties": {"cid": {}}}]},
                        "Base": {"properties": {"orderLinesData": {}}}},
            "parameters": {"Page": {"name": "page", "in": "query"}},
            "requestBodies": {"OrderBody": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Order"}}}}}},
            "paths": {"/orders": {"post": {"requestBody": {"$ref": "#/components/requestBodies/OrderBody"},
                                           "parameters": [{"$ref": "#/components/parameters/Page"},
                                                          {"$ref": "https://evil.example/p.json"}]}},
                      "/loop": {"post": {"requestBody": {"$ref": "#/components/requestBodies/Loop"}}}}}
        doc["components"]["requestBodies"]["Loop"] = {"$ref": "#/components/requestBodies/Loop"}
        ops = {o["path"]: o for o in openapi.operations(doc)}
        self.assertEqual(ops["/orders"]["params"], ["cid", "orderLinesData", "page"])
        self.assertEqual(ops["/loop"]["params"], [])  # self-reference stops, no hang

    def test_documents_are_detected_in_json_and_swagger_ui_init(self):
        self.assertIsNotNone(openapi.load_document(json.dumps(SWAGGER2)))
        self.assertEqual(set(openapi.load_document(JUICE_INIT)["paths"]), {"/b2b/v2/orders"})
        for junk in ("", "<html>", "{}", '{"paths": {}}', "[1,2]", '"swaggerDoc": {broken'):
            self.assertIsNone(openapi.load_document(junk), junk)


class HeaderTests(unittest.TestCase):
    def test_html_page_without_protections(self):
        resp = {"status": 200, "headers": {"Content-Type": "text/html", "Set-Cookie":
                "sid=1; Path=/, theme=dark; Expires=Wed, 21 Oct 2026 07:28:00 GMT; HttpOnly; SameSite=Lax"}}
        self.assertEqual(hygiene_factors("http://a/", resp),
                         ["missing_csp", "missing_xfo", "cookie_no_httponly", "cookie_no_samesite"])
        self.assertEqual(hygiene_factors("https://a/", resp)[2:4], ["missing_hsts", "cookie_no_httponly"])
        self.assertIn("cookie_no_secure", hygiene_factors("https://a/", resp))

    def test_protected_page_and_cors_and_errors(self):
        safe = {"status": 200, "headers": {"content-type": "text/html", "content-security-policy":
                "default-src 'self'; frame-ancestors 'none'", "strict-transport-security": "max-age=1"}}
        self.assertEqual(hygiene_factors("https://a/", safe), [])
        self.assertEqual(hygiene_factors("http://a/x", {"headers": {"Access-Control-Allow-Origin": "*"}}),
                         ["cors_wildcard"])
        creds = {"headers": {"access-control-allow-origin": "https://other.example",
                             "access-control-allow-credentials": "true"}}
        self.assertEqual(hygiene_factors("http://a/x", creds), ["cors_reflect_credentials"])
        own = {"headers": {"access-control-allow-origin": "http://a", "access-control-allow-credentials": "true"}}
        self.assertEqual(hygiene_factors("http://a/x", own), [])
        boom = {"status": 500, "body": "Error: x\n    at Object.handler (/app/routes/search.js:22:5)"}
        self.assertEqual(hygiene_factors("http://a/x", boom), ["verbose_error"])
        self.assertEqual(hygiene_factors("http://a/x", {"status": 200, "body": boom["body"]}), [])

    def test_waf_fingerprints(self):
        self.assertEqual(waf_names({"headers": {"CF-RAY": "1", "Server": "cloudflare"}}), {"WAF:Cloudflare"})
        self.assertEqual(waf_names({"headers": {"Set-Cookie": "BIGipServerpool=1"}}), {"WAF:F5 BIG-IP"})
        self.assertEqual(waf_names({"headers": {"Server": "nginx"}}), set())


class ScoringTests(unittest.TestCase):
    def score(self, **kw):
        return score_exposure(asset_type="endpoint", identifier="http://a/x", auth_required=None, params=[], **kw)

    def test_hygiene_is_capped_and_strongest_kept(self):
        base, _ = self.score()
        score, factors = self.score(hygiene=list(["missing_csp", "missing_xfo", "missing_hsts", "cors_wildcard",
                                                   "cookie_no_httponly", "cookie_no_secure", "cookie_no_samesite"]))
        self.assertEqual(score - base, 20)
        self.assertEqual(factors[1]["factor"], "cookie_flags:cookie_no_httponly,cookie_no_samesite,cookie_no_secure")
        score, _ = self.score(hygiene=["cors_reflect_credentials", "missing_csp"])
        self.assertEqual(score - base, 20)
        self.assertEqual(self.score(hygiene=["made_up"])[0], base)

    def test_signals_add_by_severity_with_cap(self):
        base, _ = self.score()
        one = [{"tool": "nuclei", "id": "a", "severity": "medium"}]
        score, factors = self.score(signals=one)
        self.assertEqual((score - base, factors[-1]["factor"]), (15, "signal:nuclei:a:medium"))
        many = one + [{"tool": "nuclei", "id": "b", "severity": "high"}, {"tool": "dalfox", "id": "c", "severity": "low"}]
        self.assertEqual(self.score(signals=many)[0] - base, 30)


class FakeSite:
    def __init__(self, pages):
        self.pages = {"/": (200, INDEX, {"Content-Type": "text/html"})} | pages
        self.requested = []

    async def __call__(self, method, url, follow_redirects=True):
        self.requested.append(url)
        status, body, headers = self.pages.get(urlsplit(url).path, (200, INDEX, {"Content-Type": "text/html"}))
        return {"status": status, "headers": headers, "body": body}


class ScannerTests(unittest.IsolatedAsyncioTestCase):
    async def test_api_doc_expands_to_methods_and_headers_are_recorded(self):
        site = FakeSite({"/api-docs/swagger-ui-init.js": (200, JUICE_INIT, {"Content-Type": "application/javascript"}),
                         "/api-docs": (200, "<html>swagger-ui</html>", {"Content-Type": "text/html", "cf-ray": "x"})})
        result = await scan_surface(BASE, load_profile(), site)
        items = {(urlsplit(i["url"]).path, i["method"]): i for i in result.items}
        order = items[("/b2b/v2/orders", "POST")]
        self.assertEqual((order["asset_type"], order["params"]), ("api_route", ["cid", "orderLinesData"]))
        self.assertIn("missing_csp", items[("/", "GET")]["hygiene"])
        self.assertIn("WAF:Cloudflare", items[("/api-docs", "GET")]["tech_stack"])
        self.assertTrue(all(u.startswith(BASE + "/") for u in site.requested))

    async def test_query_routes_in_js_keep_their_parameter_names(self):
        js = ("a=`${this.hostServer}/rest/products/search?q=${t}`;b=`./redirect?to=https://x`;c='/a/b?x=1&y=2';"
              "d=`${host}?client_id=${id}`;e='host:8080/x?evil=1';f=\"//api.other.example/v3/c/?key=1\"")
        site = FakeSite({"/main.js": (200, js, {"Content-Type": "application/javascript"})})
        items = {urlsplit(i["url"]).path: i for i in (await scan_surface(BASE, load_profile(), site)).items}
        self.assertEqual(items["/rest/products/search"]["params"], ["q"])
        self.assertEqual(items["/redirect"]["params"], ["to"])
        self.assertEqual(items["/a/b"]["params"], ["x", "y"])
        self.assertFalse([p for p in items if "other.example" in p])  # protocol-relative: not our route
        self.assertTrue(all(i["url"].startswith(BASE + "/") for i in items.values()))

    async def test_openapi_off_skips_doc_reads(self):
        site = FakeSite({"/api-docs": (200, json.dumps(SWAGGER2), {"Content-Type": "application/json"})})
        profile = replace(load_profile(), openapi=False)
        result = await scan_surface(BASE, profile, site)
        self.assertEqual({i["method"] for i in result.items}, {"GET"})


class ProfileTests(unittest.TestCase):
    def test_vuln_scan_block(self):
        self.assertIsNone(load_profile().vuln_scan)  # quick profile stays fast
        full = load_profile("full-api-tech-recon")
        self.assertEqual((full.vuln_scan.tools, full.vuln_scan.budget_seconds), (("nuclei", "dalfox", "crlfuzz"), 240))
        for block in ([], {"enabled": True, "tools": ["sqlmap"]}, {"enabled": True, "budget_seconds": 5},
                      {"enabled": True, "top_n": "9"}):
            with self.assertRaises(ValueError, msg=block):
                parse_profile("t", {"name": "t", "vuln_scan": block})
        self.assertIsNone(parse_profile("t", {"name": "t", "vuln_scan": {"enabled": False, "tools": ["x"]}}).vuln_scan)
        with self.assertRaises(ValueError):
            parse_profile("t", {"name": "t", "openapi": "yes"})


class _Proxy:
    def __init__(self, url):
        self.url = url

    async def __aenter__(self):
        return self.url

    async def __aexit__(self, *exc):
        return False


CFG = VulnScan(("nuclei", "dalfox", "crlfuzz"), top_n=5, rate_limit=10, budget_seconds=30)
EXPOSURES = [{"identifier": BASE + "/rest/products/search?q", "method": "GET", "params": ["q"], "exposure_score": 50},
             {"identifier": BASE + "/ftp", "method": "GET", "params": [], "exposure_score": 85}]


class VulnScanTests(unittest.IsolatedAsyncioTestCase):
    async def test_missing_binaries_and_missing_proxy_skip(self):
        result = await vulnscan.vuln_scan(None, BASE, CFG, EXPOSURES, which=lambda _: None)
        self.assertEqual((result["status"], result["reason"]), ("skipped", "no scanner binary installed"))
        runner = AsyncMock()
        result = await vulnscan.vuln_scan(None, BASE, CFG, EXPOSURES, runner=runner, proxy=_Proxy(None),
                                          which=lambda t: "/bin/" + t)
        self.assertEqual((result["status"], result["reason"]), ("skipped", "no scoped proxy"))
        runner.assert_not_called()

    async def test_tools_get_the_proxy_and_only_in_origin_hits_survive(self):
        calls = []

        async def runner(argv, env, timeout):
            calls.append((argv, env))
            if argv[0] == "nuclei" and "-dast" in argv:
                return nuclei_line("dream-sqli-error", "high", BASE + "/rest/products/search?q=1'") + "\n"
            if argv[0] == "nuclei":
                return "\n".join([nuclei_line("dream-directory-listing", "medium", BASE + "/ftp"),
                                  nuclei_line("x", "high", "http://evil.example/ftp"), "not json"])
            if argv[0] == "dalfox":
                return '{"meta":{}}\n{"type":"V","param":"q","severity":"High"}\n'
            return "[VLN] " + BASE + "/%0d%0aSet-Cookie:x=1\n"
        # top_n=1: /ftp is the riskiest overall, but parameter tools still get the riskiest WITH params
        result = await vulnscan.vuln_scan(None, BASE, replace(CFG, top_n=1), EXPOSURES, runner=runner,
                                          proxy=_Proxy("http://127.0.0.1:9"), which=lambda t: "/bin/" + t)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(sorted((h["tool"], h["id"], h["severity"]) for h in result["hits"]),
                         [("crlfuzz", "crlf-injection", "medium"), ("dalfox", "xss:q", "high"),
                          ("nuclei", "dream-directory-listing", "medium"), ("nuclei", "dream-sqli-error", "high")])
        for argv, env in calls:
            self.assertIn("http://127.0.0.1:9", argv)  # explicit proxy flag on every tool
            self.assertEqual((env["HTTP_PROXY"], env["NO_PROXY"]), ("http://127.0.0.1:9", ""))
        nuclei = [a for a, _ in calls if a[0] == "nuclei"]
        self.assertTrue(all("-duc" in a and "-ni" in a for a in nuclei))  # never download templates / OAST
        self.assertEqual(len(nuclei), 2)
        dalfox = [a for a, _ in calls if a[0] == "dalfox"]
        self.assertEqual([a[2] for a in dalfox], [BASE + "/rest/products/search?q=1"])  # only exposures with params

    async def test_budget_stops_remaining_tools(self):
        ran = []

        async def slow(argv, env, timeout):
            ran.append(argv[0])
            await asyncio.sleep(timeout)  # a tool that uses its whole allowance
            return ""
        result = await vulnscan.vuln_scan(None, BASE, replace(CFG, budget_seconds=2), EXPOSURES, runner=slow,
                                          proxy=_Proxy("http://p"), which=lambda t: t)
        self.assertEqual((result["status"], ran), ("partial", ["nuclei"]))

    async def test_run_process_kills_at_timeout_and_keeps_output(self):
        code = "import sys,time; print('first', flush=True); time.sleep(30)"
        started = asyncio.get_running_loop().time()
        out = await vulnscan.run_process([sys.executable, "-c", code], {}, 1.5)
        self.assertEqual(out.strip(), "first")
        self.assertLess(asyncio.get_running_loop().time() - started, 10)


@unittest.skipUnless(importlib.util.find_spec("mitmproxy"), "optional mitmproxy is not installed")
class VulnScanProxyScopeTests(unittest.IsolatedAsyncioTestCase):
    """The T4-style gate for the vuln step: a tool talking through the scoped proxy cannot reach a host
    outside the target scope, and the hit it reports there is dropped."""

    async def test_out_of_scope_request_is_refused_and_its_hit_dropped(self):
        seen = {"inside": 0, "outside": 0}

        def server(name):
            async def handle(reader, writer):
                await reader.readuntil(b"\r\n\r\n")
                seen[name] += 1
                writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
                await writer.drain()
                writer.close()
            return handle
        inside = await asyncio.start_server(server("inside"), "127.0.0.1", 0)
        outside = await asyncio.start_server(server("outside"), "127.0.0.1", 0)
        for s in (inside, outside):
            self.addAsyncCleanup(s.wait_closed)
            self.addCleanup(s.close)
        base = f"http://127.0.0.1:{inside.sockets[0].getsockname()[1]}"
        far = f"http://127.0.0.1:{outside.sockets[0].getsockname()[1]}"
        store = SimpleNamespace(record_evidence=AsyncMock(),
                                scope_policy=AsyncMock(return_value=ScopePolicy((ScopeRule.parse("url", base),))))
        statuses = {}

        async def tool(argv, env, timeout):  # behaves like a scanner honouring its -p flag
            proxy_url = argv[argv.index("-p") + 1]
            async with httpx.AsyncClient(proxy=proxy_url, trust_env=False) as client:
                statuses["inside"] = (await client.get(base + "/ftp")).status_code
                statuses["outside"] = (await client.get(far + "/secret")).status_code
            return "\n".join([nuclei_line("a", "medium", base + "/ftp"), nuclei_line("b", "high", far + "/secret")])
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(vulnscan, "CONFIG", replace(CONFIG, proxy_enabled=True, proxy_confdir=tmp)):
            result = await vulnscan.vuln_scan(store, base, replace(CFG, tools=("nuclei",)),
                                              [{"identifier": base + "/ftp", "method": "GET", "params": []}],
                                              runner=tool, which=lambda t: t)
        self.assertEqual(statuses, {"inside": 200, "outside": 403})
        self.assertEqual(seen, {"inside": 1, "outside": 0})
        self.assertEqual([h["id"] for h in result["hits"]], ["a"])


@unittest.skipUnless(os.environ.get("DREAM_TEST_PG_DSN"), "set a dedicated DREAM_TEST_PG_DSN")
class ReconStoreTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.schema = "dream_asm_recon_" + uuid.uuid4().hex
        self.admin = await asyncpg.connect(os.environ["DREAM_TEST_PG_DSN"])
        self.addAsyncCleanup(self.admin.close)
        await self.admin.execute(f'CREATE SCHEMA "{self.schema}"')
        self.addAsyncCleanup(self.admin.execute, f'DROP SCHEMA "{self.schema}" CASCADE')

        async def init(con):
            await _init_connection(con)
            await con.execute(f'SET search_path TO "{self.schema}", pg_catalog')

        self.pool = await asyncpg.create_pool(
            os.environ["DREAM_TEST_PG_DSN"], init=init, min_size=2, max_size=4,
            server_settings={"search_path": f'"{self.schema}", pg_catalog'})
        self.addAsyncCleanup(self.pool.close)
        async with self.pool.acquire() as con:
            await con.execute(_SCHEMA)
        self.store = await Store.create_task(self.pool, "recon v2")
        self.target = await self.store.upsert_asm_target("juice", BASE)

    async def test_signals_merge_raise_score_and_reach_the_planner(self):
        first = await self.store.add_exposure(self.target, BASE + "/ftp", asset_type="exposed_file",
                                              hygiene=["missing_csp"])
        hit = {"tool": "nuclei", "id": "dream-directory-listing", "severity": "medium", "matched_url": BASE + "/ftp"}
        again = await self.store.add_exposure(self.target, BASE + "/ftp", asset_type="exposed_file",
                                              signals=[hit, hit, {"tool": 1}], hygiene=["missing_xfo"])
        self.assertEqual(again["exposure_score"] - first["exposure_score"], 20)  # +15 signal, +5 hygiene
        row = (await self.store.list_exposures())[0]
        self.assertEqual((row["hygiene"], len(row["signals"])), (["missing_csp", "missing_xfo"], 1))
        surface = (await self.store.graph_overview())["attack_surface"]["untested_top"][0]
        self.assertIn("signal:nuclei:dream-directory-listing:medium", surface["risk_factors"])

    async def test_prescan_attaches_tool_hits_through_the_full_profile(self):
        async def runner(argv, env, timeout):
            if argv[0] == "nuclei" and "-dast" not in argv:
                return "\n".join([nuclei_line("dream-directory-listing", "medium", BASE + "/ftp"),
                                  nuclei_line("dream-git-config", "medium", BASE + "/.git/config")])
            return ""
        site = FakeSite({"/ftp": (200, "<html>listing directory</html>", {"Content-Type": "text/html"})})
        summary = await run_prescan(self.store, self.target, BASE, "full-api-tech-recon", fetch=site,
                                    vuln_options={"runner": runner, "proxy": _Proxy("http://p"),
                                                  "which": lambda t: t})
        self.assertEqual((summary["status"], summary["vuln_scan"]["signals"], summary["vuln_scan"]["exposures"]),
                         ("completed", 2, 2))
        rows = {urlsplit(r["identifier"]).path: r for r in await self.store.list_exposures()}
        self.assertEqual(rows["/ftp"]["signals"][0]["id"], "dream-directory-listing")
        self.assertEqual(rows["/.git/config"]["source"], "asm_prescan")  # a hit on unseen surface creates it
        async with self.pool.acquire() as con:
            surface = await con.fetchval("SELECT surface FROM asm_snapshots WHERE id=$1", summary["snapshot_id"])
        ftp = [s for s in surface if s["identifier"].endswith("/ftp")][0]
        self.assertEqual(ftp["exposure_score"], rows["/ftp"]["exposure_score"])  # snapshot has post-signal scores

    async def test_due_target_is_claimed_once_by_concurrent_schedulers(self):
        async with self.pool.acquire() as con:
            await con.execute("UPDATE asm_targets SET scan_interval_minutes=30, next_scan_at=now() - interval '1 minute'")
        first, second = await asyncio.gather(claim_due(self.pool), claim_due(self.pool))
        self.assertEqual(len(first) + len(second), 1)
        self.assertEqual(await claim_due(self.pool), [])  # rescheduled 30 min ahead
        async with self.pool.acquire() as con:
            minutes = await con.fetchval("SELECT extract(epoch FROM next_scan_at - now())/60 FROM asm_targets")
        self.assertGreater(minutes, 29)


if __name__ == "__main__":
    unittest.main()
