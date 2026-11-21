# D.R.E.A.M

## Quick start

Requires Docker Engine / Docker Desktop with Docker Compose v2 or newer. From this
checkout, start the production web UI, API and PostgreSQL together:

```sh
docker compose up -d --wait
```

Open **http://localhost:8386** once the services are healthy. No host Node.js, Python,
manual database setup or manual internal API token is needed. The first build downloads
the images and dependencies. `runfrontend.bat` (Windows) or `bash runfrontend.sh`
(Linux/macOS) runs the same stack and waits until it is ready. Use the launcher's
`--build` option when updating source; ordinary starts reuse existing images.
The launcher also supports `--status`, `--logs`, `--stop`, and provider-free
`--verify` (including a 330-second Task, Pause/Resume, recordings, and API restart).
See [verification and WSL operation](run.md).

Docker also bundles headless Chromium, Playwright MCP/CLI and the full
`playwright-cli` skill for Workers. See [browser setup, isolation and verification](docs/BROWSER_RUNTIME.md).

The recording proxy now preserves full text/binary bodies, duplicate headers,
task-scoped body paging, host/port filters, raw downloads and HAR export. Finding
snapshots retain their captured bytes after traffic cleanup. See
[traffic capture and Weaver comparison](docs/TRAFFIC_PROXY_2026-11-21.md).

To execute agents, copy `.env.example` to `.env`, set your model and provider key,
then run the command again. Opening the UI itself does not require a provider key.
Provider keys are not included. Agents without an assigned registry profile use the
global model configuration. Explicitly assigned profiles take precedence and remain
stored in PostgreSQL; changing `.env` does not overwrite them.

Targets are managed separately. Compose does **not** start Juice Shop or another lab.
For an existing target container, attach it to Dream's network and use its container
hostname; `localhost` inside the API container refers to the API container itself.
See [Vietnamese setup and target networking](run.md).

Stop with `docker compose stop`; inspect startup with `docker compose ps` and
`docker compose logs --tail=100 api web`. PostgreSQL and internal credentials persist
in named volumes, while reports, work files and proxy data persist in host folders.

## Implementation notes

Before building the full control UI, read the
[2026-11-04 core/UI readiness audit](docs/CORE_UI_READINESS_2026-11-04.md).
MainAgent scheduler retry and directive handoff recovery are implemented; the audit
records remaining API/UI integration work and deployment conditions.

Task-bound **MainAgent chat and direct source-task results** are implemented for FE:
persisted conversations/turns/checkpoints, independent chat cancellation, durable
planner/worker directives across processes, and read-only Fact/Finding/evidence reuse.
See [MainAgent/source-task API](docs/MAINAGENT_SOURCE_TASKS.md). Coverage is unchanged.

The six-step backend/API flow is now implemented: admission/control, complete read/export
surfaces, durable SSE, manual Reporter/Retester jobs and HTTP lifecycle/restart tests.
See [core API completion](docs/CORE_API_COMPLETION_2026-11-04.md) for endpoints and setup.
Coverage is unchanged. The Dashboard/Tasks frontend is implemented; broader Weaver
modes/model-routing work is separate.

Agent management now has a database registry, prompt versions, model profiles,
tool/skill/MCP assignments, persisted custom conversations and trigger jobs with
authenticated APIs. See [Agent registry](docs/AGENT_REGISTRY.md) for setup and API
contracts. The [System UI](docs/SYSTEM_UI_2026-11-10.md) now manages LLM profiles,
agents, MCP servers, installed skills and built-in tools.

Task admission now supports authenticated creation/Start, a PostgreSQL FIFO queue,
`DREAM_MAX_TASKS` and one isolated process per managed task. Direct CLI and API tasks
share the same runner. See [Task manager](docs/TASK_MANAGER.md) for requests, restart
behavior and limitations. [Pause/Resume/Stop](docs/TASK_CONTROL.md) are now available,
with durable commands that also reach managed processes surviving an API restart.

Authenticated [graph read APIs](docs/GRAPH_READ_API.md) now expose the global Asset Graph,
task Asset/Coverage Graph and task Exploration Graph, with independent node/edge cursors,
node/asset details, neighbors/references, direct task links and agent history for the future UI.

