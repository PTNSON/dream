---
name: owasp-top10-2025
description: Load before writing a finding report to classify the finding into exactly one OWASP Top 10:2025 category (A01-A10). Knowledge only - no scripts, no probing.
kind: knowledge
---

# OWASP Top 10:2025 classification

Pick exactly ONE category per finding and write it as the first line of the report's
Overview, exactly in this form (code, year and name as in the table below):

`**OWASP Category:** A05:2025 – Injection`

Classify by the **root cause** (the control that failed), not by the impact.
Auth bypass via SQL injection is `A05`, not `A07`.

| Code | Category | Typical findings |
|---|---|---|
| A01 | Broken Access Control | IDOR/BOLA, missing function-level authz, privilege escalation, path traversal, CSRF, SSRF, open redirect, data leaked to an unauthorized user |
| A02 | Security Misconfiguration | Exposed admin/debug consoles, directory listing, exposed config/backup/.git files, permissive CORS, missing security headers/cookie flags, XXE via parser defaults |
| A03 | Software Supply Chain Failures | Component with a known CVE, outdated/unmaintained library or framework, untrusted third-party script/CDN |
| A04 | Cryptographic Failures | Cleartext transport of secrets, weak/unsalted password hashing, hardcoded or weak keys/JWT secrets, predictable tokens, broken signature verification |
| A05 | Injection | SQL/NoSQL/command/LDAP/XPath injection, XSS (reflected/stored/DOM), SSTI, code eval, CRLF/header injection |
| A06 | Insecure Design | Business-logic abuse (negative quantity, price/coupon tampering, workflow skipping), race conditions in business flows, missing anti-automation, unrestricted file upload by design |
| A07 | Authentication Failures | Brute force/no lockout, default or weak credentials, broken password reset, session fixation, sessions not invalidated, forged token (JWT alg:none) accepted as login |
| A08 | Software or Data Integrity Failures | Insecure deserialization, mass assignment, trusting client-side data without integrity check, prototype pollution, unsigned updates |
| A09 | Security Logging & Alerting Failures | Log injection/forging, sensitive data written to logs, missing audit trail for security events |
| A10 | Mishandling of Exceptional Conditions | Stack traces/verbose errors, fail-open on error, unhandled exception causing crash/DoS, inconsistent state after errors |

## Tie-break rules

1. Root cause over impact: the flaw you would fix decides the category.
2. Missing authorization check on an object or function → `A01`, even if data is "only" leaked.
3. Untrusted input interpreted as code/query/markup → `A05`.
4. A wrong server/framework setting (not code logic) → `A02`.
5. A known-vulnerable version is the finding itself → `A03`; if you exploited a specific
   bug class in it, classify by that bug class.
6. Code works as written but the rule/workflow is unsafe → `A06`.
7. Error/exception behavior leaks data or fails open → `A10`.

Unsure between two? Read the short reference of each candidate, e.g.
`skill(name="owasp-top10-2025", reference="references/A01.md")`, then pick one.
