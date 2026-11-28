"""reNgine-style scan profiles: YAML files in asm/scan_profiles/, one per profile key."""
from __future__ import annotations

from dataclasses import dataclass
import pathlib
import re

import yaml

from .scoring import ASSET_TYPES

PROFILE_DIR = pathlib.Path(__file__).with_name("scan_profiles")
DEFAULT_PROFILE = "quick-web-surface"
_KEY = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


@dataclass(frozen=True)
class Probe:
    path: str
    asset_type: str


@dataclass(frozen=True)
class VulnScan:
    tools: tuple[str, ...]  # subset of VULN_TOOLS, run in this order
    top_n: int              # how many of the riskiest exposures the tools receive
    rate_limit: int         # requests/second per tool
    budget_seconds: int     # wall clock for the whole step; running tools are killed at expiry


VULN_TOOLS = ("nuclei", "dalfox", "crlfuzz")


@dataclass(frozen=True)
class ScanProfile:
    key: str
    name: str
    description: str
    max_requests: int       # hard cap on HTTP requests for one scan
    js_max_files: int       # 0 disables JS bundle mining
    probe_discovered: bool  # also GET each JS-discovered route to learn status/auth
    probes: tuple[Probe, ...]
    openapi: bool = False               # expand found API docs into documented operations
    vuln_scan: VulnScan | None = None   # light candidate scan through the scoped proxy; None = off


def parse_profile(key: str, data) -> ScanProfile:
    """Validate a profile document; profiles are operator-editable files, so check every field."""
    if not isinstance(data, dict):
        raise ValueError(f"profile {key}: document must be a mapping")
    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"profile {key}: name is required")
    max_requests = data.get("max_requests", 100)
    js = data.get("js_bundles") or {}
    if not isinstance(js, dict):
        raise ValueError(f"profile {key}: js_bundles must be a mapping")
    js_max = js.get("max_files", 0) if js.get("enabled", False) else 0
    for field, value, high in (("max_requests", max_requests, 2000), ("js_bundles.max_files", js_max, 200)):
        if type(value) is not int or not 0 <= value <= high:
            raise ValueError(f"profile {key}: {field} must be an integer between 0 and {high}")
    probe_discovered = data.get("probe_discovered", False)
    if not isinstance(probe_discovered, bool):
        raise ValueError(f"profile {key}: probe_discovered must be true or false")
    probes = []
    for item in data.get("probes") or []:
        if (not isinstance(item, dict) or not isinstance(item.get("path"), str)
                or not item["path"].startswith("/") or item.get("asset_type") not in ASSET_TYPES):
            raise ValueError(f"profile {key}: each probe needs a /path and a known asset_type")
        probes.append(Probe(item["path"], item["asset_type"]))
    openapi_on = data.get("openapi", False)
    if not isinstance(openapi_on, bool):
        raise ValueError(f"profile {key}: openapi must be true or false")
    return ScanProfile(key, name.strip(), str(data.get("description", "")), max_requests, js_max,
                       probe_discovered, tuple(probes), openapi_on, _vuln_scan(key, data.get("vuln_scan")))


def _vuln_scan(key: str, block) -> VulnScan | None:
    if block is None:
        return None
    if not isinstance(block, dict):
        raise ValueError(f"profile {key}: vuln_scan must be a mapping")
    if not block.get("enabled", False):
        return None
    tools = block.get("tools", list(VULN_TOOLS))
    if not isinstance(tools, list) or not tools or any(t not in VULN_TOOLS for t in tools):
        raise ValueError(f"profile {key}: vuln_scan.tools must list some of {', '.join(VULN_TOOLS)}")
    numbers = {}
    for field, default, low, high in (("top_n", 25, 1, 200), ("rate_limit", 10, 1, 100),
                                      ("budget_seconds", 240, 10, 900)):
        value = block.get(field, default)
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"profile {key}: vuln_scan.{field} must be an integer between {low} and {high}")
        numbers[field] = value
    return VulnScan(tuple(dict.fromkeys(tools)), **numbers)


def load_profile(key: str = DEFAULT_PROFILE) -> ScanProfile:
    if not isinstance(key, str) or not _KEY.match(key):
        raise ValueError("profile key must be lowercase letters, digits and dashes")
    path = PROFILE_DIR / f"{key}.yaml"
    if not path.is_file():
        raise ValueError(f"unknown scan profile: {key}")
    return parse_profile(key, yaml.safe_load(path.read_text(encoding="utf-8")))


def list_profiles() -> list[ScanProfile]:
    return [load_profile(p.stem) for p in sorted(PROFILE_DIR.glob("*.yaml"))]
