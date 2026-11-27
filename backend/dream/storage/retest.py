"""Retest history and verdicts backed by fresh results from one agent session."""
from __future__ import annotations

import json
from typing import Optional

from .base import scrub, validate_id
from .report import finding_report_metadata


def _observation(row):
    output = row['data'].get('output')
    if isinstance(output, dict) and output.get('type') == 'tool':
        data = output.get('data') or {}
        output = data.get('content') if data.get('status') != 'error' else None
    if isinstance(output, str):
        try:
            output = json.loads(output)
        except (ValueError, TypeError):
            pass
    usable = normal = negative_test = False
    if isinstance(output, dict) and not output.get('error') and not output.get('blocked'):
        if row['name'] in ('WebRequest', 'WebFetch', 'http_request', 'web_fetch'):  # new + legacy event names
            status = output.get('status')
            usable = type(status) is int and 100 <= status <= 599
            normal = usable and 200 <= status < 300
            negative_test = usable and status < 500 and status != 429
        elif row['name'] in ('Bash', 'run_command'):
            usable = type(output.get('exit_code')) is int and output.get('timed_out') is False
            normal = negative_test = usable and output['exit_code'] == 0
        elif row['name'] in ('TaskOutput', 'TaskStop'):
            # A background Bash run: only a command that exited by itself is a finished probe.
            usable = type(output.get('exit_code')) is int and output.get('status') == 'exited'
            normal = negative_test = usable and output['exit_code'] == 0
    return {'id': row['id'], 'tool': row['name'], 'input': row['input'], 'output': output,
            'usable': usable, 'normal_control': normal, 'negative_test_completed': negative_test}


