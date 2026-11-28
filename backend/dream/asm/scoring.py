"""Exposure identity and risk scoring — one place, so pre-scan and agent-runtime writes agree.

identifier: normalized URL. Scheme/host lowercased (via scope.py), default port dropped, path kept
verbatim (paths are case-sensitive), trailing slash trimmed except root, query reduced to its sorted
set of parameter NAMES (values dropped), fragment dropped. Two observations of the same endpoint
with different query values therefore merge into one exposure.

score: clamp(0-100) of a weighted sum; risk_factors itemizes each contribution. Weights are the
documented V1 defaults (docs/WEB_ASM.md) and are meant to be retuned.
"""
from __future__ import annotations

from urllib.parse import parse_qsl, quote, urlsplit, urlunsplit

from ..scope import authority, parsed_url

ASSET_TYPES = ("endpoint", "api_route", "js_route", "api_doc", "exposed_file", "auth_surface", "static_asset")

TYPE_WEIGHTS = {
    "exposed_file": 40,   # /ftp, /.env, /.git, backups
    "api_doc": 30,        # swagger/openapi, actuator, /metrics
    "api_route": 20,
    "auth_surface": 20,   # login/register/reset
    "endpoint": 10,
    "js_route": 10,       # client routes found in JS bundles
    "static_asset": 5,
}
UNAUTHENTICATED_POINTS = 30
SENSITIVE_PATH_POINTS = 15
PARAM_POINTS, PARAM_CAP = 2, 10
SENSITIVE_PATH_WORDS = ("admin", "debug", "backup", "config", "internal", "upload", "ftp", "metrics",
                        "actuator", "graphql", "console", "swagger", "api-docs", ".git", ".env")
# Passive header/cookie/CORS signals (asm/headers.py). Site-wide gaps repeat on every page, so the
# hygiene total is capped to keep them from flattening the ranking.
HYGIENE_POINTS = {"missing_csp": 5, "missing_xfo": 5, "missing_hsts": 5, "cookie_no_httponly": 5,
                  "cookie_no_secure": 5, "cookie_no_samesite": 5, "cors_wildcard": 5,
                  "cors_reflect_credentials": 20, "verbose_error": 10}
COOKIE_CAP, HYGIENE_CAP = 10, 20
# Unconfirmed scanner candidates (asm/vulnscan.py), by severity; capped per exposure.
SIGNAL_POINTS = {"critical": 25, "high": 25, "medium": 15, "low": 5, "info": 5}
SIGNAL_CAP = 30
SEVERITY_ORDER = ("critical", "high", "medium", "low", "info")
_DEFAULT_PORTS = {"http": 80, "https": 443}


def normalize_identifier(url: str) -> str:
    """Canonical exposure key for a URL; raises ValueError for anything that is not HTTP(S)."""
    u, host, port = parsed_url(url)
    scheme = u.scheme.lower()
    if port == _DEFAULT_PORTS.get(scheme):
        port = None
    path = u.path or "/"
    if len(path) > 1:
        path = path.rstrip("/") or "/"
    names = sorted({quote(name, safe="") for name, _ in parse_qsl(u.query, keep_blank_values=True)})
    return urlunsplit((scheme, authority(host, port), path, "&".join(names), ""))


def score_exposure(*, asset_type: str, identifier: str, auth_required: bool | None,
                   params: list[str], hygiene=(), signals=()) -> tuple[int, list[dict]]:
    """Returns (exposure_score 0-100, risk_factors). auth_required None = unknown = no points."""
    if asset_type not in TYPE_WEIGHTS:
        raise ValueError(f"asset_type must be one of {', '.join(ASSET_TYPES)}")
    factors = [{"factor": f"asset_type:{asset_type}", "points": TYPE_WEIGHTS[asset_type]}]
    if auth_required is False:
        factors.append({"factor": "unauthenticated", "points": UNAUTHENTICATED_POINTS})
    path = urlsplit(identifier).path.lower()
    hits = [word for word in SENSITIVE_PATH_WORDS if word in path]
    if hits:
        factors.append({"factor": "sensitive_path:" + ",".join(hits), "points": SENSITIVE_PATH_POINTS})
    if params:
        factors.append({"factor": f"input_params:{len(params)}",
                        "points": min(PARAM_POINTS * len(params), PARAM_CAP)})
    factors += _hygiene_factors(hygiene) + _signal_factors(signals)
    return min(100, sum(f["points"] for f in factors)), factors


def _hygiene_factors(names) -> list[dict]:
    known = sorted(n for n in set(names) if n in HYGIENE_POINTS)
    cookie = [n for n in known if n.startswith("cookie_")]
    other = [{"factor": n, "points": HYGIENE_POINTS[n]} for n in known if n not in cookie]
    if cookie:
        other.append({"factor": "cookie_flags:" + ",".join(cookie),
                      "points": min(COOKIE_CAP, sum(HYGIENE_POINTS[n] for n in cookie))})
    budget, out = HYGIENE_CAP, []
    for f in sorted(other, key=lambda f: -f["points"]):  # the strongest signals keep their points
        points = min(f["points"], budget)
        budget -= points
        out.append({"factor": f["factor"], "points": points})
    return out


def _signal_factors(signals) -> list[dict]:
    budget, out = SIGNAL_CAP, []
    ranked = sorted((s for s in signals if isinstance(s, dict)),
                    key=lambda s: SEVERITY_ORDER.index(s.get("severity")) if s.get("severity") in SEVERITY_ORDER else 9)
    for s in ranked:
        points = min(SIGNAL_POINTS.get(s.get("severity"), 5), budget)
        budget -= points
        out.append({"factor": f"signal:{s.get('tool')}:{s.get('id')}:{s.get('severity') or 'info'}", "points": points})
    return out
