"""AsmMixin — Web ASM targets, scan snapshots, scored exposures and drifts.

Targets are global (one per web app origin). Snapshots and exposures carry this store's
exploration_id; a NULL exploration_id is a manual scan outside any campaign. Every write of an
exposure goes through add_exposure, so identity and score are always computed the same way.
"""
from __future__ import annotations

import re

from ..asm.scoring import ASSET_TYPES, normalize_identifier, score_exposure
from ..scope import ScopePolicy, ScopeRule, authority, origin
from .base import scrub, validate_id

SOURCES = ("asm_prescan", "agent_runtime")
TEST_STATUSES = ("untested", "queued", "testing", "tested", "exploited", "ignored")
# Progress states never overwrite a finding or an operator's ignore; see set_exposure_status.
_PROGRESS = ("queued", "testing", "tested")
SNAPSHOT_STATUSES = ("completed", "partial", "failed")
DRIFT_CHANGES = ("added", "removed", "changed")
_METHOD = re.compile(r"^[A-Z]{1,16}$")
MAX_PAGE = 500


def _target_base_url(rule: ScopeRule) -> str:
    """The web origin a first scope rule names; a CIDR names no single app to target."""
    if rule.kind == "url":
        return rule.value
    if rule.kind == "cidr":
        raise ValueError("a cidr scope needs an existing URL target; add the target URL first")
    return "http://" + (rule.value if rule.kind == "host_port" else authority(rule.value))


MAX_SIGNALS = 20
_SIGNAL_FIELDS = ("tool", "id", "name", "severity", "matched_url")


def _signals(values) -> list[dict]:
    """Scanner candidates, deduped by (tool, id) with the first kept; tool output is untrusted text."""
    if not isinstance(values, (list, tuple)):
        raise ValueError("signals must be a list")
    out: dict[tuple, dict] = {}
    for v in values:
        if isinstance(v, dict) and isinstance(v.get("tool"), str) and isinstance(v.get("id"), str):
            clean = {k: str(v.get(k) or "")[:300] for k in _SIGNAL_FIELDS}
            out.setdefault((clean["tool"], clean["id"]), clean)
    return list(out.values())[:MAX_SIGNALS]


def _names(values, field: str) -> list[str]:
    if not isinstance(values, (list, tuple)) or not all(isinstance(v, str) and v for v in values):
        raise ValueError(f"{field} must be a list of non-empty strings")
    return sorted(set(scrub(list(values))))