class RetestMixin:
    async def get_finding(self, finding_id: int) -> Optional[dict]:
        validate_id(finding_id, 'finding_id')
        async with self.pool.acquire() as con:
            row = await con.fetchrow(
                "SELECT id, state, payload, evidence_version, report_evidence_version FROM exploration_nodes "
                "WHERE id=$1 AND exploration_id=$2 AND kind='finding'",
                finding_id, self.exp_id)
        if row is None:
            return None
        finding = dict(row)
        finding.update(finding_report_metadata(finding['payload'].get('report'), finding['evidence_version'],
                                              finding['report_evidence_version']))
        return finding

    async def _retest_session(self, con, finding_id, session_id, *, running=False):
        validate_id(finding_id, 'finding_id')
        validate_id(session_id, 'session_id')
        row = await con.fetchrow(
            "SELECT id, state FROM agent_sessions WHERE id=$1 AND exploration_id=$2 "
            "AND node_id=$3 AND agent='retester' FOR UPDATE", session_id, self.exp_id, finding_id)
        if not row or (running and row['state'] != 'running'):
            raise ValueError('use the active retester session for this finding in this task')
        return row

    async def _retest_observations(self, con, session_id):
        rows = await con.fetch(
            "SELECT e.id, s.name, s.data->'input' AS input, e.data "
            "FROM agent_events e JOIN agent_events s ON s.session_id=e.session_id "
            "AND s.run_id=e.run_id AND s.kind='tool_start' "
            "WHERE e.session_id=$1 AND e.kind='tool_end' "
            "AND s.name IN ('WebRequest','WebFetch','Bash','TaskOutput','TaskStop','http_request','web_fetch','run_command') "
            "ORDER BY e.id", session_id)
        return [_observation(r) for r in rows]

    async def retest_observations(self, finding_id: int, session_id: int) -> list[dict]:
        async with self.pool.acquire() as con:
            async with con.transaction():
                await self._retest_session(con, finding_id, session_id, running=True)
                return await self._retest_observations(con, session_id)

    async def add_retest(self, finding_id: int, conclusion: str, detail: str = '', *,
                         session_id: int | None = None, test_event_id: int | None = None,
                         control_event_id: int | None = None, auth_event_id: int | None = None,
                         authentication: str = 'unknown', prerequisites_verified: bool = False,
                         issue_observed: bool | None = None) -> int:
        validate_id(finding_id, 'finding_id')
        if conclusion not in ('reproducible', 'fixed', 'cannot_confirm'):
            raise ValueError('conclusion must be reproducible | fixed | cannot_confirm')
        if not isinstance(detail, str) or not scrub(detail).strip():
            raise ValueError('detail must explain observations, prerequisites and verdict limits')
        if authentication not in ('verified', 'not_required', 'failed', 'unknown'):
            raise ValueError('authentication must be verified | not_required | failed | unknown')
        if type(prerequisites_verified) is not bool or (issue_observed is not None and type(issue_observed) is not bool):
            raise ValueError('verification flags must be booleans')
        if session_id is None and conclusion != 'cannot_confirm':
            raise ValueError('a fresh retester session and actual tool results are required')
        checks = {'requested_conclusion': conclusion, 'test_event_id': test_event_id,
                  'control_event_id': control_event_id, 'auth_event_id': auth_event_id,
                  'authentication': authentication, 'prerequisites_verified': prerequisites_verified,
                  'issue_observed': issue_observed}
        async with self.pool.acquire() as con:
            async with con.transaction():
                if session_id is not None:
                    await self._retest_session(con, finding_id, session_id, running=True)
                    if await con.fetchval('SELECT EXISTS(SELECT 1 FROM finding_retests WHERE session_id=$1)', session_id):
                        raise ValueError('this retest session already has a verdict; start a new retest')
                    observations = {o['id']: o for o in await self._retest_observations(con, session_id)}
                else:
                    observations = {}
                for event_id in (test_event_id, control_event_id, auth_event_id):
                    if event_id is not None:
                        validate_id(event_id, 'event_id')
                        if event_id not in observations:
                            raise ValueError('evidence must be a probe result from this retest session')
                test, control, auth = (observations.get(i) for i in (test_event_id, control_event_id, auth_event_id))
                if conclusion == 'reproducible' and (not test or not test['usable'] or issue_observed is not True):
                    raise ValueError('reproducible requires a fresh completed test and issue_observed=true')
                if conclusion == 'fixed':
                    if (not test or not test['negative_test_completed'] or not control or not control['normal_control']
                            or test_event_id == control_event_id or issue_observed is not False
                            or not prerequisites_verified or authentication not in ('verified', 'not_required')):
                        raise ValueError('fixed requires separate fresh test/control results, working prerequisites, '
                                         'verified/not_required authentication and issue_observed=false; otherwise use cannot_confirm')
                    if authentication == 'verified' and (not auth or not auth['normal_control']):
                        raise ValueError('verified authentication requires a successful fresh identity/session check')
                node = await con.fetchval(
                    "SELECT id FROM exploration_nodes WHERE id=$1 AND exploration_id=$2 AND kind='finding' FOR UPDATE",
                    finding_id, self.exp_id)
                if node is None:
                    raise ValueError('finding not found in this task')
                # Stage the request without closing the finding while the agent runs.
                return await con.fetchval(
                    'INSERT INTO finding_retests(finding_id,conclusion,detail,session_id,verification,finalized) '
                    "VALUES($1,'cannot_confirm',$2,$3,$4,$5) RETURNING id", finding_id, scrub(detail).strip(),
                    session_id, checks, session_id is None)

    async def finalize_retest(self, finding_id: int, session_id: int | None, interruption: str = '') -> int:
        """Apply one saved verdict, or explicitly record why this run was inconclusive."""
        if session_id is None:
            return await self.add_retest(finding_id, 'cannot_confirm', interruption or 'Retester session history unavailable.')
        async with self.pool.acquire() as con:
            async with con.transaction():
                session = await self._retest_session(con, finding_id, session_id)
                node = await con.fetchval(
                    "SELECT id FROM exploration_nodes WHERE id=$1 AND exploration_id=$2 AND kind='finding' FOR UPDATE",
                    finding_id, self.exp_id)
                if node is None:
                    raise ValueError('finding not found in this task')
                result = await con.fetchrow('SELECT * FROM finding_retests WHERE session_id=$1 FOR UPDATE', session_id)
                if result and result['finalized']:
                    return result['id']
                successful = session['state'] == 'completed' and not interruption
                if result:
                    conclusion = result['verification'].get('requested_conclusion', 'cannot_confirm') if successful else 'cannot_confirm'
                    detail = result['detail']
                    if not successful:
                        detail += '\nRetest did not complete: ' + (scrub(interruption) or session['state'])
                    rid = result['id']
                    await con.execute(
                        'UPDATE finding_retests SET conclusion=$2,detail=$3,finalized=true WHERE id=$1', rid, conclusion, detail)
                else:
                    conclusion = 'cannot_confirm'
                    rid = await con.fetchval(
                        'INSERT INTO finding_retests(finding_id,conclusion,detail,session_id) VALUES($1,$2,$3,$4) RETURNING id',
                        finding_id, conclusion, scrub(interruption) or 'Retester ended without saving a supported verdict.', session_id)
                if conclusion == 'fixed':
                    await con.execute(
                        "UPDATE exploration_nodes SET state='dismissed',payload=payload || '{\"fixed\":true}'::jsonb,updated_at=now() WHERE id=$1", finding_id)
                elif conclusion == 'reproducible':
                    await con.execute(
                        "UPDATE exploration_nodes SET state='confirmed',payload=payload-'fixed',updated_at=now() WHERE id=$1", finding_id)
                return rid

    async def list_retests(self, finding_id: int) -> list[dict]:
        validate_id(finding_id, 'finding_id')
        async with self.pool.acquire() as con:
            if not await con.fetchval(
                    "SELECT EXISTS(SELECT 1 FROM exploration_nodes WHERE id=$1 AND exploration_id=$2 AND kind='finding')", finding_id, self.exp_id):
                raise ValueError('finding not found in this task')
            rows = await con.fetch(
                "SELECT id, conclusion, detail, created_at, session_id, verification, finalized FROM finding_retests "
                "WHERE finding_id=$1 ORDER BY id DESC",
                finding_id)
        return [dict(r) for r in rows]
