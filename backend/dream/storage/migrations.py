"""Preserve asset IDs/anchors while retiring old URL keys that lowercased paths."""
from __future__ import annotations

from collections import defaultdict
import logging

from .assets import canonical_asset_key

log = logging.getLogger("dream.storage")


async def migrate_asset_keys(con) -> None:
    async with con.transaction():
        # Serialize bootstrap and block asset writers while moving unique keys.
        await con.execute("LOCK TABLE assets IN SHARE ROW EXCLUSIVE MODE")
        rows = await con.fetch("SELECT id,type,key,payload FROM assets WHERE type IN ('service','endpoint') ORDER BY id")
        groups, targets = defaultdict(list), {}
        for row in rows:
            if row["key"].startswith("legacy-asset:"):
                continue
            try:
                key = canonical_asset_key(row["type"], row["payload"])
            except ValueError:
                targets[row["id"]] = f"legacy-asset:{row['id']}"
                continue
            groups[(row["type"], key)].append(row)
        for (_, key), members in groups.items():
            winner = min(members, key=lambda r: (r["key"] != key, r["id"]))
            for row in members:
                target = key if row["id"] == winner["id"] else f"legacy-asset:{row['id']}"
                if row["key"] != target:
                    targets[row["id"]] = target
        # Two phases also handle key swaps. Everything, including temporary keys, is atomic.
        for aid in targets:
            await con.execute("UPDATE assets SET key=$2 WHERE id=$1", aid, f"migration-asset:{aid}")
        for aid, key in targets.items():
            await con.execute("UPDATE assets SET key=$2 WHERE id=$1", aid, key)
        if targets:
            log.warning("updated %d legacy asset keys; IDs/anchors preserved, historical merged observations not split", len(targets))
