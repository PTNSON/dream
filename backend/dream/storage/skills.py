"""SkillUsageMixin — best-effort telemetry of skill invocations.

Per-agent skill VISIBILITY is a code constant (skillkit.DEFAULT_SKILL_VISIBILITY), not a DB
table — there is no UI to toggle it. Only usage logging lives here.
"""
from __future__ import annotations


class SkillUsageMixin:
    async def log_skill_usage(self, agent_key: str, skill_name: str) -> None:
        async with self.pool.acquire() as con:
            await con.execute(
                "INSERT INTO skill_usage(exploration_id, agent_key, skill_name) VALUES($1,$2,$3)",
                self.exp_id, agent_key, skill_name)