Export full agent/tool history with `--logs <task> --format jsonl --out <file>`;
filter by `--intent` or `--session`. JSONL preserves full recorded payloads and tool
run IDs. See [JSONL history](docs/JSONL_HISTORY.md) for CLI/API downloads and schema.

> **Dynamic Reconnaissance and Exploitation with Autonomous Multi-agents**

A **two-graph + planner/worker + event-driven engine** agent architecture for authorized
security testing, built in Python on LangGraph.

This is a learning project with a working CLI core, task service, Dashboard/Tasks UI,
proxy, guarded tools, deadlines, agent history/recovery, Reporter/Retester and an agent
registry and System settings UI. Specialized orchestration modes, durable UI skill
package/code editing and model failover remain in progress.

> **Authorization.** The included domain tool only reads HTTP response headers, but this is a
> testing framework. Use it only against systems you own or are explicitly authorized to test.

## Architecture

The core components:

- **LangGraph `create_react_agent`** — one agent's reason→tool loop.
- **`dream/engine.py`** — an **asyncio** orchestrator (planner loop + worker pool).
- **exploration graph + asset graph** in Postgres — `dream/store.py` + `schema.sql`.
- **LangGraph checkpointer** (`thread_id=intent-<id>`) — the transcript store (resume per intent).
- **planner / worker / goals agents** — `dream/agents.py` (three `create_react_agent`).
- **graph-writeback tools** (`add_intent`, `record_fact`, …) — `dream/tools.py`.

Five load-bearing details:

1. **Atomic intent claim** (`UPDATE … FOR UPDATE SKIP LOCKED` in `store.claim_next`) — one worker per intent.
2. **Debounce** (0.8s) — a burst of write-backs becomes one planner round.
3. **Stop condition** — planner proves the last goal, or the frontier empties with goals met.
4. **Shared multi-round todolist** (`planner_todos` table) — walks dependent chains step by step.
5. **Resume per intent** — a re-run intent continues its prior conversation via the checkpointer.

The planner/worker/goals **system prompts are deliberately kept full, not shortened**, since the
strict role separation they encode is the main source of the system's quality.

### Asset graph

The asset graph is more than a flat table: code computes the **dedup key** and the
**parent-child hierarchy** (root_domain → subdomain → service → endpoint; ip → service).
`graph_overview` reports `coverage {in_scope, tested, pct}`. The denominator is the
distinct assets anchored by this task's intent/fact/finding nodes whose host matches
`task_scope` (including subdomains). `tested` counts those with at least one direct
Fact/Finding anchor; this is a result-association ratio, not completeness of testing.
Workers pass only relevant `asset_ids` to `record_fact` / `report_finding`, using IDs
from the intent or `insert_asset`. Omitted/null IDs and `[]` both create no anchors;
there is no implicit inheritance. Duplicate IDs are collapsed; nonexistent IDs or
assets outside the task's anchors and explicit `task_scope` membership are rejected.

On startup, the idempotent `schema.sql` also repairs legacy `derived_from` edges
from Intent → Fact to Fact → Intent when both nodes belong to the edge's task.
Existing correct edges are retained; ambiguous kinds and cross-task edges are left
untouched. This does not backfill old Fact/Finding asset anchors, which cannot be
reliably inferred from a multi-asset intent.

## Layout

Top level separates the backend from the frontend; the backend is split into
packages so each layer grows by _adding a file_, not editing a monolith (one concern per file).

```
dream/                        project root
  docker-compose.yml          db + API + production web UI + internal auth bootstrap
  .env / .env.example         configuration
  out/                        reports / artifacts (host-visible)
  frontend/                   Next.js Dashboard/Tasks UI + Dockerfile
  backend/                    the Python backend
    Dockerfile                bundled toolchain image
    requirements.txt
    schema.sql                two graphs (exploration + asset) — idempotent, re-run on start
    skills/                   on-disk skills (api-recon)
    dream/                    the Python package
      config.py             env-driven config
    llm.py                chat-model factory (init_chat_model)
    main.py               CLI: create task → decompose goals → run engine
    storage/              the two-graph store, one concern per file
      db.py               asyncpg pool + schema bootstrap
      base.py             connection scope, task lifecycle, edge/anchor helpers
      exploration.py      exploration graph: goals/intents/facts, frontier, claim, overview+coverage
      assets.py           asset graph: dedup-keyed upsert, code-computed hierarchy, scope
      constraints.py      operating constraints + prompt block
      evidence.py         traced request/response records
      retest.py           finding re-verification
      __init__.py         Store = mix of the above
    tools/
      graph.py            planner read/dispatch + worker write-back tools
      goals.py            goals-agent tools (constraints, scope, set_goals)
      fs.py / shell.py / web.py   generic agent tools (files, run_command, http_request)
      domain/             pluggable pentest-domain tools (empty — ADD A FILE HERE)
    prompts/              planner/worker/goals prompts, one module each
    agents/               planner / worker / goals create_react_agent builders
    engine/               asyncio engine: planner loop + worker pool + atomic claim
```

