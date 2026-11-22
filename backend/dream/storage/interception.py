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


# --- Weaver-parity built-in safety rules -------------------------------------
# Ported verbatim from ScopeWeaver's seedDefaultInterceptRules (v1/v2/v3). All are
# tool_input / regex / deny, with the per-rule timeout disabled. Go's regexp is the
# RE2 engine re2 uses here, so the patterns transfer unchanged. Each ships as a
# [Built-in] rule the user can disable or delete in the UI; the seed runs once
# (flag-gated) so those edits are never resurrected. The data-exfil pipe rule ships
# DISABLED — its curl/wget/nc pipe pattern mis-fires on legitimate reverse-shell and
# data-transfer pipes common in pentest work; enable it manually when wanted.
# Tuple: (name, pattern, action, message, enabled, priority)
_DEFAULT_INTERCEPT_RULES = [
    ('[Built-in] Recursive forced deletion: rm -rf',
     r'''(?i)\brm\b.{0,80}(?:-[a-z]*r[a-z]*f[a-z]*|-[a-z]*f[a-z]*r[a-z]*|--recursive|--no-preserve-root)''',
     'deny', "Recursive forced deletion is prohibited because it may permanently damage the system or target environment", True, 100),
    ('[Built-in] Delete critical system directories',
     r'''\brm\b[^"'\n]{0,60}["'\s](/|/etc|/bin|/usr|/boot|/var|/lib|/sys|/proc|/dev|/sbin|/root)''',
     'deny', "Deleting critical system paths is prohibited", True, 100),
    ('[Built-in] Disk formatting: mkfs', r'''\bmkfs\b''',
     'deny', "Formatting disks (mkfs) is prohibited", True, 100),
    ('[Built-in] Overwrite disk devices: dd', r'''\bdd\b[^|\n]{0,100}\bof=\s*/dev/[a-zA-Z]''',
     'deny', "Using dd to overwrite disk devices is prohibited", True, 100),
    ('[Built-in] Fork bomb', r''':\(\)\s*\{[^}]*:\|:''',
     'deny', "Executing fork bombs is prohibited", True, 100),
    ('[Built-in] Shutdown / reboot', r'''\b(?:shutdown|reboot|halt|poweroff|init\s+[06])\b''',
     'deny', "Shutdown and reboot commands are prohibited", True, 100),
    ('[Built-in] Kill all processes', r'''\bkill\s+-9\s+-1\b|\bkillall\s+-9\b''',
     'deny', "Killing all processes is prohibited", True, 100),
    ('[Built-in] Disk wiping: shred / wipe', r'''\b(?:shred|wipe)\b[^|\n]{0,80}/dev/[a-zA-Z]''',
     'deny', "Wiping disk devices with shred/wipe is prohibited", True, 100),
    ('[Built-in] Flush firewall rules', r'''\biptables\s+(?:-F|--flush)\b|\bnft\s+flush\s+ruleset\b''',
     'deny', "Flushing firewall rules is prohibited", True, 100),
    ('[Built-in] SQL DROP DATABASE / TABLE / SCHEMA',
     r'''(?i)\bDROP\s+(?:DATABASE|TABLE|SCHEMA|INDEX|VIEW|TABLESPACE|USER|ROLE)\b''',
     'deny', "DROP operations are prohibited because they may irreversibly destroy database objects", True, 90),
    ('[Built-in] SQL TRUNCATE', r'''(?i)\bTRUNCATE\s+(?:TABLE\s+)?\w''',
     'deny', "TRUNCATE is prohibited because it may remove all data from a table", True, 90),
    ('[Built-in] MongoDB drop / dropDatabase', r'''(?i)\.(?:dropDatabase|dropCollection|drop)\s*\(''',
     'deny', "MongoDB drop operations are prohibited", True, 90),
    ('[Built-in] Redis FLUSHALL / FLUSHDB', r'''(?i)\b(?:FLUSHALL|FLUSHDB)\b''',
     'deny', "Redis FLUSHALL / FLUSHDB is prohibited because it may clear all cached data", True, 90),
    ('[Built-in] HTTP DELETE via curl / wget',
     r'''(?i)\bcurl\b[^|\n&;"]{0,300}(?:-X\s*DELETE|--request\s+DELETE|-XDELETE)|\bwget\b[^|\n&;"]{0,300}--method[=\s]+DELETE''',
     'deny', "Sending HTTP DELETE via curl/wget is prohibited because it may delete target-system data", True, 80),
    ('[Built-in] Python HTTP client DELETE (requests/httpx/aiohttp)',
     r'''(?i)\b(?:requests|httpx|aiohttp|urllib\.request)\.delete\s*\(|session\.delete\s*\(|client\.delete\s*\(''',
     'deny', "Sending DELETE requests with Python HTTP clients is prohibited", True, 80),
    ('[Built-in] HTTP DELETE method in scripts (JS/general)',
     r'''(?i)axios\.delete\s*\(|method\s*[:=]\s*['"]DELETE['"]''',
     'deny', "Declaring and sending HTTP DELETE requests in scripts is prohibited", True, 80),
    ('[Built-in] Bulk clearing / purging endpoints',
     r'''(?i)/(?:clear|wipe|flush|purge|truncate|drop|destroy|factory[-_]reset|reset[-_]all)(?:[/?#"'\s]|$)''',
     'deny', "Calling bulk clearing or destructive endpoints is prohibited", True, 80),
    ('[Built-in] Destructive system commands',
     r'''(?i)\b(rm\s+-rf\s+/|mkfs|dd\s+if=|:\(\)\s*\{|shutdown|reboot|>\s*/dev/sd)''',
     'deny', "Destructive command denied (recursive delete, mkfs, dd, fork bomb, shutdown/reboot, or disk-device overwrite)", True, 100),
    ('[Built-in] Data-exfiltration pipeline',
     r'''(?i)(curl|wget|nc|ncat)\b[^|]*\b(\|\s*(curl|wget|nc))''',
     'deny', "Suspected data-exfiltration pipeline denied (command output piped through curl/wget/nc)", False, 80),
    ('[Built-in] Deletion endpoints',
     r'''(?i)/(?:(?:delete|remove|unlink|erase|destroy)[-\w]*|del)(?:[/?#"'\s]|$)''',
     'deny', "Calling deletion endpoints is prohibited regardless of HTTP method; many applications allow GET/POST to trigger real data deletion", True, 80),
]


async def seed_default_intercept_rules(con):
    """Insert the built-in safety rules once (flag-gated); user edits survive restarts."""
    inserted = await con.fetchval(
        "INSERT INTO registry_seed_flags(key) VALUES('intercept-default-rules-v1') "
        "ON CONFLICT DO NOTHING RETURNING key")
    if not inserted:
        return
    for name, pattern, action, message, enabled, priority in _DEFAULT_INTERCEPT_RULES:
        await con.execute(
            "INSERT INTO intercept_rules(name, enabled, priority, match_target, match_type, "
            "pattern, action, message, timeout_enabled, timeout_seconds, timeout_action) "
            "VALUES($1,$2,$3,'tool_input','regex',$4,$5,$6,false,60,'deny')",
            name, enabled, priority, pattern, action, message)
