"""ASM pre-scan: one snapshot = scan -> score/persist exposures -> diff against the previous snapshot.

run_prescan never raises: a campaign must start even when the target is down or the scan breaks.
The outcome is recorded on the snapshot (completed / partial / failed) instead.
"""
from __future__ import annotations

import logging

from ..scope import ScopePolicy
from ..storage import Store
from .profiles import DEFAULT_PROFILE, load_profile
from .scanner import Fetch, _classify, scan_surface
from .vulnscan import exposure_for, vuln_scan

log = logging.getLogger("dream.asm")


class ManualScanStore(Store):
    """Store for a scan started from the ASM page (no campaign): the scope is the target's own rules,
    still enforced by the scope-checked HTTP engine."""

    def __init__(self, pool, target: dict):
        super().__init__(pool, None)
        self._rules = target["scope_rules"]

    async def scope_policy(self) -> ScopePolicy:
        return ScopePolicy.from_rows([{"scope_rules": self._rules}] if self._rules else [])

    # shortcut: manual-scan traffic is not kept as HTTP evidence (evidence rows belong to a campaign);
    # give evidence a nullable campaign if operators need to audit manual scans.
    async def record_evidence(self, **_) -> None:
        return None

    async def append_activity(self, *_, **__) -> None:
        return None


def scoped_fetch(store, workdir: str) -> Fetch:
    """The production fetch: the same scope-checked, evidence-recording engine as the agents' WebRequest."""
    from ..tools.web import _scoped_do

    async def fetch(method: str, url: str, follow_redirects: bool = True) -> dict:
        return await _scoped_do(store, None, workdir, method, url, None, None, None,
                                follow_redirects=follow_redirects, spill_body=False)
    return fetch


def diff_surface(previous: list[dict], current: list[dict]) -> list[dict]:
    """added / removed / changed (score moved) between two snapshot surfaces."""
    before = {(s["identifier"], s["method"]): s.get("exposure_score") for s in previous}
    after = {(s["identifier"], s["method"]): s.get("exposure_score") for s in current}
    changes = [{"identifier": i, "method": m, "change": "added", "detail": {"exposure_score": after[(i, m)]}}
               for i, m in after.keys() - before.keys()]
    changes += [{"identifier": i, "method": m, "change": "removed", "detail": {"exposure_score": before[(i, m)]}}
                for i, m in before.keys() - after.keys()]
    changes += [{"identifier": i, "method": m, "change": "changed",
                 "detail": {"from": before[(i, m)], "to": after[(i, m)]}}
                for i, m in after.keys() & before.keys() if before[(i, m)] != after[(i, m)]]
    return sorted(changes, key=lambda c: (c["change"], c["identifier"], c["method"]))


async def add_signals(store, target_id: int, snapshot: int, hits: list[dict],
                      surface: dict, details: dict) -> int:
    """Attach scanner hits to their exposures (creating one for an unseen in-origin URL); updates
    surface scores in place. Returns how many exposures received signals."""
    known = {}
    for (identifier, method), row in surface.items():
        if identifier not in known or method == "GET":
            known[identifier] = row
    grouped: dict[str, tuple[dict | None, list]] = {}
    for hit in hits:
        try:
            identifier, row = exposure_for(hit, known)
        except ValueError:
            continue
        grouped.setdefault(identifier if row is None else row["identifier"], (row, []))[1].append(hit)
    for identifier, (row, signals) in grouped.items():
        method = row["method"] if row else "GET"
        kind = details.get((identifier, method), {}).get("asset_type") or _classify(identifier)
        try:
            x = await store.add_exposure(target_id, identifier, asset_type=kind, method=method,
                                         signals=signals, source="asm_prescan", snapshot_id=snapshot)
        except ValueError as error:
            log.debug("asm signal skipped for %r: %s", identifier, error)
            continue
        surface[(x["identifier"], method)] = {"identifier": x["identifier"], "method": method,
                                              "exposure_score": x["exposure_score"]}
    return len(grouped)


async def run_prescan(store, target_id: int, base_url: str, profile_key: str = DEFAULT_PROFILE, *,
                      fetch: Fetch | None = None, workdir: str = ".", vuln_options: dict | None = None) -> dict:
    """vuln_options: test hooks passed to vulnscan.vuln_scan (runner/proxy/which)."""
    summary = {"snapshot_id": None, "status": "failed", "exposures": 0, "drifts": 0, "requests": 0}
    try:
        summary["snapshot_id"] = snapshot = await store.start_asm_snapshot(target_id, profile_key)
        profile = load_profile(profile_key)
        result = await scan_surface(base_url, profile, fetch or scoped_fetch(store, workdir))
        surface, details, rejected = {}, {}, 0
        for item in result.items:
            try:
                x = await store.add_exposure(
                    target_id, item["url"], asset_type=item["asset_type"], method=item["method"],
                    params=item["params"], tech_stack=item["tech_stack"], auth_required=item["auth_required"],
                    hygiene=item["hygiene"], source="asm_prescan", snapshot_id=snapshot)
            except ValueError as error:  # a malformed path mined from JS; skip it, keep the rest
                rejected += 1
                log.debug("asm prescan skipped %r: %s", item["url"], error)
                continue
            key = (x["identifier"], item["method"])
            surface[key] = {"identifier": x["identifier"], "method": item["method"],
                            "exposure_score": x["exposure_score"]}
            details[key] = {"asset_type": item["asset_type"], "params": item["params"]}
        errors = result.errors + ([f"{rejected} discovered paths were not valid URLs"] if rejected else [])
        if surface and profile.vuln_scan is not None:
            vuln = await vuln_scan(store, base_url, profile.vuln_scan,
                                   [row | details[key] for key, row in surface.items()], **(vuln_options or {}))
            summary["vuln_scan"] = {"status": vuln["status"], "reason": vuln.get("reason"),
                                    "signals": len(vuln["hits"])}
            summary["vuln_scan"]["exposures"] = await add_signals(
                store, target_id, snapshot, vuln["hits"], surface, details)
            if vuln["status"] == "skipped":
                log.info("asm vuln scan skipped for %s: %s", base_url, vuln.get("reason"))
            elif vuln["status"] == "partial":
                errors.append("vulnerability scan stopped at its time budget")
        status = ("failed" if not surface else
                  "partial" if errors or result.truncated else "completed")
        await store.finish_asm_snapshot(snapshot, status, list(surface.values()),
                                        "; ".join(errors[:5]) or None)
        summary.update(status=status, exposures=len(surface), requests=result.requests)
    except Exception as error:  # noqa: BLE001 — never block campaign start; the snapshot records it
        log.exception("asm prescan failed for target %s", target_id)
        if summary["snapshot_id"] is not None:
            try:
                await store.finish_asm_snapshot(summary["snapshot_id"], "failed", [], str(error))
            except Exception:  # noqa: BLE001 — the DB itself is failing; the log above has the cause
                log.exception("could not record failed asm snapshot %s", summary["snapshot_id"])
        summary["status"] = "failed"
        return summary
    if summary["status"] == "failed":  # a failed scan must not report the whole surface as removed
        return summary
    try:  # separate step: a drift error must not undo the snapshot that is already saved
        previous = await store.previous_asm_snapshot(target_id, snapshot)
        if previous is not None:
            summary["drifts"] = await store.record_drifts(
                target_id, snapshot, previous["id"], diff_surface(previous["surface"], list(surface.values())))
    except Exception:  # noqa: BLE001
        log.exception("asm drift recording failed for snapshot %s", snapshot)
    return summary