## Core loop fidelity

Agent history is stored in PostgreSQL for CLI/Engine invocations of all five roles.
Add `--trace` to your existing run command (or set `DREAM_TRACE=1` in `.env`) to echo
model/tool events to stderr. Replay with `python -m dream.main --logs <task_id>`,
optionally `--intent <intent_id> --after-event <cursor> --limit 100 --format json`.
See [agent history](docs/AGENT_HISTORY.md) for Docker commands, paging and failure
semantics. This is operator history, separate from worker checkpoints.

New durable tasks can continue with `python -m dream.main --resume <task_id> --trace`.
PostgreSQL ownership prevents concurrent runs of the same task, checkpoints preserve
worker conversations, and original task/intent deadlines survive restart. Resume follows
Weaver's conversation policy: discard unfinished trailing tool calls, append
"Continue execution." and let the model continue, without a manual review/skip step.
Pending tasks are not mechanically replayed, but the model may choose the action again. See
[task recovery](docs/TASK_RECOVERY.md) for Docker commands, legacy/version/workdir
restrictions and the owner-bound Store contract. Pause/resume is also available in Tasks.

Goal proof and agent context contracts are documented in
[docs/AGENT_CONTEXT_CONTRACTS.md](docs/AGENT_CONTEXT_CONTRACTS.md).
`prove_goal` requires a confirmed fact/finding node ID from the current task and a
nonblank reason; proof metadata, the `proves` edge and goal state commit atomically.
Planner/Worker can inspect task-local lineage and paginated stored worker traces.
Existing completed goals are not backfilled or re-evaluated by this change.

Deadline/cancellation behavior and its limits are documented in
[docs/DEADLINE_CANCELLATION.md](docs/DEADLINE_CANCELLATION.md). New work/probes are
blocked during wrap-up; Planner, goal decomposition, Retester and settlement have
finite waits. Command cancellation also cleans up owned child processes.

[Retest verdict contracts](docs/RETEST_CONTRACTS.md) require fresh probe results from
the current session for fixed/reproducible, with a separate working control and any
required authentication check for fixed. Verdicts apply only after successful agent
completion; timeout/errors remain inconclusive. Reproduced findings become confirmed
again. These checks establish evidence provenance and prerequisites, not semantic
proof that the model's conclusion is correct.

[Scope and asset contracts](docs/SCOPE_ASSET_CONTRACTS.md) define exact URL origins,
explicit host/port and literal-IP CIDRs. Empty scope blocks HTTP; redirects are checked
before each send. HTTP tools, the recording proxy and coverage share this policy.
Asset URL keys preserve path/query case; startup migration preserves historical IDs
and anchors. Shell commands that bypass the proxy still require external isolation.

The planner→intent→queue→claim→writeback→wake loop, including:

