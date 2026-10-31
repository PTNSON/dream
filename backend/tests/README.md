# Exploration graph and Reporter regression tests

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
fail-closed empty/invalid scope, fallback parsing, case-sensitive asset URLs,
per-hop redirects/evidence, task-local rules, and idempotent/atomic legacy migrations.
`test_proxy_scope.py` runs a real optional mitmproxy with temporary loopback servers;
it verifies forwarding, blocked cross-port redirects, forged Host and CONNECT refusal.
It skips explicitly if mitmproxy is not installed. No target or provider is contacted.
See [scope/asset contracts](../../docs/SCOPE_ASSET_CONTRACTS.md) for upgrade behavior.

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
