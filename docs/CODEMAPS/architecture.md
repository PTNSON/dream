<!-- Generated: 2026-11-22 | Scope: Dream pentest-agent harness | ~700 tokens -->
# Architecture

Dream = Python/LangGraph planner/worker engine for authorized security testing,
driven by two persistent Postgres graphs. Agents invoke a bundled CLI toolchain
(Kali-based backend image) via `run_command`; the browser is an MCP server.

## Two layers (do not confuse)
1. Engine — `dream/engine/engine.py`: a plain asyncio orchestrator (NOT a graph).
   - 1 planner loop (wakes on graph-change edge or heartbeat, debounced).
   - N worker loops (each claims one open intent `FOR UPDATE SKIP LOCKED`).
   - deadline coordinator forces a settlement round when budget expires.
2. Agents — `dream/agents/*`: each a LangGraph `create_react_agent` (reason→tool).
   planner / worker / goals / retester / reporter / mainagent. Prompts in
   `dream/prompts/`, DB-editable in registry_prompts.

## Flow
```
goal --> goals(decompose) --> planner(add_intent/todos) --> [worker ...]N
            ^                        |  prove_goal                |
            |  worker write-back wakes planner <-----------------+
            +-- stop: last goal proven OR frontier empty
findings --> reporter ;  retester re-runs a finding to confirm
```

## Graphs (Postgres)
- Exploration graph (`storage/exploration.py`): intents/facts + planner_todos.
- Asset graph (`storage/assets.py`, `companies.py`): root_domain→subdomain→
  service→endpoint; ip→service; company_scope ownership; coverage overview.
- Cold-graph digest (`storage/coldgraph.py`): settled nodes fold into a digest
  so planner context stays small.

## Processes / deployment
3 containers: db (postgres) + api (FastAPI UI/control) + web (Next.js UI 8386);
bootstrap one-shot; `dream` CLI profile. Target (Juice Shop) runs separately.
See [backend.md](backend.md), [data.md](data.md), [dependencies.md](dependencies.md).

## Safety
- Guard (`dream/guard.py`): denylist + approve/deny/allow mode on run_command.
- Interceptor (`dream/interception.py`): Weaver-parity built-in rules (storage/
  interception.py) evaluated before each tool call; asset blocking on discovery.
- Recording proxy (`dream/proxy.py`, mitmproxy): captures tool traffic as evidence.