- planner is the **sole** intent generator; workers never generate intents;
- intents live in a **persistent priority queue** (the frontier) and are **claimed atomically**;
- a worker's **finding wakes the planner mid-flight** (`on_finding`), not only on completion;
- the planner can **`kill_work`** (cancel a running worker) and **`steer_work`** (inject a live
  correction, delivered before the worker's next step via a `pre_model_hook`).

## Support subsystems (now implemented)

| Subsystem                   | Where                                                                                                             | Notes                                                                                                                                                                        |
| --------------------------- | ----------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Deadline + settlement       | `engine/engine.py` (`_deadline_coordinator`, `_settle`) + `prompts.SETTLE_WRAPUP`                                 | per-intent timeout & task deadline force a wrap-up turn that saves facts before cutting                                                                                      |
| Compaction                  | `agents/_shared.py` `make_pre_model_hook`                                                                         | trims sent-to-model history to `DREAM_COMPACTION_TOKENS` via `llm_input_messages`                                                                                            |
| Pinned worker mandate       | `engine.py` `_worker_system`                                                                                      | the intent lives in the SYSTEM prompt (never compacted); only the degradable overview rides in the user message                                                              |
| Output spill (not truncate) | `tools/_spill.py`                                                                                                 | large `run_command` / `http_request` output is saved to `cmd-output/` and the model gets a head + `read_file` pointer                                                        |
| Cold-graph digest           | `storage/coldgraph.py`; `engine.py` per-round `cold_maintain`; `expand_digest` tool                               | settled nodes go cold, then fold into a `digest` node; `graph_overview` shows the digest instead of the individual nodes, keeping planner context small as the graph grows   |
| Model profiles and retry     | `llm.py` + `registry.py` | Per-agent profile, conversation override, global env fallback; provider retries and revision cache; no task profile failover chain |
| Recording MITM proxy        | `proxy.py` (mitmproxy) + `storage/evidence.py`                                                                    | captures ALL tool traffic (run_command/curl/sqlmap + http_request) as evidence; subprocesses inherit HTTP(S)\_PROXY + the proxy CA. Off → falls back to tool-layer evidence. |
| Prompt registry             | `registry.py` + `agent_runtime.py` | Full code defaults seed versioned DB prompts; runtime overrides, revision checks and reset; Worker mandate remains pinned |
| Retester                    | `agents/retester.py`, `tools/retest.py`; `main.py --retest <id> --task <exp>`                                     | re-verifies a finding → reproducible / fixed / cannot_confirm                                                                                                                |
| Side-questions              | `tools/graph.py` `ask_side_question`                                                                              | answers a sub-question in a separate one-shot context                                                                                                                        |
| Report / export             | `storage/report.py` + `report.py`; auto-written after a run; `main.py --report <exp> --format md\|json [--out f]` | goals, findings (evidence + retests + lineage), facts, assets (hierarchy), coverage                                                                                          |

## Finding reports (Reporter)

The Reporter writes an evidence-based Markdown report for one confirmed finding.

Reports now store the evidence version they were written against. If bound evidence
changes, exports retain the old report with a regeneration notice; saves with an old
version are rejected. Historical reports with unknown versions are marked unversioned.
Tasks with all goals met stop active workers without waiting for queued intents;
pending report writers still finish within their existing time limit. Coverage is
unchanged. See [goal/report completion](docs/GOAL_REPORT_COMPLETION.md).
Its six tools read finding details, source-intent lineage, affected assets, worker
steps (including recorded output), and captured traffic, then save `payload.report`.
It has no shell, filesystem, web-request, scanning, or domain tools. The report covers
overview, impact, affected scope, reproduction, evidence, PoC, root cause and remediation.

Workers may attach inspected `traffic_refs` and `trace_refs` when reporting a finding,
or append them with `bind_finding_evidence`. Finding creation and its initial evidence
snapshots commit atomically. Reporter/Retester read preserved copies through
`get_finding_evidence`, even after source traffic/logs change or disappear. HTTP refs
remain optional, like Weaver; task-wide traffic is never automatically assigned as
proof. See [finding evidence contracts](docs/FINDING_EVIDENCE_CONTRACTS.md) for the
source comparison, versions, ordering, capture limits and remaining report freshness work.

From `backend/`, with the normal database/model configuration:

```sh
python -m dream.main --report-findings 12
python -m dream.main --report 12 --format md --out report-12.md
python -m dream.main --report 12 --format json --out report-12.json
```

`--report-findings` synthesizes all confirmed findings in the task, including replacing
existing synthesized reports. Dismissed findings are skipped. It reports partial failures,
continues with other findings, and exits with status 1 if any synthesis fails.
`--report` only exports stored data and does not call an LLM. Markdown uses the synthesized
report when present and otherwise retains the original detail/PoC rendering; JSON keeps both.

Docker Compose forwards `DREAM_AUTO_REPORT`, `DREAM_REPORT_TIMEOUT` and `DREAM_WORKERS`
from `.env`. It keeps `/app/dream-work` in host `./dream-work` and `/app/dream-proxy`
in host `./dream-proxy`, so PoCs, spilled output and proxy CA files survive `--rm`.
Both runtime directories are ignored by Git. This does not restore files lost in old
containers or persist the agent conversation currently held in RAM.

Set `DREAM_AUTO_REPORT=1` to generate reports in the background after workers save findings
(also during settlement). It defaults to `0`. Each session is bound to the exact saved
finding ID; the engine limits concurrent reporters to the worker count and waits for them
before returning for auto-export. Reporter failures do not stop exploration or remove findings.
Errors before a save preserve the prior report; a report saved before a later error remains
stored. Engine cancellation cancels and drains reporters.
`DREAM_REPORT_TIMEOUT` defaults to 180 seconds per session; `DREAM_MAX_TURNS` also bounds
agent steps. Retry failed reports with `--report-findings`.

MITM evidence is currently task-wide rather than bound to individual findings. The Reporter
must correlate captured flows with the actual finding/worker trace and state missing or
unverified details. It never repeats probes to fill gaps. Reports written mid-run reflect
the evidence available then; rerun synthesis after the task if later evidence is relevant.
This adds no schema migration or automatic evidence backfill.

## Agent toolset

Besides the graph-interaction tools, workers and planners get a set of generic capability
tools (filesystem + shell + web fetch), wired per run to a confined working directory:

| Tool                                                  | File             | Worker | Planner | Notes                                                       |
| ----------------------------------------------------- | ---------------- | :----: | :-----: | ----------------------------------------------------------- |
| `read_file` / `write_file` / `edit_file` / `list_dir` | `tools/fs.py`    |   ✅   |   ✅    | paths confined to the working dir                           |
| `glob_search` / `grep_search`                         | `tools/fs.py`    |   —    |   ✅    | planner only                                                |
| `run_command` (Bash)                                  | `tools/shell.py` |   ✅   |   ✅    | **enabled by default**, guard-gated                         |
| `sleep`                                               | `tools/shell.py` |   ✅   |   ✅    |                                                             |
| `http_request` / `web_fetch`                          | `tools/web.py`   |   ✅   |   ✅    | full response body; **scope-checked**; recorded as evidence |
| `web_search`                                          | `tools/web.py`   |  opt   |   opt   | off by default (`DREAM_WEBSEARCH=1`, needs `ddgs`)          |
| `skill` (meta-tool)                                   | `tools/skill.py` |   ✅   |   opt   | lists/loads on-disk skills visible to the agent             |

### Skills

Skills are on-disk bundles (`skills/<name>/SKILL.md` + `scripts/`) surfaced to an agent through
the `skill` meta-tool. Per-agent visibility lives in `skill_visibility`, and **`api-recon` is
seeded visible to the worker by default** (`api-recon → auto/pentest/worker`). The bundled
**`api-recon`** skill (route map, permission tree, static harvest, MPA spider, runtime harvest)
gives the worker real endpoint/parameter enumeration for recon. The agent calls
`skill("api-recon")` to get the instructions + script directory, then runs the scripts via
`run_command`.

- Registry/loader: `dream/skillkit.py` · meta-tool: `dream/tools/skill.py`
- Visibility + usage: `dream/storage/skills.py` (`skill_visibility`, `skill_usage`)

`http_request` is the key recon/probe capability (send `?id=1'`, read the error/body). It is
**refused for out-of-scope hosts** when the task has a scope — authorization enforced at the
tool, not just in the prompt.

## Command/Bash tool + guard (the worker's "hands")

Workers can run real shell commands via `run_command` — but it is **DANGEROUS and OFF by
default**, and every command passes the **Guard** first:

- `dream/guard.py`: hard denylist (catastrophic host-damage patterns) + a mode:
  `approve` (an operator OKs each command — default), `deny` (block), `allow` (isolated labs only).
- `dream/tools/domain/command.py`: runs in a confined working dir with a timeout; logs
  command+output as activity so other workers can reuse it.
- Enable with `DREAM_CMD_ENABLED=1`. In `approve` mode the CLI prompts you on the console.

> This is a safety gate, not a sandbox. Run the whole system in a container/VM and target
> only systems you own or are explicitly authorized to test.
