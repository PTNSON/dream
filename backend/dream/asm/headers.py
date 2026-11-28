"""Passive response analysis: security-header hygiene, cookie flags, CORS, verbose errors, WAF.

Works only on responses the scanner already fetched (no extra requests). Returns factor NAMES;
scoring.py owns the points, so pre-scan and runtime writes score them the same way.
"""
from __future__ import annotations

import re

# One Set-Cookie header per cookie, but dict(httpx.Headers) joins repeats with ", ". Split only
# where the comma is followed by a new "name=" (an Expires date's comma is followed by a day number).
_COOKIE_SPLIT = re.compile(r",\s*(?=[^;,=\s]+=)")
_STACK_TRACE = re.compile(r"(Traceback \(most recent call last\)|\n\s+at [\w$.<>]+ \(|"
                          r"java\.lang\.\w+Exception|SQLITE_ERROR|SequelizeDatabaseError|"
                          r"ORA-\d{5}|You have an error in your SQL syntax)")
# (header or cookie name, substring of its value or "" for presence) -> WAF/CDN name
WAF_MARKERS = (
    ("cf-ray", "", "Cloudflare"), ("server", "cloudflare", "Cloudflare"),
    ("x-amzn-waf-action", "", "AWS WAF"), ("set-cookie", "awsalb", "AWS ALB"),
    ("x-akamai-transformed", "", "Akamai"), ("server", "akamaighost", "Akamai"),
    ("x-sucuri-id", "", "Sucuri"), ("set-cookie", "incap_ses", "Imperva"),
    ("set-cookie", "bigipserver", "F5 BIG-IP"), ("x-cdn", "imperva", "Imperva"),
)


def _lower(headers) -> dict[str, str]:
    return {str(k).lower(): str(v) for k, v in (headers or {}).items()}


def _is_html(headers: dict[str, str]) -> bool:
    return "text/html" in headers.get("content-type", "")


def hygiene_factors(url: str, response: dict) -> list[str]:
    """Factor names for one response; [] when the response carries nothing to judge."""
    headers = _lower(response.get("headers"))
    factors: list[str] = []
    https = url.lower().startswith("https://")
    if _is_html(headers):
        csp = headers.get("content-security-policy", "").lower()
        if not csp:
            factors.append("missing_csp")
        if "frame-ancestors" not in csp and "x-frame-options" not in headers:
            factors.append("missing_xfo")
    if https and "strict-transport-security" not in headers:
        factors.append("missing_hsts")
    cookies = [c.lower() for c in _COOKIE_SPLIT.split(headers.get("set-cookie", "")) if c.strip()]
    if any("httponly" not in c for c in cookies):
        factors.append("cookie_no_httponly")
    if https and any("secure" not in c for c in cookies):
        factors.append("cookie_no_secure")
    if any("samesite" not in c for c in cookies):
        factors.append("cookie_no_samesite")
    acao = headers.get("access-control-allow-origin", "").strip()
    if acao == "*":
        factors.append("cors_wildcard")
    elif acao and acao != "null" and headers.get("access-control-allow-credentials", "").lower() == "true":
        # Fixed allowlisted origin + credentials is normal; flag only when it is not our own origin.
        if not url.lower().startswith(acao.lower().rstrip("/") + "/") and url.lower() != acao.lower():
            factors.append("cors_reflect_credentials")
    if (response.get("status") or 0) >= 500 and _STACK_TRACE.search(str(response.get("body") or "")[:100000]):
        factors.append("verbose_error")
    return factors


def waf_names(response: dict) -> set[str]:
    headers = _lower(response.get("headers"))
    return {f"WAF:{name}" for header, needle, name in WAF_MARKERS
            if header in headers and needle in headers[header].lower()}
