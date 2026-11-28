"""ExplorationMixin — the per-task progress graph.

goal / intent / fact / finding nodes + spawns / derived_from / yields / proves edges,
plus the frontier (atomic claim), activity trace, and the shared planner todolist.
"""
from __future__ import annotations

from typing import Optional

from ..config import CONFIG
from ..execution import actions_allowed, require_actions
from .base import literal_contains, scrub, validate_id


# Overview text budget (ScopeWeaver graphOverviewData): the snapshot carries summaries +
# IDs, not full payloads. Long string fields are capped per-field and the whole snapshot
# shares one total budget; node_detail still returns the full payload on demand.
_OVERVIEW_SUMMARY_CAP = 800
_OVERVIEW_FIELD_CAP = 400


class _TextBudget:
    """Shared character budget across one overview; records whether anything was cut."""

    def __init__(self, total: int):
        self.remaining = max(0, total)
        self.truncated = False

    def take(self, text: str, cap: int) -> str:
        n = min(len(text), cap, self.remaining)
        if n < len(text):
            self.truncated = True
        self.remaining -= n
        return text[:n] + ("…" if n < len(text) else "")


def _slim_payload(payload, budget: _TextBudget):
    """Cap long string fields from the shared budget; keep IDs/counts/lists intact."""
    if not isinstance(payload, dict):
        return payload
    slim = {}
    for key, value in payload.items():
        if isinstance(value, str):
            cap = _OVERVIEW_SUMMARY_CAP if key in ("summary", "title") else _OVERVIEW_FIELD_CAP
            slim[key] = budget.take(value, cap)
        else:
            slim[key] = value
    return slim