class AsmMixin:
    # ---- targets (global) ------------------------------------------------

    async def upsert_asm_target(self, name: str, base_url: str, scope_rules=None,
                                profile: str = "quick-web-surface") -> int:
        """Create or update the target for base_url's origin. Scope defaults to that origin only."""
        if not isinstance(name, str) or not name.strip():
            raise ValueError("target name is required")
        base = origin(base_url)
        rules = scope_rules if scope_rules is not None else [{"kind": "url", "value": base}]
        if not isinstance(rules, list) or not rules:
            raise ValueError("scope_rules must be a non-empty list")
        # Store the canonical form ScopePolicy will parse again; rejects malformed rules up front.
        canonical = [{"kind": r.kind, "value": r.value}
                     for r in (ScopeRule.parse(item.get("kind"), item.get("value"))
                               for item in rules if isinstance(item, dict))]
        if len(canonical) != len(rules):
            raise ValueError("each scope rule must be an object with kind and value")
        async with self.pool.acquire() as con:
            return await con.fetchval(
                "INSERT INTO asm_targets(name, base_url, scope_rules, profile) VALUES($1,$2,$3,$4) "
                "ON CONFLICT (base_url) DO UPDATE SET name=EXCLUDED.name, scope_rules=EXCLUDED.scope_rules, "
                "profile=EXCLUDED.profile, updated_at=now() RETURNING id",
                scrub(name.strip()), base, canonical, profile)

    # ---- campaign scope: the authorization boundary every HTTP path enforces ----

    async def campaign_target(self) -> dict | None:
        async with self.pool.acquire() as con:
            row = await con.fetchrow(
                "SELECT t.* FROM explorations e JOIN asm_targets t ON t.id=e.asm_target_id WHERE e.id=$1",
                self.exp_id)
        return dict(row) if row else None

    async def scope_policy(self) -> ScopePolicy:
        async with self.pool.acquire() as con:
            return await self._scope_policy(con)

    async def _scope_policy(self, con) -> ScopePolicy:
        return await self._scope_policy_for_ids(con, [self.exp_id])

    async def _scope_policy_for_ids(self, con, task_ids: list[int]) -> ScopePolicy:
        """Rules of the ASM targets linked to these campaigns. No linked target = empty = refuse all."""
        rows = await con.fetch(
            "SELECT t.scope_rules FROM explorations e JOIN asm_targets t ON t.id=e.asm_target_id "
            # An operator-revoked target ([] rules) contributes nothing: refuse, don't error.
            "WHERE e.id=ANY($1::bigint[]) AND jsonb_array_length(t.scope_rules) > 0", task_ids)
        return ScopePolicy.from_rows([dict(r) for r in rows])

    async def set_asm_target_scope(self, target_id: int, scope_rules: list) -> list[dict]:
        """Operator replaces a target's scope; [] revokes it. Every campaign on the target is affected
        immediately: each HTTP path re-reads scope_policy per request."""
        validate_id(target_id, "target_id")
        if not isinstance(scope_rules, list):
            raise ValueError("scope_rules must be a list")
        canonical = []
        for item in scope_rules:
            if not isinstance(item, dict):
                raise ValueError("each scope rule must be an object with kind and value")
            rule = ScopeRule.parse(item.get("kind"), item.get("value"))
            if {"kind": rule.kind, "value": rule.value} not in canonical:
                canonical.append({"kind": rule.kind, "value": rule.value})
        async with self.pool.acquire() as con:
            if await con.execute("UPDATE asm_targets SET scope_rules=$2, updated_at=now() WHERE id=$1",
                                 target_id, canonical) != "UPDATE 1":
                raise ValueError("target not found")
        return canonical

    async def _attack_surface(self, con, limit: int = 10) -> dict:
        """The planner's per-round view: status counts, the riskiest untested exposures, and surface that
        appeared in the target's latest scan (new drifts). IDs are ints: the planner passes them back."""
        counts = {r["test_status"]: r["c"] for r in await con.fetch(
            "SELECT test_status, count(*) AS c FROM asm_exposures WHERE exploration_id=$1 GROUP BY 1", self.exp_id)}
        top = await con.fetch(
            "SELECT id, identifier, method, asset_type, exposure_score, auth_required, params, "
            "ARRAY(SELECT f->>'factor' FROM jsonb_array_elements(risk_factors) f) AS risk_factors "
            "FROM asm_exposures WHERE exploration_id=$1 AND test_status='untested' "
            "ORDER BY exposure_score DESC, id LIMIT $2", self.exp_id, limit)
        drifts = await con.fetch(
            "SELECT x.id, d.identifier, d.method, x.exposure_score, x.test_status FROM asm_drifts d "
            "JOIN explorations e ON e.id=$1 AND e.asm_target_id=d.target_id "
            "JOIN asm_exposures x ON x.exploration_id=$1 AND x.identifier=d.identifier AND x.method=d.method "
            "WHERE d.change='added' AND d.snapshot_id=(SELECT max(id) FROM asm_snapshots s "
            "WHERE s.target_id=d.target_id AND s.status IN ('completed','partial')) "
            "ORDER BY x.exposure_score DESC LIMIT $2", self.exp_id, limit)
        return {"total": sum(counts.values()), "by_status": counts,
                "untested_top": [dict(r) for r in top], "new_drifts": [dict(r) for r in drifts]}

    async def _coverage(self, con) -> dict:
        """Campaign coverage of its attack surface (same shape the report/overview always used):
        in_scope = exposures not ignored, tested = exposures tested or exploited."""
        row = await con.fetchrow(
            "SELECT count(*) FILTER (WHERE test_status<>'ignored') AS in_scope, "
            "count(*) FILTER (WHERE test_status IN ('tested','exploited')) AS tested "
            "FROM asm_exposures WHERE exploration_id=$1", self.exp_id)
        in_scope, tested = row["in_scope"], row["tested"]
        return {"in_scope": in_scope, "tested": tested,
                "pct": round(tested / in_scope * 100, 1) if in_scope else 0.0}

    async def scope_hosts(self) -> list[str]:
        """Display helper. Authorization must use scope_policy, not these strings."""
        return [rule.value for rule in (await self.scope_policy()).rules]

    async def add_task_scope(self, kind: str, value: str, reason: str = "") -> str:
        """Authorize a scope rule for this campaign through its ASM target.

        No target yet: create (or reuse) the target for the rule's origin and link the campaign.
        A target is shared by every campaign against that app, so an agent may only extend a target
        no other campaign uses; a shared target's scope is changed by the operator via the ASM API."""
        rule = ScopeRule.parse(kind, value)
        entry = {"kind": rule.kind, "value": rule.value}
        async with self.pool.acquire() as con, con.transaction():
            target_id = await con.fetchval(
                "SELECT asm_target_id FROM explorations WHERE id=$1 FOR UPDATE", self.exp_id)
            if target_id is None:
                base = _target_base_url(rule)
                target_id = await con.fetchval(
                    "INSERT INTO asm_targets(name, base_url, scope_rules) VALUES($1,$2,$3) "
                    "ON CONFLICT (base_url) DO UPDATE SET updated_at=asm_targets.updated_at RETURNING id",
                    base, base, [entry])
                await con.execute("UPDATE explorations SET asm_target_id=$2 WHERE id=$1", self.exp_id, target_id)
            rules = await con.fetchval(
                "SELECT scope_rules FROM asm_targets WHERE id=$1 FOR UPDATE", target_id)
            if entry in rules:
                return f"scope target #{target_id} authorizes {rule.kind}={rule.value} for this campaign"
            if await con.fetchval("SELECT EXISTS(SELECT 1 FROM explorations WHERE asm_target_id=$1 AND id<>$2)",
                                  target_id, self.exp_id):
                return (f"scope rule {rule.kind}={rule.value} not added: target #{target_id} is shared with "
                        "other campaigns; the operator must extend its scope in Attack Surface (ASM)")
            await con.execute(
                "UPDATE asm_targets SET scope_rules = scope_rules || $2::jsonb, updated_at=now() WHERE id=$1",
                target_id, [entry])
        return f"scope target #{target_id} now includes {rule.kind}={rule.value}" + (f" ({reason})" if reason else "")

    # ---- snapshots ---------------------------------------------------------

    async def start_asm_snapshot(self, target_id: int, profile: str) -> int:
        validate_id(target_id, "target_id")
        async with self.pool.acquire() as con:
            return await con.fetchval(
                "INSERT INTO asm_snapshots(target_id, exploration_id, profile) VALUES($1,$2,$3) RETURNING id",
                target_id, self.exp_id, profile)

    async def finish_asm_snapshot(self, snapshot_id: int, status: str, surface: list,
                                  error: str | None = None) -> None:
        validate_id(snapshot_id, "snapshot_id")
        if status not in SNAPSHOT_STATUSES:
            raise ValueError(f"snapshot status must be one of {', '.join(SNAPSHOT_STATUSES)}")
        async with self.pool.acquire() as con:
            await con.execute(
                "UPDATE asm_snapshots SET status=$2, surface=$3, error=$4, finished_at=now() WHERE id=$1",
                snapshot_id, status, scrub(surface), error and scrub(error)[:2000])

    async def previous_asm_snapshot(self, target_id: int, before_id: int) -> dict | None:
        """The target's latest usable (completed/partial) snapshot older than before_id, for drift."""
        validate_id(target_id, "target_id")
        validate_id(before_id, "before_id")
        async with self.pool.acquire() as con:
            row = await con.fetchrow(
                "SELECT id, surface FROM asm_snapshots WHERE target_id=$1 AND id<$2 "
                "AND status IN ('completed','partial') ORDER BY id DESC LIMIT 1", target_id, before_id)
        return dict(row) if row else None

    async def seed_from_manual_scan(self, target_id: int, max_age_hours: int) -> dict | None:
        """Copy the target's manual-scan inventory into this campaign when its latest usable manual
        snapshot finished within max_age_hours, so the campaign starts from it instead of rescanning.
        Copies start untested (an operator's ignore is kept). Returns {snapshot_id, profile, exposures}
        or None when there is no fresh manual snapshot."""
        validate_id(target_id, "target_id")
        async with self.pool.acquire() as con, con.transaction():
            snap = await con.fetchrow(
                "SELECT id, profile FROM asm_snapshots WHERE target_id=$1 AND exploration_id IS NULL "
                "AND status IN ('completed','partial') AND finished_at > now() - make_interval(hours => $2) "
                "ORDER BY id DESC LIMIT 1", target_id, max_age_hours)
            if snap is None:
                return None
            result = await con.execute(
                "INSERT INTO asm_exposures(target_id, exploration_id, snapshot_id, identifier, method, asset_type, "
                "params, tech_stack, auth_required, exposure_score, risk_factors, source, hygiene, signals, test_status) "
                "SELECT target_id, $2, snapshot_id, identifier, method, asset_type, params, tech_stack, auth_required, "
                "exposure_score, risk_factors, source, hygiene, signals, "
                "CASE WHEN test_status='ignored' THEN 'ignored' ELSE 'untested' END "
                "FROM asm_exposures WHERE target_id=$1 AND exploration_id IS NULL "
                "ON CONFLICT (target_id, exploration_id, identifier, method) DO NOTHING",
                target_id, self.exp_id)
        return {"snapshot_id": snap["id"], "profile": snap["profile"], "exposures": int(result.split()[-1])}

    # ---- exposures ---------------------------------------------------------

    async def add_exposure(self, target_id: int, url: str, *, asset_type: str, method: str = "GET",
                           params=(), tech_stack=(), auth_required: bool | None = None,
                           source: str = "asm_prescan", snapshot_id: int | None = None,
                           hygiene=(), signals=()) -> dict:
        """Insert or re-observe an exposure. Re-observation refreshes what was seen and the score but
        never resets test_status, findings_count or the original source. Returns id/score/created."""
        validate_id(target_id, "target_id")
        if snapshot_id is not None:
            validate_id(snapshot_id, "snapshot_id")
        if asset_type not in ASSET_TYPES:
            raise ValueError(f"asset_type must be one of {', '.join(ASSET_TYPES)}")
        if source not in SOURCES:
            raise ValueError(f"source must be one of {', '.join(SOURCES)}")
        method = method.upper() if isinstance(method, str) else ""
        if not _METHOD.match(method):
            raise ValueError("method must be an HTTP method token such as GET or POST")
        if auth_required is not None and not isinstance(auth_required, bool):
            raise ValueError("auth_required must be true, false or null")
        identifier = normalize_identifier(url)
        params, tech_stack = _names(params, "params"), _names(tech_stack, "tech_stack")
        hygiene, signals = _names(hygiene, "hygiene"), _signals(signals)
        async with self.pool.acquire() as con, con.transaction():
            # A re-observation adds knowledge: merge with what is stored, then score the merged view.
            known = await con.fetchrow(
                "SELECT params, tech_stack, auth_required, hygiene, signals FROM asm_exposures WHERE target_id=$1 "
                "AND exploration_id IS NOT DISTINCT FROM $2 AND identifier=$3 AND method=$4 FOR UPDATE",
                target_id, self.exp_id, identifier, method)
            if known is not None:
                params = sorted(set(params) | set(known["params"]))
                tech_stack = sorted(set(tech_stack) | set(known["tech_stack"]))
                auth_required = known["auth_required"] if auth_required is None else auth_required
                hygiene = sorted(set(hygiene) | set(known["hygiene"]))
                signals = _signals(list(known["signals"]) + signals)
            score, factors = score_exposure(asset_type=asset_type, identifier=identifier,
                                            auth_required=auth_required, params=params,
                                            hygiene=hygiene, signals=signals)
            row = await con.fetchrow(
                "INSERT INTO asm_exposures(target_id, exploration_id, snapshot_id, identifier, method, "
                "asset_type, params, tech_stack, auth_required, exposure_score, risk_factors, source, "
                "hygiene, signals) VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14) "
                # Same 4 columns as uq_asm_exposure (NULLS NOT DISTINCT, so manual scans merge too).
                "ON CONFLICT (target_id, exploration_id, identifier, method) DO UPDATE SET asset_type=EXCLUDED.asset_type, "
                "params=EXCLUDED.params, tech_stack=EXCLUDED.tech_stack, auth_required=EXCLUDED.auth_required, "
                "exposure_score=EXCLUDED.exposure_score, risk_factors=EXCLUDED.risk_factors, "
                "hygiene=EXCLUDED.hygiene, signals=EXCLUDED.signals, updated_at=now() "
                "RETURNING id, exposure_score, (xmax = 0) AS created",
                target_id, self.exp_id, snapshot_id, identifier, method, asset_type, params, tech_stack,
                auth_required, score, factors, source, hygiene, signals)
        return {"id": row["id"], "identifier": identifier, "exposure_score": row["exposure_score"],
                "created": row["created"]}

    async def list_exposures(self, *, test_status: str | None = None, min_score: int = 0,
                             tech: str | None = None, limit: int = 100) -> list[dict]:
        """This campaign's exposures, highest risk first (the orchestrator's read path)."""
        if test_status is not None and test_status not in TEST_STATUSES:
            raise ValueError(f"test_status must be one of {', '.join(TEST_STATUSES)}")
        if type(min_score) is not int or not 0 <= min_score <= 100:
            raise ValueError("min_score must be an integer between 0 and 100")
        if type(limit) is not int or not 1 <= limit <= MAX_PAGE:
            raise ValueError(f"limit must be between 1 and {MAX_PAGE}")
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT * FROM asm_exposures WHERE exploration_id IS NOT DISTINCT FROM $1 "
                "AND ($2::text IS NULL OR test_status=$2) AND exposure_score >= $3 "
                "AND ($4::text IS NULL OR tech_stack ? $4) "
                "ORDER BY exposure_score DESC, id LIMIT $5",
                self.exp_id, test_status, min_score, tech, limit)
        return [dict(r) for r in rows]

    async def set_exposure_status(self, exposure_id: int, status: str) -> bool:
        """Move an exposure of this campaign to status. Progress states (queued/testing/tested) never
        overwrite 'exploited' or 'ignored', so a later clean branch cannot erase a finding and an
        operator's ignore is not re-queued. Returns False when refused or not in this campaign."""
        validate_id(exposure_id, "exposure_id")
        if status not in TEST_STATUSES:
            raise ValueError(f"test_status must be one of {', '.join(TEST_STATUSES)}")
        async with self.pool.acquire() as con:
            result = await con.execute(
                "UPDATE asm_exposures SET test_status=$3, updated_at=now() "
                "WHERE id=$1 AND exploration_id IS NOT DISTINCT FROM $2 "
                "AND NOT ($3 = ANY($4::text[]) AND test_status IN ('exploited','ignored'))",
                exposure_id, self.exp_id, status, list(_PROGRESS))
        return result == "UPDATE 1"

    async def record_exposure_finding(self, exposure_id: int) -> bool:
        """A finding was confirmed on this exposure: mark it exploited and count it."""
        validate_id(exposure_id, "exposure_id")
        async with self.pool.acquire() as con:
            result = await con.execute(
                "UPDATE asm_exposures SET test_status='exploited', findings_count=findings_count+1, "
                "updated_at=now() WHERE id=$1 AND exploration_id IS NOT DISTINCT FROM $2",
                exposure_id, self.exp_id)
        return result == "UPDATE 1"

    # ---- drifts --------------------------------------------------------------

    async def record_drifts(self, target_id: int, snapshot_id: int, previous_snapshot_id: int | None,
                            changes: list[dict]) -> int:
        """Store the diff between two snapshots of a target. changes: [{identifier, method, change, detail}]."""
        validate_id(target_id, "target_id")
        validate_id(snapshot_id, "snapshot_id")
        if previous_snapshot_id is not None:
            validate_id(previous_snapshot_id, "previous_snapshot_id")
        rows = []
        for c in changes:
            if c.get("change") not in DRIFT_CHANGES:
                raise ValueError(f"drift change must be one of {', '.join(DRIFT_CHANGES)}")
            rows.append((target_id, snapshot_id, previous_snapshot_id, c["identifier"], c["method"],
                         c["change"], scrub(c.get("detail") or {})))
        if not rows:
            return 0
        async with self.pool.acquire() as con:
            await con.executemany(
                "INSERT INTO asm_drifts(target_id, snapshot_id, previous_snapshot_id, identifier, method, "
                "change, detail) VALUES($1,$2,$3,$4,$5,$6,$7) "
                "ON CONFLICT (snapshot_id, identifier, method) DO NOTHING", rows)
        return len(rows)

    async def list_drifts(self, target_id: int, snapshot_id: int | None = None) -> list[dict]:
        """Drifts of one snapshot, or of the target's latest snapshot that has any."""
        validate_id(target_id, "target_id")
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT * FROM asm_drifts WHERE target_id=$1 AND snapshot_id = COALESCE($2::bigint, "
                "(SELECT max(snapshot_id) FROM asm_drifts WHERE target_id=$1)) ORDER BY change, identifier, method",
                target_id, snapshot_id)
        return [dict(r) for r in rows]
