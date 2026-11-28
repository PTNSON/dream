# Backend regression tests

These files are development checks, not application services. Keep them in the
repository: they protect task admission/control, recovery/checkpoints, scope,
evidence, registry/MCP and UI-facing API contracts when the core changes.
They do not run when the API/UI starts and are excluded from the production
Docker build context. The fixture programs are used by subprocess/MCP/lifecycle
tests; removing them independently breaks those checks. The access-control lab is
an optional manual smoke fixture, never a default Compose service.

Frontend tests are in `frontend/tests/` and cover the task bridge, lifecycle state,
graph pagination/projection/layout and the ASM page helpers. They are also excluded
from the frontend Docker build context. Generated test reports/caches are ignored
by Git; test source remains versioned.

`test_overview.py` validates the read-only global dashboard on isolated PostgreSQL:
conversation exclusion, confirmed/unrated finding counts, task execution states,
JavaScript-safe string IDs, all-time counts versus 7/30-day GMT+7 buckets, and HTTP
auth/validation/no-store. No provider or target calls. See
[Dashboard UI](../../docs/DASHBOARD_UI_2026-11-05.md).

`test_mainagent_delivery_recovery.py` covers scheduler recovery after transient polling
errors (including an active model call), readiness health, logged runner failures,
explicit interruption without replay, pool/lock cleanup, persistent task-local hints,
delivery transaction rollback and deferred commands during resume. A real owner process
is killed before the worker hook and after its synchronous checkpoint, then resumed
with the actual Engine/worker/LangGraph stack to verify correction delivery and message-ID
deduplication. Applied kill commands also survive recreation. No target/provider calls.

`test_task_chat_sources.py` covers actual MainAgent LangGraph/tool/checkpoint turns,
conversation restoration/isolation, idempotency, Engine-owner coexistence, cancellation,
orphan recovery/token fencing, durable planner/worker commands and delivery to an actual
owner subprocess. Direct-source pagination/evidence snapshots/proofs/local derivation,
no recursive source access, mutation isolation, unchanged coverage and authenticated
FE contracts are exercised on isolated PostgreSQL with scripted models only.
See [MainAgent/source-task contracts](../../docs/MAINAGENT_SOURCE_TASKS.md).

`test_application_api.py` completes the six-step backend flow: task/traffic/evidence/report
and artifact reads, >1000-finding export, durable commit-safe event cursors/rollback/SSE,
manual job idempotency/progress/cancel/orphan proof recovery, global CLI admission and
interrupted Goals normalization. A real uvicorn/local HTTP run exercises create/run,
pause/resume, file/evidence/report, fresh Retester tools, SSE disconnect/reconnect and
backend kill/restart during both Reporter and Retester. Models are scripted and the
target is loopback only; task subprocess isolation is covered by the existing real
process suites. See [API completion](../../docs/CORE_API_COMPLETION_2026-11-04.md).

`test_graph_api.py` covers Exploitation Graph reads, independent
node/edge cursors with endpoint summaries, >100 nodes/edges and JavaScript-safe bigint IDs,
filters, foreign-task isolation and legacy bad edges, node details, report freshness,
removed asset-graph routes (404) and full history
payload/tool-name correlation. Real PostgreSQL read-only snapshots are checked while a
writer commits, plus auth/404/validation and HTTP contracts. No model/target calls.
See [graph API contracts](../../docs/GRAPH_READ_API.md).

`test_task_control.py` covers authenticated Pause/Resume/Stop, immutable stopped outcome,
queue/bootstrap/resume state conflicts, owner/job drain acknowledgement, unchanged deadlines,
actual Engine/LangGraph checkpoint preservation, direct CLI controls and process control
after losing the old manager's OS handle. A real child that ignores cancellation exercises
the private-entrypoint hard-stop watchdog. Auxiliary registry cancellation, interval suppression,
schema upgrades and completion/Stop races are included. Fixtures use scripted models/local
graph writes and isolated PostgreSQL; no provider/target calls. See
[task control](../../docs/TASK_CONTROL.md).

`test_task_manager.py` covers atomic task creation, authenticated Start/status/dequeue,
FIFO/idempotency, competing admissions, exclusive owners, process/job connection loss,
standby schedulers, real subprocess kill/recovery/shutdown, preserved deadlines and
Goals not rerunning. The process fixture shares the production CLI runner but replaces
Goals/Engine with local graph writes. `test_proxy_scope.py` exercises actual OS-assigned
proxy listeners with loopback HTTP servers. No LLM provider or target is contacted.
See [task manager contracts](../../docs/TASK_MANAGER.md).