class ExplorationMixin:
    # ---- goals ------------------------------------------------------------

    async def add_goal(self, text: str, vulnclass: str = "") -> int:
        async with self.pool.acquire() as con:
            return await con.fetchval(
                "INSERT INTO exploration_nodes(exploration_id, kind, payload, state) "
                "VALUES($1,'goal',$2,'open') RETURNING id",
                self.exp_id, {"text": text, "vulnclass": vulnclass},
            )

    async def prove_goal(self, goal_id: int, evidence_id: int, reason: str) -> bool:
        validate_id(goal_id, "goal_id")
        validate_id(evidence_id, "evidence_id")
        if not isinstance(reason, str) or not scrub(reason).strip():
            raise ValueError("reason must explain why this evidence satisfies the goal")
        reason = scrub(reason).strip()
        async with self.pool.acquire() as con:
            async with con.transaction():
                # Stable lock order serializes competing proofs and protects the evidence
                # state through commit (e.g. a concurrent retest dismissing a finding).
                rows = await con.fetch(
                    "SELECT id, kind, state, exploration_id FROM exploration_nodes "
                    "WHERE (exploration_id=$1 OR (kind IN ('fact','finding') AND exploration_id IN "
                    "(SELECT source_task_id FROM task_sources WHERE exploration_id=$1))) "
                    "AND id=ANY($2::bigint[]) ORDER BY id FOR UPDATE",
                    self.exp_id, [goal_id, evidence_id])
                nodes = {r["id"]: r for r in rows}
                goal, evidence = nodes.get(goal_id), nodes.get(evidence_id)
                if not goal or goal["kind"] != "goal" or goal['exploration_id'] != self.exp_id:
                    raise ValueError("goal_id must be a goal in this task")
                if (not evidence or evidence["kind"] not in ("fact", "finding")
                        or evidence["state"] != "confirmed"):
                    raise ValueError("evidence_id must be a confirmed fact/finding in this task or a direct source")
                if goal["state"] != "open":
                    return False  # Never overwrite the winning proof or revive an abandoned goal.
                await con.execute(
                    "UPDATE exploration_nodes SET state='met', completed_at=now(), updated_at=now(), "
                    "payload=payload || $3::jsonb WHERE id=$1 AND exploration_id=$2",
                    goal_id, self.exp_id, {"proof": {"evidence_id": evidence_id, "reason": reason}})
                if evidence['exploration_id'] == self.exp_id:
                    await self._add_edge(con, evidence_id, goal_id, "proves")
                else:
                    await con.execute("UPDATE exploration_nodes SET payload=jsonb_set(payload,'{proof,source_task_id}',to_jsonb($2::bigint)) WHERE id=$1", goal_id, evidence['exploration_id'])
        return True

    async def has_open_goal(self) -> bool:
        async with self.pool.acquire() as con:
            return await con.fetchval(
                "SELECT EXISTS(SELECT 1 FROM exploration_nodes "
                "WHERE exploration_id=$1 AND kind='goal' AND state='open')",
                self.exp_id,
            )

    async def complete_if_goals_met(self) -> bool:
        """Complete an open task only when it has goals and every goal is met.

        Queued/running intents do not delay success. A terminal task is never revived.
        """
        async with self.pool.acquire() as con:
            async with con.transaction():
                # Read the control barrier in a fresh statement after acquiring
                # the task lock, including a Pause that committed while waiting.
                await con.fetchval('SELECT id FROM explorations WHERE id=$1 FOR UPDATE', self.exp_id)
                return await con.fetchval(
                    "UPDATE explorations SET status='achieved' WHERE id=$1 AND status='open' "
                    "AND NOT EXISTS(SELECT 1 FROM task_executions q WHERE q.exploration_id=$1 "
                    "AND (q.state='paused' OR q.control_action='pause')) "
                    "AND EXISTS(SELECT 1 FROM exploration_nodes WHERE exploration_id=$1 AND kind='goal') "
                    "AND NOT EXISTS(SELECT 1 FROM exploration_nodes WHERE exploration_id=$1 "
                    "AND kind='goal' AND state<>'met') "
                    "AND NOT EXISTS(SELECT 1 FROM exploration_nodes WHERE exploration_id=$1 AND kind='intent' "
                    "AND state IN ('open','running') AND payload->>'operator_one_off'='true') RETURNING id", self.exp_id) is not None

    # ---- intents (frontier) ----------------------------------------------

    async def add_intent(self, summary: str, parent_ids: Optional[list[int]] = None, priority: int = 0,
                         exposure_id: Optional[int] = None) -> int:
        """exposure_id makes this intent an exploit branch (EntryPoint) on one attack-surface exposure."""
        require_actions()
        if parent_ids is not None and not isinstance(parent_ids, list):
            raise ValueError("parent_ids must be a list of node IDs")
        parents = list(dict.fromkeys(validate_id(pid, "parent_id") for pid in (parent_ids or [])))
        if exposure_id is not None:
            validate_id(exposure_id, "exposure_id")
        async with self.pool.acquire() as con:
            async with con.transaction():
                exposure = None
                if exposure_id is not None:
                    exposure = await con.fetchrow(
                        "SELECT identifier, method, asset_type, params, auth_required, test_status "
                        "FROM asm_exposures WHERE id=$1 AND exploration_id=$2 FOR UPDATE", exposure_id, self.exp_id)
                    if exposure is None:
                        raise ValueError(f"exposure_id {exposure_id} is not on this campaign's attack surface")
                    if exposure["test_status"] == "ignored":
                        raise ValueError(f"exposure {exposure_id} is ignored by the operator")
                parent_rows = await con.fetch(
                    "SELECT id, kind, exploration_id FROM exploration_nodes WHERE (exploration_id=$1 OR "
                    "(kind IN ('fact','finding') AND state='confirmed' AND exploration_id IN "
                    "(SELECT source_task_id FROM task_sources WHERE exploration_id=$1))) "
                    "AND id=ANY($2::bigint[]) ORDER BY id FOR SHARE", self.exp_id, parents)
                kinds = {r["id"]: r["kind"] for r in parent_rows}
                for pid in parents:
                    if kinds.get(pid) not in ("fact", "finding", "goal", "intent", "begin"):
                        raise ValueError(f"parent_id {pid} must be a fact/finding/goal/intent/begin in this task")
                require_actions()  # Budget can expire while waiting for the connection/locks.
                source_parents = [{'node_id': r['id'], 'source_task_id': r['exploration_id']} for r in parent_rows if r['exploration_id'] != self.exp_id]
                payload = {"summary": summary}
                if source_parents:
                    payload['source_parents'] = source_parents
                if exposure is not None:  # the worker reads its target surface straight from the intent
                    payload["exposure"] = {k: exposure[k] for k in
                                           ("identifier", "method", "asset_type", "params", "auth_required")}
                nid = await con.fetchval(
                    "INSERT INTO exploration_nodes(exploration_id, kind, payload, state, priority, exposure_id) "
                    "VALUES($1,'intent',$2,'open',$3,$4) RETURNING id",
                    self.exp_id, payload, priority, exposure_id,
                )
                if exposure is not None:
                    await con.execute(
                        "UPDATE asm_exposures SET test_status='queued', updated_at=now() "
                        "WHERE id=$1 AND test_status='untested'", exposure_id)
                for pid in parents:
                    if any(r['node_id'] == pid for r in source_parents):
                        continue
                    kind = kinds[pid]
                    if kind in ("fact", "finding"):
                        await self._add_edge(con, pid, nid, "derived_from")
                        if kind == "finding":  # exploit chain: this branch builds on a proven finding
                            await self._add_edge(con, pid, nid, "chains_to")
                    elif kind in ("goal", "intent", "begin"):
                        await self._add_edge(con, pid, nid, "spawns")
                require_actions()  # Roll back if the budget expired during the writes.
        return nid

    async def frontier(self, limit: int = 20) -> list[dict]:
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT id, payload FROM exploration_nodes "
                "WHERE exploration_id=$1 AND kind='intent' AND state='open' "
                "ORDER BY priority DESC, id ASC LIMIT $2",
                self.exp_id, limit,
            )
        return [dict(r) for r in rows]

    async def claim_next(self, owner: str) -> Optional[dict]:
        """Atomically claim ONE open intent (open->running). Race-proof across workers."""
        if not actions_allowed():
            return None
        async with self.pool.acquire() as con:
            from ..config import CONFIG
            if not actions_allowed():
                return None
            async with con.transaction():
                # Serialize admission with a terminal status update. Do not leave a
                # newly claimed intent running after completion won the race.
                status = await con.fetchval(
                    "SELECT status FROM explorations WHERE id=$1 FOR SHARE", self.exp_id)
                if status != 'open' or not actions_allowed():
                    return None
                if await con.fetchval("SELECT EXISTS(SELECT 1 FROM task_executions WHERE exploration_id=$1 "
                                      "AND (state='paused' OR (state='running' AND control_action IS NOT NULL)))", self.exp_id):
                    return None
                row = await con.fetchrow(
                    """UPDATE exploration_nodes SET state='running', owner=$2,
                   run_deadline_at=CASE WHEN run_started_at IS NULL AND $3::double precision>0
                     THEN clock_timestamp()+$3::double precision*interval '1 second' ELSE run_deadline_at END,
                   run_started_at=COALESCE(run_started_at,clock_timestamp())
                   WHERE id = (
                     SELECT id FROM exploration_nodes
                     WHERE exploration_id=$1 AND kind='intent' AND state='open'
                     ORDER BY priority DESC, id ASC
                     FOR UPDATE SKIP LOCKED LIMIT 1
                   )
                   RETURNING id, payload, exposure_id, extract(epoch FROM run_deadline_at-clock_timestamp())::double precision AS run_remaining_seconds""",
                    self.exp_id, owner, float(CONFIG.run_timeout_seconds),
                )
                if row and row["exposure_id"] is not None:
                    await con.execute(
                        "UPDATE asm_exposures SET test_status='testing', updated_at=now() "
                        "WHERE id=$1 AND test_status NOT IN ('exploited','ignored')", row["exposure_id"])
        return dict(row) if row else None

    async def cas_intent_state(self, intent_id: int, expected: str, new: str,
                               blocked_reason: str = "", recoverable: bool = False) -> bool:
        terminal = new in ("done", "blocked", "exhausted", "stopped")
        async with self.pool.acquire() as con, con.transaction():
            res = await con.execute(
                "UPDATE exploration_nodes SET state=$1, blocked_reason=$5, "
                "completed_at = CASE WHEN $6 THEN now() ELSE NULL END "
                ", payload=CASE WHEN $7 AND EXISTS(SELECT 1 FROM explorations WHERE id=$3 AND status='open') "
                "THEN payload || '{\"_resume_pending\":true}'::jsonb ELSE payload-'_resume_pending' END "
                "WHERE id=$2 AND exploration_id=$3 AND kind='intent' AND state=$4",
                new, intent_id, self.exp_id, expected, (blocked_reason or None), terminal, recoverable,
            )
            if res.endswith("1") and terminal:
                # Clean finish = tested; a blocked/stopped branch returns the exposure to the queue.
                # Never overwrite a finding (exploited) or an operator's ignore.
                await con.execute(
                    "UPDATE asm_exposures x SET test_status=$3, updated_at=now() FROM exploration_nodes n "
                    "WHERE n.id=$1 AND n.exploration_id=$2 AND x.id=n.exposure_id "
                    "AND x.test_status NOT IN ('exploited','ignored')",
                    intent_id, self.exp_id, "tested" if new in ("done", "exhausted") else "untested")
        return res.endswith("1")

    async def has_active_intent(self) -> bool:
        async with self.pool.acquire() as con:
            return await con.fetchval(
                "SELECT EXISTS(SELECT 1 FROM exploration_nodes "
                "WHERE exploration_id=$1 AND kind='intent' AND state IN ('open','running'))",
                self.exp_id,
            )

    # ---- facts / findings (worker write-back) -----------------------------

    async def _check_intent(self, con, intent_id: int) -> None:
        """A result may only be written under an intent of THIS campaign (0/None = no intent)."""
        if intent_id:
            kind = await con.fetchval(
                "SELECT kind FROM exploration_nodes WHERE id=$1 AND exploration_id=$2",
                intent_id, self.exp_id,
            )
            if kind != "intent":
                raise ValueError(f"intent_id {intent_id} is not an intent in this task")

    async def record_fact(self, intent_id: int, summary: str, detail: str = "",
                          confidence: str = "observed", evidence: str = "") -> int:
        async with self.pool.acquire() as con:
            async with con.transaction():
                await self._check_intent(con, intent_id)
                nid = await con.fetchval(
                    "INSERT INTO exploration_nodes(exploration_id, kind, payload, state, exposure_id) "
                    "VALUES($1,'fact',$2,'confirmed',(SELECT exposure_id FROM exploration_nodes "
                    "WHERE id=$3 AND exploration_id=$1)) RETURNING id",
                    self.exp_id,
                    scrub({"summary": summary, "detail": detail, "confidence": confidence, "evidence": evidence}),
                    intent_id or None,
                )
                if intent_id:
                    await self._add_edge(con, intent_id, nid, "yields")
        return nid

    async def report_finding(self, intent_id: int, title: str, detail: str = "",
                            severity: str = "", poc: str = "", cvss_vector: str = "",
                            traffic_refs: Optional[list[dict]] = None,
                            trace_refs: Optional[list[dict]] = None) -> int:
        # A CVSS 3.1 base vector is authoritative: severity is derived from the score,
        # never from the free-text label. An invalid vector rejects the whole report.
        payload = {"title": title, "detail": detail, "severity": severity, "poc": poc}
        if cvss_vector and cvss_vector.strip():
            from ..cvss import evaluate, CvssError
            try:
                scored = evaluate(cvss_vector)
            except CvssError as exc:
                raise ValueError(f"cvss_vector is not a valid CVSS 3.1 base vector: {exc}")
            payload.update(cvss_vector=scored["vector"], cvss_score=scored["score"], severity=scored["severity"])
        async with self.pool.acquire() as con:
            async with con.transaction():
                await self._check_intent(con, intent_id)
                row = await con.fetchrow(
                    "INSERT INTO exploration_nodes(exploration_id, kind, payload, state, exposure_id) "
                    "VALUES($1,'finding',$2,'confirmed',(SELECT exposure_id FROM exploration_nodes "
                    "WHERE id=$3 AND exploration_id=$1)) RETURNING id, exposure_id",
                    self.exp_id,
                    scrub(payload),
                    intent_id or None,
                )
                nid = row["id"]
                if row["exposure_id"] is not None:
                    await con.execute(
                        "UPDATE asm_exposures SET test_status='exploited', findings_count=findings_count+1, "
                        "updated_at=now() WHERE id=$1 AND exploration_id=$2", row["exposure_id"], self.exp_id)
                if intent_id:
                    await self._add_edge(con, intent_id, nid, "yields")
                if traffic_refs is not None or trace_refs is not None:
                    await self._bind_finding_evidence(con, nid, traffic_refs, trace_refs)
        return nid

    async def set_finding_cvss(self, finding_id: int, cvss_vector: str) -> dict:
        """Operator override: re-score a finding from an edited CVSS 3.1 vector.

        An empty vector clears the CVSS fields (severity reverts to whatever label was stored).
        """
        from ..cvss import evaluate, CvssError
        scored = None
        if cvss_vector and cvss_vector.strip():
            try:
                scored = evaluate(cvss_vector)
            except CvssError as exc:
                raise ValueError(f"cvss_vector is not a valid CVSS 3.1 base vector: {exc}")
        async with self.pool.acquire() as con, con.transaction():
            row = await con.fetchrow(
                "SELECT payload FROM exploration_nodes WHERE id=$1 AND exploration_id=$2 AND kind='finding' FOR UPDATE",
                finding_id, self.exp_id)
            if not row:
                raise ValueError("finding not found in this task")
            payload = dict(row["payload"] or {})
            if scored is None:
                payload.pop("cvss_vector", None)
                payload.pop("cvss_score", None)
            else:
                payload.update(cvss_vector=scored["vector"], cvss_score=scored["score"], severity=scored["severity"])
            await con.execute(
                "UPDATE exploration_nodes SET payload=$3, updated_at=now() WHERE id=$1 AND exploration_id=$2",
                finding_id, self.exp_id, scrub(payload))
        return {"finding_id": str(finding_id), **(scored or {"vector": None, "score": None, "severity": payload.get("severity")})}

    async def facts_yielded(self, intent_id: int) -> list[int]:
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT n.id FROM exploration_edges e "
                "JOIN exploration_nodes n ON n.id=e.dst_id "
                "WHERE e.exploration_id=$1 AND e.src_id=$2 AND e.rel='yields' AND n.kind='fact' "
                "ORDER BY n.id",
                self.exp_id, intent_id,
            )
        return [r["id"] for r in rows]

    async def node_detail(self, node_id: int) -> Optional[dict]:
        validate_id(node_id, "node_id")
        async with self.pool.acquire() as con:
            row = await con.fetchrow(
                "SELECT id, kind, state, payload, owner, blocked_reason FROM exploration_nodes "
                "WHERE id=$1 AND exploration_id=$2",
                node_id, self.exp_id,
            )
            if row is None:
                return None
            detail = dict(row)
            detail.update((await self._lineage(con, [node_id]))[node_id])
            detail["exposure_id"] = await con.fetchval(
                "SELECT exposure_id FROM exploration_nodes WHERE id=$1", node_id)
        return detail

    async def _lineage(self, con, node_ids: list[int]) -> dict:
        """Read direct links in one query; exclude legacy edges crossing task boundaries."""
        result = {nid: {"parents": [], "yields": [], "from_intent": None} for nid in node_ids}
        if not result:
            return result
        edges = await con.fetch(
            "SELECT e.src_id, e.dst_id, e.rel, src.kind AS src_kind FROM exploration_edges e "
            "JOIN exploration_nodes src ON src.id=e.src_id AND src.exploration_id=$1 "
            "JOIN exploration_nodes dst ON dst.id=e.dst_id AND dst.exploration_id=$1 "
            "WHERE e.exploration_id=$1 AND (e.src_id=ANY($2::bigint[]) OR e.dst_id=ANY($2::bigint[])) "
            "AND e.rel IN ('spawns','derived_from','yields') ORDER BY e.src_id,e.dst_id,e.rel",
            self.exp_id, list(result))
        for edge in edges:
            src, dst, rel = edge["src_id"], edge["dst_id"], edge["rel"]
            if rel in ("spawns", "derived_from") and dst in result:
                result[dst]["parents"].append(src)
            elif rel == "yields":
                if src in result:
                    result[src]["yields"].append(dst)
                if dst in result and edge["src_kind"] == "intent":
                    result[dst]["from_intent"] = src
        for item in result.values():
            item["parents"] = sorted(set(item["parents"]))
            item["yields"] = sorted(set(item["yields"]))
        return result

    async def list_facts(self, limit: int = 20) -> list[dict]:
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT id, payload FROM exploration_nodes "
                "WHERE exploration_id=$1 AND kind='fact' ORDER BY id DESC LIMIT $2",
                self.exp_id, limit,
            )
        return [dict(r) for r in rows]

    async def list_findings(self, limit: int = 20) -> list[dict]:
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT id, state, payload FROM exploration_nodes "
                "WHERE exploration_id=$1 AND kind='finding' ORDER BY id DESC LIMIT $2",
                self.exp_id, limit,
            )
        return [dict(r) for r in rows]

    # ---- activity trace (cross-worker information exchange) ---------------

    async def append_activity(self, worker: str, kind: str, summary: str,
                              detail: str = "", node_id: Optional[int] = None) -> None:
        async with self.pool.acquire() as con:
            await con.execute(
                "INSERT INTO activity(exploration_id, node_id, worker, kind, summary, detail) "
                "VALUES($1,$2,$3,$4,$5,$6)",
                self.exp_id, node_id, worker, kind, scrub(summary[:500]), scrub(detail),
            )

    async def recent_target_refusals(self) -> tuple[str, int] | None:
        async with self.pool.acquire() as con:
            row = await con.fetchrow(
                "SELECT summary,count(*) AS failures FROM activity WHERE exploration_id=$1 "
                "AND kind='target_unreachable' AND created_at>now()-interval '2 minutes' "
                "GROUP BY summary HAVING count(*)>=3 ORDER BY failures DESC LIMIT 1",
                self.exp_id)
        return (row["summary"], row["failures"]) if row else None

    async def search_worker_traces(self, query: str, exclude_intent: Optional[int] = None,
                                    limit: int = 10, include_detail: bool = False) -> list[dict]:
        like = literal_contains(query)
        limit = max(1, min(limit, 50))
        fields = "id, node_id, worker, summary"
        if include_detail:
            fields += ", kind, detail, created_at"
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                f"SELECT {fields} FROM activity "
                "WHERE exploration_id=$1 AND ($2::bigint IS NULL OR node_id IS DISTINCT FROM $2) "
                "AND (COALESCE(summary,'') ILIKE $3 OR COALESCE(detail,'') ILIKE $3) "
                "ORDER BY id DESC LIMIT $4",
                self.exp_id, exclude_intent, like, limit,
            )
        return [dict(r) for r in rows]

    # ---- planner todolist (shared across wakes) ---------------------------

    async def write_todos(self, items: list[dict]) -> None:
        async with self.pool.acquire() as con:
            async with con.transaction():
                await con.execute("DELETE FROM planner_todos WHERE exploration_id=$1", self.exp_id)
                for i, it in enumerate(items):
                    await con.execute(
                        "INSERT INTO planner_todos(exploration_id, idx, content, status) "
                        "VALUES($1,$2,$3,$4)",
                        self.exp_id, i, it.get("content", ""), it.get("status", "pending"),
                    )

    async def read_todos(self) -> list[dict]:
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT content, status FROM planner_todos WHERE exploration_id=$1 ORDER BY idx",
                self.exp_id,
            )
        return [dict(r) for r in rows]

    # ---- overview (prefetched into planner/worker prompts) ----------------

    async def graph_overview(self) -> dict:
        async with self.pool.acquire() as con:
            task = await con.fetchrow("SELECT goal,description FROM explorations WHERE id=$1", self.exp_id)
            goal = task['goal'] if task else ''
            description = task['description'] or '' if task else ''
            scope_policy = await self._scope_policy(con)
            counts: dict = {}
            for r in await con.fetch(
                "SELECT kind, state, count(*) AS c FROM exploration_nodes "
                "WHERE exploration_id=$1 GROUP BY kind, state", self.exp_id):
                counts.setdefault(r["kind"], {})[r["state"]] = r["c"]
            goals = [dict(r) for r in await con.fetch(
                "SELECT id, state, payload FROM exploration_nodes "
                "WHERE exploration_id=$1 AND kind='goal' ORDER BY id", self.exp_id)]
            operator_hints = [dict(r) for r in await con.fetch(
                "SELECT id,payload FROM exploration_nodes WHERE exploration_id=$1 "
                "AND kind='hint' AND state='active' AND payload->>'type'='operator' ORDER BY id", self.exp_id)]
            open_intents = [dict(r) for r in await con.fetch(
                "SELECT id, state, payload FROM exploration_nodes "
                "WHERE exploration_id=$1 AND kind='intent' AND state='open' ORDER BY priority DESC,id ASC LIMIT 20",
                self.exp_id)]
            running = [dict(r) for r in await con.fetch(
                "SELECT id, state, payload FROM exploration_nodes "
                "WHERE exploration_id=$1 AND kind='intent' AND state='running' ORDER BY id DESC LIMIT 20",
                self.exp_id)]
            # Exclude folded (digested) nodes from the recent lists — the digest stands in.
            recent_done = [dict(r) for r in await con.fetch(
                "SELECT id, state, payload FROM exploration_nodes n "
                "WHERE n.exploration_id=$1 AND n.kind='intent' "
                "AND n.state IN ('done','blocked','exhausted','stopped') "
                "AND NOT EXISTS (SELECT 1 FROM exploration_edges e "
                "  WHERE e.exploration_id=$1 AND e.rel='covers' AND e.dst_id=n.id) "
                "ORDER BY n.id DESC LIMIT 15",
                self.exp_id)]
            recent_facts = [dict(r) for r in await con.fetch(
                "SELECT id, payload FROM exploration_nodes n "
                "WHERE n.exploration_id=$1 AND n.kind='fact' "
                "AND NOT EXISTS (SELECT 1 FROM exploration_edges e "
                "  WHERE e.exploration_id=$1 AND e.rel='covers' AND e.dst_id=n.id) "
                "ORDER BY n.id DESC LIMIT 20", self.exp_id)]
            context_nodes = open_intents + running + recent_done + recent_facts
            lineage = await self._lineage(con, [n["id"] for n in context_nodes])
            budget = _TextBudget(CONFIG.overview_text_budget)
            for node in context_nodes:
                node.update(lineage[node["id"]])
                node["payload"] = _slim_payload(node["payload"], budget)
                node["summary"] = (node["payload"] or {}).get("summary", "")
            for fact in recent_facts:
                fact["confidence"] = (fact["payload"] or {}).get("confidence", "")
            for hint in operator_hints:
                hint["payload"] = _slim_payload(hint["payload"], budget)
            digests = [{"id": r["id"], **r["payload"]} for r in await con.fetch(
                "SELECT id, payload FROM exploration_nodes "
                "WHERE exploration_id=$1 AND kind='digest' AND state='active' "
                "ORDER BY id DESC LIMIT 20", self.exp_id)]
            for d in digests:
                if isinstance(d.get("summary"), str):
                    d["summary"] = budget.take(d["summary"], _OVERVIEW_SUMMARY_CAP)
            findings_total = await con.fetchval(
                "SELECT count(*) FROM exploration_nodes "
                "WHERE exploration_id=$1 AND kind='finding'", self.exp_id)
            cov = await self._coverage(con)
            attack_surface = await self._attack_surface(con)
        return {
            "goal": goal, "description": description,
            "scope": [{'kind': rule.kind, 'value': rule.value} for rule in scope_policy.rules],
            "counts": counts, "goals": goals, "operator_hints": operator_hints,
            "open_intents": open_intents, "running_intents": running,
            "recent_done": recent_done, "recent_facts": recent_facts,
            "digests": digests,  # compressed cold-node summaries; expand_digest for detail
            "findings_total": findings_total,
            "attack_surface": attack_surface,  # exposures to branch on (EntryPoints)
            "coverage": cov,
            "frontier_open": counts.get("intent", {}).get("open", 0),
            "overview_truncated": budget.truncated,
        }
