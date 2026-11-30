---
name: web-discovery
description: Load when your intent is to widen a web target's attack surface — brute-force hidden directories/files, discover hidden request parameters and API routes, or probe 403/401 bypass, CRLF and open-redirect. Installed CLIs: ffuf, arjun, kr (kiterunner), OpenRedireX, crlfuzz, nomore403. Self-contained; load whenever surface-expansion is the job, even in a task that does not run recon first.
---

# Web Discovery — fuzzing and surface expansion

Recon told you the target is alive and what it runs. Now find what is NOT linked: hidden
paths, hidden parameters, method-based API routes, access-control gaps. Hand every path
(asset) and parameter (fact) you find to web-exploit — an unrecorded result is lost.

## Boundaries

| This phase DOES | This phase does NOT |
|---|---|
| Brute-force paths/files/params, enumerate routes | Confirm SQLi/XSS/SSTI (→ web-exploit) |
| Probe 403/40x bypass, open-redirect, CRLF | Run CVE templates (→ web-scan) |
| Record new endpoints + parameter names | Fingerprint the stack (done in web-recon) |

## Wordlists on the image (verified paths)

| Path | Use |
|---|---|
| `/usr/share/wordlists/dirb/common.txt` | quick first directory pass (~4.6k) |
| `/usr/share/wordlists/seclists/directories.txt` | deeper dir brute-force (raft-medium) |
| `/usr/share/wordlists/seclists/words.txt` | generic word fuzzing (raft-medium) |
| `/usr/share/wordlists/seclists/api-endpoints.txt` | API path discovery |
| `/usr/share/wordlists/seclists/parameters.txt` | parameter-name fuzzing (burp) |
| `/usr/share/wordlists/kiterunner/routes-small.kite` | compiled API routes (for `kr`) |

Start with `common.txt`; escalate to raft-medium only if the quick pass is promising.

## Don't spin (required)

- `search_worker_traces("ffuf <host>")` (or the tool) before a long fuzz — reuse, don't
  repeat.
- If a wordlist finds nothing, do NOT re-run the same wordlist on the same path. Change the
  wordlist, the extensions, or the path — or move on.
- A fuzz that times out TWICE: shrink the wordlist or narrow scope; never fire the identical
  command a third time. Commands die at ~300s, the intent at ~600s.
- One command per Bash call; read output before the next.

## Tools

### ffuf — directory / file / parameter brute-force
```
ffuf -s -u http://TARGET/FUZZ -w /usr/share/wordlists/dirb/common.txt -mc 200,204,301,302,307,401,403 -e .php,.bak,.json -ac
```
`FUZZ` marks the injection point: path (`/FUZZ`), extension, or value (`?q=FUZZ`). `-mc`
match codes, `-e` extensions, `-ac` auto-calibrate (filters soft-404 noise), `-fc 404`
filter codes, `-fs N` filter size, `-rate 100 -t 40` tune speed. Parameter fuzzing:
`-u "http://TARGET/api?FUZZ=1" -w /usr/share/wordlists/seclists/parameters.txt`.

### arjun — hidden parameter discovery
```
arjun --stable -u http://TARGET/endpoint -m GET
```
`-m GET|POST|JSON`, `-oA out` save, `--headers "Cookie: session=abc"` for authenticated
endpoints. ALWAYS `record_fact` the discovered parameter names — that is what lets
web-exploit target them.

### kr — kiterunner API route brute-force (the binary is `kr`, not `kiterunner`)
```
kr scan http://TARGET:3000 -w /usr/share/wordlists/kiterunner/routes-small.kite -x 20
```
Finds method-based routes classic directory fuzzing misses (POST-only, header-gated). `-x`
concurrency, `--fail-status-codes 400,404,500` to cut noise. `kr brute` takes a text
wordlist instead of a .kite file.

### OpenRedireX — open redirect
```
echo "http://TARGET/redirect?url=FUZZ" | OpenRedireX
```
Reads URLs from stdin and replaces the `FUZZ` marker on a redirect-style parameter (url=,
next=, returnTo=, dest=) with its payload list; flags responses that land off-origin.
`-p file` for a custom payload list, `-k` keep going on errors. An off-origin redirect is
a finding.

### crlfuzz — CRLF / header injection
```
crlfuzz -u "http://TARGET/path?param=value"
```
`-X POST`, `-c` scan every cookie value, `-w urls.txt` batch. A reflected CRLF that splits
headers or sets a cookie is a finding.

### nomore403 — 403/401/40x bypass
```
nomore403 -u https://TARGET/admin
```
Rewrites the request with header tricks, verb switching, and path case/encoding to get past
a 40x. `-H "Cookie: session=..."` for authenticated checks. A 403→200 that exposes data is
a finding; record the exact bypass technique in the PoC.

## Which tool when

| Situation | Tool |
|---|---|
| Brute-force directories / files / values | `ffuf` |
| Find hidden GET/POST parameters | `arjun` |
| Enumerate REST API routes + methods | `kr` |
| Redirect-style parameter → open redirect | `OpenRedireX` |
| Test for CRLF / header injection | `crlfuzz` |
| Got a 403/401 on a path — try to bypass | `nomore403` |

## Record what you find (required)

| Found | Record with |
|---|---|
| Hidden path/route that exists | `register_surface_exposure(url, method, asset_type="endpoint"\|"api_route"\|"exposed_file")` |
| Hidden parameters on an endpoint | `record_fact(summary, detail)` — list the param names |
| 403/40x bypass, open-redirect, CRLF that works | `report_finding(...)` with PoC + traffic_refs |

An unrecorded arjun/ffuf result is invisible to web-exploit.

## Definition of done → hands off

Done when new paths are saved as assets and discovered parameters are recorded as facts.
Feeds **web-exploit**: each parameter is a candidate for sqlmap (SQLi), dalfox/xsstrike
(XSS) or sstimap (SSTI); each bypass/redirect/CRLF already confirmed becomes a finding.