`test_transcript.py` covers real model/tool history exports, tool result/error name
correlation, >100 sessions/events, consistent live snapshots without blocking writers,
task/session/intent/cursor isolation, full Unicode/large payloads, atomic file writes
and cancellation cleanup, authenticated downloads and a fresh CLI process without a model.

`test_registry.py` covers agent/prompt CRUD and concurrent edits, real per-agent
profile/tool/skill selection, Worker mandate preservation, persisted custom chats,
authenticated management/message/replay APIs, transactional event/trigger jobs,
parallel limits, interrupted runs and actual SDK stdio/HTTP/SSE MCP execution with
subprocess cleanup. All models are scripted and MCP/HTTP servers are local fixtures.

`test_goal_report_completion.py` checks immediate all-goals completion/cancellation,
terminal claim admission, owned resume with stale-report synthesis, evidence-version
conflicts and atomic saves, legacy/unversioned reports, concurrent binding/save,
Markdown/JSON freshness markers and scripted Reporter conflict recovery. Coverage
semantics are unchanged; existing anchor/scope/coverage regressions remain applicable.

`test_finding_evidence.py` covers optional strict reference schemas, ordered/deduplicated
HTTP/command snapshots, atomic rollback, task/assignment boundaries, source changes or
deletion, concurrent append/CAS/opposite order, paging/fenced reads, corrupt snapshot
refusal, task deletion, actual scripted Worker/Reporter tool calls and Markdown/JSON.
It uses stored fixtures only; no target/provider calls. See
[finding evidence contracts](../../docs/FINDING_EVIDENCE_CONTRACTS.md).

`test_retest.py` covers current-session proof IDs and cross-task/run isolation,
fixed/control/auth requirements, pending verdicts, atomic/idempotent finalization,
re-confirmation after recurrence, explicit inconclusive results, missing history,
duplicate saves, rollback, actual engine cancellation and timeout/model errors after
staging fixed. Real LangGraph callbacks persist HTTPX MockTransport fixture responses;
no target or provider is contacted. See [retest contracts](../../docs/RETEST_CONTRACTS.md).

`test_recovery.py` and `fixtures/recovery_process.py` cover PostgreSQL checkpoints,
exclusive owners/stale-write and tool fencing, owner connection loss, slow transactions,
persisted budgets, Weaver-style continuation after unfinished tools, partial parallel
results, reopening old review lists, missing checkpoints and legacy/version rejection.
Real subprocess kills verify CLI resume after committed effects. Scripted models do
not repeat old effects; a model is allowed to choose a new call for the same action.
No provider or target is called. See [task recovery](../../docs/TASK_RECOVERY.md).

`test_agent_logging.py` covers operator sessions/model/tool callbacks, concurrent
intent/task isolation, tool pairing/errors/cancellation, cursor replay, dedup and
schema rebootstrap, raw returned message content without provider config dumps,
live preview vs stored payload, incomplete-log handling and a fresh CLI subprocess
that replays history without a model. Logs are separate from agent-facing traces.
See [operator history](../../docs/AGENT_HISTORY.md).

The suite also covers agent goal-proof/context contracts in `test_agent_context.py`:
atomic proof writes, invalid/missing evidence, competing proofs and rollback; finding
parents and task-local lineage; accurate frontier totals; paginated trace indexes and
full step reads with literal search; task/intent isolation; and a real LangGraph Planner
using a scripted model to read stored context and commit a goal proof. All database
tests use only the dedicated `DREAM_TEST_PG_DSN` below.

`test_deadline.py` covers engine/intent cancellation, bounded Planner/Goals/Retester
and settlement waits, deadline admission (including real LangGraph tool calls),
no command after approval expires, no request after a slow scope lookup, and bounded
report tails. `test_processes.py` runs small real processes on Windows/Linux to check
timeout/cancellation cleanup of children, spawn races, background children and output.
Additional PostgreSQL cases test intent admission and expiry before transaction commit.
See [deadline/cancellation behavior](../../docs/DEADLINE_CANCELLATION.md) for limits.

