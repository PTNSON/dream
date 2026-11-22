<!-- Generated: 2026-11-22 | Postgres (schema.sql, idempotent) | ~650 tokens -->
# Data model

One Postgres DB (`dream`). `schema.sql` is idempotent — restart re-applies.
~50 tables in these groups:

## Exploration graph (per task)
explorations (task) · exploration_nodes / exploration_edges / exploration_anchors ·
planner_todos · activity · evidence.

## Asset graph
assets · asset_edges · companies · company_scope · task_scope · task_sources.
Hierarchy root_domain→subdomain→service→endpoint, ip→service; code-computed
dedup keys; coverage {in_scope, tested, pct}.

## Findings & evidence
finding_evidence_bindings / _bodies / _snapshots · finding_retests ·
traffic_bodies (proxy capture). Findings cite traffic_refs/trace_refs.

## Registry (agents/config)
registry_agents · registry_prompts (versioned) · registry_profiles (models) ·
registry_tools / registry_tool_defaults · registry_agent_{tools,skills,mcp} ·
registry_mcp · registry_triggers · registry_conversations · registry_events ·
registry_jobs · registry_seed_flags (one-time seed gating).

## Governance / safety
intercept_rules (built-in safety deny rules) · intercept_approvals ·
system_governance (intercept_tools, notifications) · asset_block_rules
(.gov/.edu fuzzy blocks) · notification_deliveries.

## Task control & checkpoints
task_runtime · task_executions · task_events · task_directives · task_scope ·
task_chat_conversations / _turns · operation_jobs · execution_limits ·
agent_checkpoints / _writes (LangGraph) · agent_sessions / agent_events · skill_usage.

Seed flow: `registry.py seed()` → browser MCP, web-* skill bindings,
intercept + asset-block defaults, builtin agents/prompts. All flag-gated.
