"""Global deny rules for asset discovery."""
from __future__ import annotations

import ipaddress
from typing import Literal

from pydantic import Field, model_validator

from ..registry import Input
from ..scope import canonical_host, canonical_url, parsed_url


class AssetBlockInput(Input):
    enabled: bool = True
    kind: Literal['exact_domain', 'exact_ip', 'exact_url', 'fuzzy_domain', 'fuzzy_ip', 'fuzzy_url', 'cidr']
    pattern: str = Field(min_length=1, max_length=2048)
    note: str = Field(default='', max_length=1000)

    @model_validator(mode='after')
    def normalize(self):
        if '\x00' in self.pattern or '\x00' in self.note:
            raise ValueError('Rule text cannot contain a NUL character')
        match self.kind:
            case 'exact_domain':
                self.pattern = canonical_host(self.pattern)
            case 'exact_ip':
                self.pattern = str(ipaddress.ip_address(self.pattern))
            case 'exact_url':
                self.pattern = canonical_url(self.pattern, http_only=False)
            case 'cidr':
                if '/' not in self.pattern:
                    raise ValueError('Enter a CIDR prefix, such as 192.0.2.0/24')
                self.pattern = str(ipaddress.ip_network(self.pattern, strict=False))
        return self


def matching_block(rules, asset_type, payload):
    candidates = {}
    if asset_type in ('root_domain', 'subdomain'):
        candidates['domain'] = canonical_host(payload.get('domain') or '')
    elif asset_type == 'ip':
        candidates['ip'] = payload.get('ip') or ''
    elif asset_type in ('service', 'endpoint'):
        value = canonical_url(payload.get('url') or '', http_only=False)
        _, host, _ = parsed_url(value, http_only=False)
        candidates['url'] = value
        try:
            candidates['ip'] = str(ipaddress.ip_address(host))
        except ValueError:
            candidates['domain'] = host
    network = None
    if candidates.get('ip'):
        try:
            ip = candidates['ip']
            network = ipaddress.ip_network(ip, strict=False)
            if '/' not in ip:
                candidates['ip'] = str(ipaddress.ip_address(ip))
        except ValueError:
            pass
    for rule in rules:
        kind, pattern = rule['kind'], rule['pattern']
        if kind == 'cidr':
            if network is not None:
                blocked = ipaddress.ip_network(pattern)
                if network.version == blocked.version and network.overlaps(blocked):
                    return rule
            continue
        match, field = kind.split('_', 1)
        candidate = candidates.get(field, '')
        if match == 'exact' and candidate == pattern:
            return rule
        if match == 'fuzzy' and pattern.casefold() in candidate.casefold():
            return rule
    return None


async def list_blocks(con, enabled_only=False):
    where = 'WHERE enabled' if enabled_only else ''
    return await con.fetch(f'SELECT * FROM asset_block_rules {where} ORDER BY id DESC')


# Weaver-parity built-in asset blocklist: fuzzy-domain matches for government and
# education sites, ported from ScopeWeaver's seedDefaultAssetInterceptRules. Seeded
# once (flag-gated); a user's later disable or delete is never resurrected.
_DEFAULT_ASSET_BLOCKS = [
    ('fuzzy_domain', '.gov', '[Built-in] Government websites (.gov)'),
    ('fuzzy_domain', '.gov.cn', '[Built-in] Government websites (.gov.cn)'),
    ('fuzzy_domain', '.edu', '[Built-in] Education websites (.edu)'),
    ('fuzzy_domain', '.edu.cn', '[Built-in] Education websites (.edu.cn)'),
]


async def seed_default_asset_blocks(con):
    """Insert the built-in .gov/.edu asset blocks once (flag-gated)."""
    inserted = await con.fetchval(
        "INSERT INTO registry_seed_flags(key) VALUES('asset-block-default-rules-v1') "
        "ON CONFLICT DO NOTHING RETURNING key")
    if not inserted:
        return
    for kind, pattern, note in _DEFAULT_ASSET_BLOCKS:
        await con.execute(
            "INSERT INTO asset_block_rules(enabled, kind, pattern, note) VALUES(true,$1,$2,$3)",
            kind, pattern, note)