`test_scope.py` covers exact origin/port, root vs exact host, IPv4/IPv6/CIDR/IDNA,
fail-closed empty/invalid scope, fallback parsing, typed-rule-only policy rows (the legacy
asset-row fallback is refused) and per-hop redirects/evidence.
`test_proxy_scope.py` runs a real optional mitmproxy with temporary loopback servers;
it verifies forwarding, blocked cross-port redirects, forged Host and CONNECT refusal.
It skips explicitly if mitmproxy is not installed. No target or provider is contacted.
See [Web ASM](../../docs/WEB_ASM.md) for where scope now lives.

Web ASM suites (isolated PostgreSQL, no model; network only to loopback servers inside the test):
`test_asm.py` (identity, scoring bounds, exposure CRUD/merge, status rules, campaign isolation,
coverage), `test_asm_prescan.py` (profiles, scanner against a fake SPA incl. soft-404 and
off-origin strings, snapshots/drift, failure handling, production fetch through the scope gate),
`test_asm_scope.py` (the scope safety gate at the WebRequest tool: out-of-scope refusal, Host
smuggling, revoke, redirects, shared-target widening), `test_asm_loop.py` (planner/worker closed
loop and runtime registration) and `test_asm_api.py` (`/api/asm` incl. a real manual scan).

Run from `backend/` with the backend dependencies installed:

```powershell
# A dedicated PostgreSQL test database; never use the application's DREAM_PG_DSN.
$env:DREAM_TEST_PG_DSN = 'postgresql://test_user:test_password@127.0.0.1:55439/dream_graph_test'
python -B -m unittest discover -s tests -v
```

No LLM, API key, or target requests are needed. The suite uses standard-library
`unittest`, asyncpg, LangChain and the actual `Store` and `StructuredTool` objects.
Without `DREAM_TEST_PG_DSN`, database tests are explicitly skipped and tool tests run.
Each database test bootstraps the real `schema.sql` in a randomly named schema and
drops only that schema after the test. The DSN user needs schema creation rights.
Migration tests seed old edges then rerun the full startup schema twice, including
existing correct edges, timestamps, ambiguous kinds and cross-task anomalies.

`test_reporter.py` runs a real LangGraph Reporter with a scripted local chat model,
the actual StructuredTools, and PostgreSQL. It verifies report persistence, lineage,
raw traffic/step reads, assignment/task boundaries, legacy rendering, CLI synthesis
and Markdown/JSON export, failure/timeout handling, exact finding-ID callbacks and
background task draining/cancellation. It does not contact an LLM provider or target;
these tests verify orchestration and data behavior, not real-model report quality.

For example, a disposable server can run in a separate Docker container with no
existing volumes attached:

```sh
docker run -d --name dream-graph-test -p 127.0.0.1:55439:5432 \
  -e POSTGRES_USER=test_user -e POSTGRES_PASSWORD=test_password \
  -e POSTGRES_DB=dream_graph_test --tmpfs /var/lib/postgresql/data postgres:16-alpine
```

Stop/remove only this test container when finished. Do not run `compose down -v`
against the application's database.

## Repeatable Docker lifecycle verification

From the repository root, run `bash runfrontend.sh --verify` (or
`runfrontend.bat --verify` on Windows). The `verify` Compose profile starts its own
PostgreSQL service with disposable tmpfs storage; no provider keys or real targets
are used. A separate database is required because scheduler advisory locks are
database-wide, even when test tables use separate schemas.

The suite covers launcher start/update/stop behavior, database/scheduler health,
real managed-process Pause/Resume, and a scripted LangGraph Task over HTTP. By
default the HTTP Task stays active for 330 seconds, then pauses, survives an API
restart without automatic resumption, resumes from its checkpoint and completes.
It checks model/tool event persistence, synthetic token usage, artifacts, and an
intentional model-error recording. Set `DREAM_SMOKE_ACTIVE_SECONDS=0` for a quick
run; this only changes fixture duration, not production budgets.

Results, replay JSONL and API logs are written to `out/verification/` (ignored by
Git). The launcher cleans up only the test database container. Regression source
remains outside the production image and is mounted read-only for this command.

`--verify-browser` runs Chromium against a local SPA using the actual MCP and CLI.
It checks Worker binding/recordings, concurrent context isolation, SPA actions,
proxy scope/traffic, cookie/storage restoration after cancellation, and daemon
cleanup. It uses the same private test database, with no provider calls. See
[browser runtime](../../docs/BROWSER_RUNTIME.md).
