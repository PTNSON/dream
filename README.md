# D.R.E.A.M

> **Dynamic Reconnaissance and Exploitation with Autonomous Multi-agents**

A **two-graph + planner/worker + event-driven engine** agent architecture for authorized
security testing, built in Python on LangGraph.

This is a learning/skeleton codebase. It keeps the parts that actually make the architecture
work and leaves the rest (traffic-recording proxy, approval gate, compaction, LLM pool/
failover, retester, deadline coordinator) for later.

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
`task_scope` is the coverage denominator, and `graph_overview` reports
`coverage {in_scope, tested, pct}` so the planner can use coverage as a floor in its
acceptance checks.

## Layout

Top level separates the backend from the (future) frontend; the backend is split into
packages so each layer grows by _adding a file_, not editing a monolith (one concern per file).

```
dream/                        project root
  docker-compose.yml          db + backend + lab target (+ future frontend)
  .env / .env.example         configuration
  out/                        reports / artifacts (host-visible)
  frontend/                   (future) web UI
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
| LLM failover / retry        | `llm.py`                                                                                                          | `.with_retry()` + `.with_fallbacks()` over `DREAM_MODEL_FALLBACKS`                                                                                                           |
| Recording MITM proxy        | `proxy.py` (mitmproxy) + `storage/evidence.py`                                                                    | captures ALL tool traffic (run_command/curl/sqlmap + http_request) as evidence; subprocesses inherit HTTP(S)\_PROXY + the proxy CA. Off → falls back to tool-layer evidence. |
| Editable prompts            | `storage/prompts.py` (`agent_prompts`)                                                                            | planner/worker/goals/retester prompts live in the DB (seeded from the code constants); tune at runtime with `set_prompt`, no recompile                                       |
| Retester                    | `agents/retester.py`, `tools/retest.py`; `main.py --retest <id> --task <exp>`                                     | re-verifies a finding → reproducible / fixed / cannot_confirm                                                                                                                |
| Side-questions              | `tools/graph.py` `ask_side_question`                                                                              | answers a sub-question in a separate one-shot context                                                                                                                        |
| Report / export             | `storage/report.py` + `report.py`; auto-written after a run; `main.py --report <exp> --format md\|json [--out f]` | goals, findings (evidence + retests + lineage), facts, assets (hierarchy), coverage                                                                                          |

## Agent toolset

Besides the graph-interaction tools, every agent gets a set of generic capability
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
