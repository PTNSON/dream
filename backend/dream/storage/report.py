"""ReportMixin — assemble a structured export of a task from both graphs.

Pulls together goals, findings (with evidence + retests + lineage + exposure), facts, the
campaign's attack surface and coverage into one dict the report renderer turns into Markdown/JSON.
"""
from __future__ import annotations

from typing import Optional

from .base import scrub, validate_id


def finding_report_metadata(report, evidence_version, report_version):
    if not isinstance(report, str) or not report.strip():
        status = 'missing'
    elif report_version is None or report_version == -1:
        status = 'unversioned'
    else:
        status = 'current' if report_version == evidence_version else 'stale'
    return {'evidence_version': evidence_version, 'report_evidence_version': report_version,
            'report_status': status, 'report_stale': status in ('stale', 'unversioned')}


class ReportMixin:
    async def confirmed_finding_ids(self) -> list[int]:
        """All confirmed findings for explicit CLI synthesis (no list-view limit)."""
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT id FROM exploration_nodes WHERE exploration_id=$1 "
                "AND kind='finding' AND state='confirmed' ORDER BY id", self.exp_id)
        return [r["id"] for r in rows]

    async def update_finding_report(self, finding_id: int, report_markdown: str,
                                    evidence_version: int | None = None) -> bool:
        validate_id(finding_id, 'finding_id')
        if evidence_version is not None and (type(evidence_version) is not int
                or not 0 <= evidence_version <= 9223372036854775807):
            raise ValueError('evidence_version must be a nonnegative PostgreSQL bigint')
        markdown = scrub(report_markdown).strip()
        if not markdown:
            raise ValueError("report_markdown cannot be blank")
        async with self.pool.acquire() as con:
            async with con.transaction():
                node = await con.fetchrow(
                    "SELECT evidence_version FROM exploration_nodes WHERE id=$1 AND exploration_id=$2 "
                    "AND kind='finding' AND state='confirmed' FOR UPDATE", finding_id, self.exp_id)
                if not node:
                    return False
                if evidence_version is not None and evidence_version != node['evidence_version']:
                    raise ValueError('finding evidence changed; reread the evidence and regenerate the report; '
                                     'do not just replace the version number')
                # Weaver compatibility: omitted versions remain writable, but are
                # unversioned when bindings exist, never labeled current by guessing.
                version = evidence_version if evidence_version is not None else (
                    0 if node['evidence_version'] == 0 else -1)
                await con.execute(
                    "UPDATE exploration_nodes SET payload=jsonb_set(payload, '{report}', to_jsonb($1::text)), "
                    "report_evidence_version=$4, updated_at=now() WHERE id=$2 AND exploration_id=$3",
                    markdown, finding_id, self.exp_id, version)
        return True

    async def finding_report_context(self, finding_id: int) -> Optional[dict]:
        finding = await self.node_detail(finding_id)
        if not finding or finding["kind"] != "finding" or finding["state"] != "confirmed":
            return None
        source = await self._source_intent(finding_id)
        finding["source_intent"] = source
        finding["evidence"] = await self.list_evidence(finding_id)
        finding["intent_evidence"] = await self.list_evidence(source["id"]) if source else []
        bound = await self.get_finding_evidence(finding_id)
        finding['evidence_version'] = bound['version']
        finding['bound_evidence'] = bound
        for key in ('report_evidence_version', 'report_status', 'report_stale'):
            finding[key] = bound[key]
        async with self.pool.acquire() as con:
            exposure = await con.fetchrow(
                "SELECT x.id, x.identifier, x.method, x.asset_type, x.exposure_score, x.test_status "
                "FROM exploration_nodes n JOIN asm_exposures x ON x.id=n.exposure_id WHERE n.id=$1", finding_id)
            finding["exposure"] = dict(exposure) if exposure else None
            finding["intent_parents"] = [dict(r) for r in await con.fetch(
                "SELECT n.id, n.kind, n.state, n.payload, e.rel FROM exploration_edges e "
                "JOIN exploration_nodes n ON n.id=e.src_id AND n.exploration_id=$1 "
                "WHERE e.exploration_id=$1 AND e.dst_id=$2 "
                "AND e.rel IN ('spawns','derived_from') ORDER BY n.id",
                self.exp_id, source["id"] if source else None)]
        return finding

    async def _source_intent(self, node_id: int) -> Optional[dict]:
        """The intent that yielded a fact/finding (edge intent -[yields]-> node)."""
        async with self.pool.acquire() as con:
            row = await con.fetchrow(
                "SELECT n.id, n.payload FROM exploration_edges e "
                "JOIN exploration_nodes n ON n.id=e.src_id AND n.exploration_id=$1 "
                "WHERE e.exploration_id=$1 AND e.dst_id=$2 AND e.rel='yields' AND n.kind='intent' "
                "LIMIT 1",
                self.exp_id, node_id)
        return dict(row) if row else None

    async def report_data(self) -> dict:
        async with self.pool.acquire() as con:
            task = await con.fetchrow(
                "SELECT id, goal, description, status, round_no, created_at "
                "FROM explorations WHERE id=$1", self.exp_id)
        overview = await self.graph_overview()

        findings = []
        for f in await self.list_findings(9223372036854775807):
            src = await self._source_intent(f["id"])
            bound = await self.finding_evidence_export(f['id'])
            findings.append({
                "id": f["id"], "state": f["state"], **f["payload"],
                "source_intent": (src or {}).get("payload", {}).get("summary") if src else None,
                "evidence": await self.list_evidence(f["id"]),
                "retests": await self.list_retests(f["id"]),
                'evidence_version': bound['version'], 'bound_evidence': bound['bindings'],
                'report': bound['report_markdown'],
                **{key: bound[key] for key in ('report_evidence_version', 'report_status', 'report_stale')},
            })

        facts = []
        for fa in await self.list_facts(9223372036854775807):
            src = await self._source_intent(fa["id"])
            facts.append({
                "id": fa["id"], **fa["payload"],
                "source_intent": (src or {}).get("payload", {}).get("summary") if src else None,
            })

        async with self.pool.acquire() as con:
            surface = [dict(r) for r in await con.fetch(
                "SELECT id, identifier, method, asset_type, exposure_score, auth_required, test_status, "
                "findings_count, source FROM asm_exposures WHERE exploration_id=$1 "
                "ORDER BY exposure_score DESC, id", self.exp_id)]

        return {
            "task": {k: (str(v) if k == "created_at" else v) for k, v in dict(task).items()},
            "coverage": overview["coverage"],
            "counts": overview["counts"],
            "goals": [{"id": g["id"], "state": g["state"], **g["payload"]}
                      for g in overview["goals"]],
            "findings": findings,
            "facts": facts,
            "attack_surface": surface,
        }
