"""Global rule storage and durable, cross-process approval decisions."""
from __future__ import annotations

from typing import Literal

import re2
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def compile_pattern(pattern: str):
    options = re2.Options()
    options.log_errors = False
    return re2.compile(pattern, options)


class RuleInput(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)

    name: str = Field(min_length=1, max_length=120)
    enabled: bool = True
    priority: int = Field(default=0, ge=-2147483648, le=2147483647)
    match_target: Literal['tool_name', 'tool_input'] = 'tool_name'
    match_type: Literal['string', 'regex'] = 'string'
    pattern: str = Field(min_length=1, max_length=4096)
    action: Literal['allow', 'deny', 'ask'] = 'deny'
    message: str = Field(default='', max_length=4000)
    timeout_enabled: bool = True
    timeout_seconds: int = Field(default=60, ge=1, le=86400)
    timeout_action: Literal['allow', 'deny'] = 'deny'

    @field_validator('name', 'pattern', 'message')
    @classmethod
    def validate_text(cls, value: str, info):
        if '\x00' in value:
            raise ValueError('Text cannot contain a NUL character')
        if info.field_name == 'name':
            value = value.strip()
            if not value:
                raise ValueError('Enter a rule name')
        return value

    @model_validator(mode='after')
    def validate_pattern(self):
        if self.match_type == 'regex':
            try:
                compile_pattern(self.pattern)
            except re2.error as error:
                detail = error.args[0].decode('utf-8', errors='replace')
                raise ValueError(f'Invalid RE2 pattern: {detail}') from None
        return self


_APPROVAL_FIELDS = (
    'id, rule_id, rule_name, task_id, agent, tool_name, message, status, '
    'effective_action, created_at, decided_at, deadline'
)


