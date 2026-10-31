"""Typed task boundaries shared by HTTP, proxy evidence and asset coverage."""
from __future__ import annotations

from dataclasses import dataclass
import ipaddress
from urllib.parse import urlsplit, urlunsplit

import idna


def canonical_host(value: str) -> str:
    host = value.strip().rstrip(".")
    if not host or "%" in host:
        raise ValueError("scope host is empty or contains an unsupported zone/escape")
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        return idna.encode(host, uts46=True, std3_rules=True).decode("ascii").lower()


def parsed_url(value: str, *, http_only: bool = True):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("URL is required")
    value = value.strip()
    if any(ord(c) <= 32 or ord(c) == 127 for c in value):
        raise ValueError("URL must encode spaces/control characters")
    u = urlsplit(value if "://" in value else "http://" + value)
    if not u.hostname or u.username is not None or u.password is not None:
        raise ValueError("URL must have a host and must not contain userinfo")
    if http_only and u.scheme.lower() not in {"http", "https"}:
        raise ValueError("only HTTP/HTTPS URLs are allowed")
    if "\\" in u.netloc or u.netloc.endswith(":"):
        raise ValueError("invalid URL authority")
    if u.netloc.startswith("["):
        suffix = u.netloc[u.netloc.index("]") + 1:]
        if suffix and (not suffix.startswith(":") or not suffix[1:].isdigit()):
            raise ValueError("invalid IPv6 authority")
    host = canonical_host(u.hostname)
    port = u.port
    if port is not None and not 1 <= port <= 65535:
        raise ValueError("port must be between 1 and 65535")
    return u, host, port


def authority(host: str, port: int | None = None) -> str:
    host = f"[{host}]" if ":" in host else host
    return host if port is None else f"{host}:{port}"


def canonical_url(value: str, *, http_only: bool = True) -> str:
    u, host, port = parsed_url(value, http_only=http_only)
    scheme = u.scheme.lower()
    if port == {"http": 80, "https": 443}.get(scheme):
        port = None
    # Path, query and fragment are case-sensitive observations; never lowercase them.
    return urlunsplit((scheme, authority(host, port), u.path, u.query, u.fragment))


def origin(value: str) -> str:
    u = urlsplit(canonical_url(value))
    return urlunsplit((u.scheme, u.netloc, "", "", ""))


@dataclass(frozen=True)
class ScopeRule:
    kind: str
    value: str

    @classmethod
    def parse(cls, kind: str, value: str) -> ScopeRule:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("scope value is required")
        value = value.strip()
        if kind == "url":
            value = origin(value)
        elif kind == "host_port":
            u, host, port = parsed_url("http://" + value)
            if port is None or u.path or u.query or u.fragment:
                raise ValueError("host_port requires host:port or [IPv6]:port only")
            value = authority(host, port)
        elif kind in {"root_domain", "subdomain"}:
            value = canonical_host(value)
            try:
                ipaddress.ip_address(value)
            except ValueError:
                pass
            else:
                raise ValueError("use kind=ip for an IP address")
        elif kind == "ip":
            value = str(ipaddress.ip_address(value))
        elif kind == "cidr":
            value = str(ipaddress.ip_network(value, strict=False))
        else:
            raise ValueError("scope kind must be url, host_port, root_domain, subdomain, ip or cidr")
        return cls(kind, value)

    def allows_host(self, host: str) -> bool:
        host = canonical_host(host)
        if self.kind == "root_domain":
            return host == self.value or host.endswith("." + self.value)
        if self.kind in {"subdomain", "ip"}:
            return host == self.value
        if self.kind == "cidr":
            try:
                return ipaddress.ip_address(host) in ipaddress.ip_network(self.value)
            except ValueError:
                return False
        return False  # A bare host cannot prove an origin/port match.

    def allows_url(self, url: str) -> bool:
        u, host, port = parsed_url(url)
        if self.kind == "url":
            return origin(url) == self.value
        if self.kind == "host_port":
            return authority(host, port or {"http": 80, "https": 443}[u.scheme.lower()]) == self.value
        return self.allows_host(host)


@dataclass(frozen=True)
class ScopePolicy:
    rules: tuple[ScopeRule, ...] = ()

    @classmethod
    def from_rows(cls, rows) -> ScopePolicy:
        rules = []
        for row in rows:
            stored = row.get("scope_rules")
            if stored is None:  # Existing rows did not retain the original port.
                p, kind = row.get("payload") or {}, row["type"]
                if kind in {"service", "endpoint"}:
                    stored = [{"kind": "url", "value": p.get("url") or row["key"].split("|")[0]}]
                else:
                    value = p.get("domain") or p.get("ip") or row["key"]
                    stored = [{"kind": "cidr" if kind == "ip" and "/" in value else kind, "value": value}]
            if not isinstance(stored, list) or not stored:
                raise ValueError("invalid stored task scope")
            for item in stored:
                if not isinstance(item, dict) or not isinstance(item.get("kind"), str) or "value" not in item:
                    raise ValueError("invalid stored task scope rule")
                rules.append(ScopeRule.parse(item["kind"], item["value"]))
        return cls(tuple(dict.fromkeys(rules)))

    def allows_url(self, url: str) -> bool:
        try:
            parsed_url(url)
            return any(rule.allows_url(url) for rule in self.rules)
        except (ValueError, idna.IDNAError):
            return False

    def allows_asset(self, asset: dict) -> bool:
        p, kind = asset.get("payload") or {}, asset["type"]
        try:
            if kind in {"service", "endpoint"}:
                return self.allows_url(p.get("url") or asset["key"].split("|")[0])
            value = p.get("domain") or p.get("ip") or asset["key"]
            if kind == "ip" and "/" in value:
                net = ipaddress.ip_network(value, strict=False)
                return any(r.kind == "cidr" and net.version == ipaddress.ip_network(r.value).version
                           and net.subnet_of(ipaddress.ip_network(r.value)) for r in self.rules)
            return any(r.allows_host(value) for r in self.rules)
        except (ValueError, idna.IDNAError):
            return False
