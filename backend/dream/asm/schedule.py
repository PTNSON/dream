"""Manual and periodic ASM scans started from the API process (no campaign).

start_manual_scan is shared by POST /api/asm/targets/{id}/scans and the scheduler loop. The loop
claims due targets with one UPDATE … RETURNING, so two API processes never start the same scan.
"""
from __future__ import annotations

import asyncio
import logging
import os

from ..config import CONFIG
from .prescan import ManualScanStore, run_prescan
from .profiles import load_profile

log = logging.getLogger("dream.asm")
TICK_SECONDS = 60
INTERVAL_RANGE = (30, 10080)  # minutes; same bounds as the schema CHECK

_CLAIM_DUE = """
UPDATE asm_targets t SET next_scan_at = now() + make_interval(mins => t.scan_interval_minutes)
WHERE t.id IN (SELECT id FROM asm_targets WHERE scan_interval_minutes IS NOT NULL
               AND next_scan_at <= now() FOR UPDATE SKIP LOCKED)
  AND t.scan_interval_minutes IS NOT NULL AND t.next_scan_at <= now()
RETURNING t.*"""


def start_manual_scan(pool, running: dict, record: dict, profile: str | None = None) -> dict:
    """Start a background scan of a target record; ValueError if one is already running for it."""
    profile = profile or record["profile"]
    load_profile(profile)
    target_id = record["id"]
    if (task := running.get(target_id)) is not None and not task.done():
        raise ValueError("a scan of this target is already running")
    store = ManualScanStore(pool, record)
    workdir = os.path.join(CONFIG.command_workdir, f"asm-target{target_id}")

    async def work():
        summary = await run_prescan(store, target_id, record["base_url"], profile, workdir=workdir)
        log.info("asm scan of %s: %s", record["base_url"], summary)
    running[target_id] = asyncio.create_task(work())  # kept referenced until the next scan replaces it
    return {"target_id": str(target_id), "profile": profile, "state": "started"}


async def claim_due(pool) -> list[dict]:
    async with pool.acquire() as con:
        return [dict(r) for r in await con.fetch(_CLAIM_DUE)]


async def service(pool, running: dict, tick: float = TICK_SECONDS) -> None:
    """Scheduler loop: every tick, start a scan for each due target (a failed scan keeps its schedule)."""
    while True:
        try:
            for record in await claim_due(pool):
                try:
                    start_manual_scan(pool, running, record)
                except ValueError as error:  # already running, or the profile file was removed
                    log.info("scheduled asm scan of %s skipped: %s", record["base_url"], error)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 — one bad tick (DB restart) must not end the scheduler
            log.exception("asm scheduler tick failed")
        await asyncio.sleep(tick)