class Interception:
    def __init__(self, pool):
        self.pool = pool

    async def rules(self, *, enabled_only=False):
        where = 'WHERE enabled' if enabled_only else ''
        async with self.pool.acquire() as con:
            return await con.fetch(f'SELECT * FROM intercept_rules {where} ORDER BY priority DESC, id')

    async def rules_for(self, tool: str):
        async with self.pool.acquire() as con:
            return await con.fetch("""
                SELECT r.* FROM intercept_rules r
                WHERE enabled AND COALESCE(
                    (SELECT $1=ANY(intercept_tools) FROM system_governance WHERE singleton), true)
                ORDER BY priority DESC, id
            """, tool)

    async def save_rule(self, rule: RuleInput, rule_id: int | None = None):
        values = (
            rule.name, rule.enabled, rule.priority, rule.match_target, rule.match_type, rule.pattern,
            rule.action, rule.message, rule.timeout_enabled, rule.timeout_seconds, rule.timeout_action,
        )
        async with self.pool.acquire() as con:
            if rule_id is None:
                return await con.fetchrow("""
                    INSERT INTO intercept_rules
                        (name, enabled, priority, match_target, match_type, pattern, action, message,
                         timeout_enabled, timeout_seconds, timeout_action)
                    VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11) RETURNING *
                """, *values)
            return await con.fetchrow("""
                UPDATE intercept_rules SET name=$1, enabled=$2, priority=$3, match_target=$4,
                    match_type=$5, pattern=$6, action=$7, message=$8, timeout_enabled=$9,
                    timeout_seconds=$10, timeout_action=$11 WHERE id=$12 RETURNING *
            """, *values, rule_id)

    async def set_enabled(self, rule_id: int, enabled: bool):
        async with self.pool.acquire() as con:
            return await con.fetchrow(
                'UPDATE intercept_rules SET enabled=$2 WHERE id=$1 RETURNING *', rule_id, enabled,
            )

    async def delete_rule(self, rule_id: int):
        async with self.pool.acquire() as con:
            return await con.fetchval('DELETE FROM intercept_rules WHERE id=$1 RETURNING id', rule_id)

    async def record(self, rule, task_id: int, agent: str, tool: str, tool_input: str, message: str):
        action = rule['action']
        status = {'ask': 'pending', 'allow': 'allowed', 'deny': 'denied'}[action]
        timeout = rule['timeout_seconds'] if action == 'ask' and rule['timeout_enabled'] else None
        async with self.pool.acquire() as con:
            # Snapshot the rule name even if another process deletes the rule after matching.
            return await con.fetchval("""
                INSERT INTO intercept_approvals
                    (rule_id, rule_name, task_id, agent, tool_name, tool_input, message,
                     status, effective_action, decided_at, deadline, live_until, rule_snapshot)
                VALUES ((SELECT id FROM intercept_rules WHERE id=$1 FOR KEY SHARE),
                    $2,$3,$4,$5,$6,$7,$8,$9,
                    CASE WHEN $8 <> 'pending' THEN clock_timestamp() END,
                    clock_timestamp() + make_interval(secs => $10::double precision),
                    CASE WHEN $8 = 'pending' THEN clock_timestamp() + interval '30 seconds' END, $11)
                RETURNING id
            """, rule['id'], rule['name'], task_id, agent, tool, tool_input, message,
                status, action if action != 'ask' else None, timeout,
                {key: rule[key] for key in ('action', 'priority', 'match_target', 'match_type', 'pattern')})

    async def poll(self, approval_id: int, timeout_action: str):
        async with self.pool.acquire() as con:
            # Only the waiting call applies the timeout policy. A lapsed process lease
            # cancels the request even if the rule permits execution after timeout.
            row = await con.fetchrow("""
                UPDATE intercept_approvals SET
                    status=CASE WHEN live_until <= statement_timestamp() THEN 'cancelled'
                                WHEN deadline <= statement_timestamp() THEN 'timeout'
                                ELSE 'pending' END,
                    effective_action=CASE WHEN live_until <= statement_timestamp() THEN 'deny'
                                          WHEN deadline <= statement_timestamp() THEN $2 END,
                    decided_at=CASE WHEN live_until <= statement_timestamp() OR deadline <= statement_timestamp()
                                    THEN statement_timestamp() END,
                    live_until=clock_timestamp() + interval '30 seconds'
                WHERE id=$1 AND status='pending'
                    AND (live_until <= statement_timestamp() + interval '20 seconds'
                         OR deadline <= statement_timestamp())
                RETURNING status, effective_action
            """, approval_id, timeout_action)
            if row is None:
                row = await con.fetchrow(
                    'SELECT status, effective_action FROM intercept_approvals WHERE id=$1', approval_id,
                )
            return row

    async def cancel(self, approval_id: int):
        async with self.pool.acquire() as con:
            await con.execute("""
                UPDATE intercept_approvals SET status='cancelled', effective_action='deny',
                    decided_at=clock_timestamp() WHERE id=$1 AND status='pending'
            """, approval_id)

    async def approvals(self, *, pending_only=False):
        async with self.pool.acquire() as con:
            await con.execute("""
                UPDATE intercept_approvals SET status='cancelled', effective_action='deny',
                    decided_at=clock_timestamp()
                WHERE status='pending' AND live_until <= statement_timestamp()
            """)
            if pending_only:
                return await con.fetch(f"""
                    SELECT {_APPROVAL_FIELDS} FROM intercept_approvals WHERE status='pending' ORDER BY id DESC
                """)
            rows = await con.fetch(f"""
                SELECT {_APPROVAL_FIELDS} FROM (
                    (SELECT * FROM intercept_approvals WHERE status='pending' ORDER BY id DESC)
                    UNION ALL
                    (SELECT * FROM intercept_approvals WHERE status<>'pending' ORDER BY id DESC LIMIT 100)
                ) AS approvals ORDER BY id DESC
            """)
            return rows

    async def history(self, status, search, before_id, limit):
        async with self.pool.acquire() as con:
            return await con.fetch(f"""
                SELECT {_APPROVAL_FIELDS} FROM intercept_approvals
                WHERE status<>'pending' AND ($1::text IS NULL OR status=$1)
                    AND ($2::bigint IS NULL OR id<$2)
                    AND strpos(lower(concat_ws(' ',tool_name,agent,rule_name,task_id)),lower($3))>0
                ORDER BY id DESC LIMIT $4
            """, status, before_id, search, limit)

    async def approval(self, approval_id: int):
        async with self.pool.acquire() as con:
            return await con.fetchrow(
                f'SELECT {_APPROVAL_FIELDS}, tool_input, tool_result, tool_result_status, rule_snapshot '
                'FROM intercept_approvals WHERE id=$1', approval_id,
            )

    async def record_result(self, approval_id: int, status: str, result: str | None):
        async with self.pool.acquire() as con:
            await con.execute("""
                UPDATE intercept_approvals SET tool_result_status=$2, tool_result=$3 WHERE id=$1
            """, approval_id, status, result)

    async def decide(self, approval_id: int, action: str):
        async with self.pool.acquire() as con:
            return await con.fetchrow(f"""
                UPDATE intercept_approvals SET status=$2, effective_action=$3, decided_at=clock_timestamp()
                WHERE id=$1 AND status='pending' AND live_until > clock_timestamp()
                    AND (deadline IS NULL OR deadline > clock_timestamp())
                RETURNING {_APPROVAL_FIELDS}
            """, approval_id, 'allowed' if action == 'allow' else 'denied', action)
