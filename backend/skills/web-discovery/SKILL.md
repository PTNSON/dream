---
name: web-discovery
description: Load when recon gave you a live host and you need to widen the attack surface — brute-force hidden directories/files, discover hidden request parameters and API routes, probe 403/401 bypasses, CRLF and open-redirect. Second phase, after web-recon, before web-exploit.
---

# Web Discovery — fuzzing and surface expansion

Recon told you the target is alive and what it runs. Now find what is NOT linked:
hidden paths, hidden parameters, method-based API routes, and access-control gaps.
Hand the parameters and endpoints you find to web-exploit.

## How to run these tools

Each tool is a CLI run with **`run_command`** (one command per call); output is
captured and proxy-recorded as evidence. `run_command` times out around 60s
(`DREAM_CMD_TIMEOUT`), and fuzzers can run long — keep wordlists and scope tight,
raise `-rate`/threads only when the target tolerates it.

### Wordlists on the image
| Path | Use |
|---|---|
| `/usr/share/wordlists/dirb/common.txt` | quick first directory pass |
| `/usr/share/wordlists/seclists/directories.txt` | deeper directory brute-force |
| `/usr/share/wordlists/seclists/words.txt` | generic word fuzzing |
| `/usr/share/wordlists/seclists/api-endpoints.txt` | API path discovery |
| `/usr/share/wordlists/seclists/parameters.txt` | parameter-name fuzzing |
| `/usr/share/wordlists/kiterunner/routes-small.kite` | compiled API routes (kr) |

## Which tool when

| Situation | Tool |
|---|---|
| Brute-force directories / files / values | `ffuf` |
| Find hidden GET/POST parameters on an endpoint | `arjun` |
| Enumerate REST API routes + methods | `kr` (kiterunner) |
| Test a redirect parameter for open redirect | `OpenRedireX` |
| Test for CRLF / header injection | `crlfuzz` |
| Got a 403/401/404 on a path — try to bypass | `nomore403` |

## Tools

### ffuf — directory / file / value brute-force
```
ffuf -s -u http://TARGET/FUZZ -w /usr/share/wordlists/dirb/common.txt -mc 200,204,301,302,307,401,403 -e .php,.bak
```
`FUZZ` marks the injection point (path or `?q=FUZZ`). `-mc` match codes, `-e`
extensions. Add `-rate 100 -t 40` to tune speed.

### arjun — hidden parameter discovery
```
arjun --stable -u http://TARGET/endpoint -m GET
```
`-m GET|POST`. Add `--headers "Cookie: session=abc"` for authenticated endpoints.
Feed discovered parameters into sqlmap/dalfox in web-exploit.

### kr (kiterunner) — API route brute-force
```
kr scan http://TARGET:3000 -w /usr/share/wordlists/kiterunner/routes-small.kite
```
Finds method-based routes classic directory fuzzing misses. `-x 20` concurrency,
`--fail-status-codes 400,500` to filter noise.

### OpenRedireX — open redirect
```
OpenRedireX -u "http://TARGET/redirect?url=https://example.com"
```
Point at a URL with a redirect parameter. `-p payloads.txt` for a custom list.

### crlfuzz — CRLF / header injection
```
crlfuzz -u "http://TARGET/path?param=value"
```
`-x POST` for POST, `-c` to scan every cookie value.

### nomore403 — 403/401/40x bypass
```
nomore403 -f /opt/nomore403/payloads -u https://TARGET/admin
```
Rewrites the request with header tricks, method switching, path case/encoding.
Add `-H "Cookie: session=..."` for authenticated checks.
