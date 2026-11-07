# Local backend + real-agent smoke — 2026-11-06 (Asia/Saigon)

## Running services

- Backend: `http://127.0.0.1:8000`; `/api/health` reports MainAgent service running.
- Frontend: `http://127.0.0.1:8386`; Tasks and Dashboard use actual API data.
- New local application PostgreSQL: loopback port 5432, database `dream`, data at `backend/.runtime/postgres/data`. No existing database was overwritten. Previous report files were not imported as task history.
- Owned local target: `http://127.0.0.1:8890`, intentionally vulnerable access-control fixture. Reproducible source: `backend/tests/fixtures/local_access_control_lab.py`. Accounts/projects are synthetic.
- Docker was not installed/available in this environment. The existing portable PostgreSQL binaries were used. Runtime files are ignored by Git.
- A missing `DREAM_API_TOKEN` was generated in the ignored root `.env`; provider credentials were retained and never printed.

The running backend uses `backend/.runtime/run_backend.py`, with process-local smoke settings: shell tools disabled, proxy disabled (HTTP tool-layer evidence is enabled), absolute project `dream-work`, one admitted task/operation, deadline 300s, worker/agent timeout 120s, planner 60s, settlement 45s, 32-turn guard, 4096 output-token cap and one provider retry. These overrides did not replace the user's root `.env` preferences. This is an HTTP-only local test setup, not a Docker/shell test.

The application backend/database and lab are left running for review. The separate regression cluster on 55443 has been stopped.

## Actual runs through UI

| Task | Result | Observation |
|---|---|---|
| 1 | Stopped | Initial live run exposed a missing `langchain-openai` adapter in the local venv. No finding. |
| 2 | Stopped | Goals tool calls used `goal` / `value` / `description`, while loose list-of-dict tools expected `text` / `reason`. Inputs were silently skipped; planner context did not retain the raw description/typed scope and wandered looking for the supplied target. HTTP scope checks blocked wrong destinations. No finding. |
| 3 | Completed (`achieved`) | Same local objective/context, after the fixes below. Elapsed execution 61.995s; 1/1 goal met; 1 confirmed high-severity IDOR finding (#19); 11 captured HTTP exchanges, all on 127.0.0.1:8890; 7 bound traffic snapshots. |

Task 3: `http://127.0.0.1:8386/tasks/3`.

The finding verifies authentication separately from object authorization: Alice logs in (user 1), sees her own project 101, gets HTTP 200 reading Bob's project 202 with the same Alice session and observes owner 2 plus the synthetic proof marker. An unauthenticated request for project 202 returns 401. Goal #17 is proved using confirmed finding #19 and these observations. No out-of-lab traffic was recorded.

Worker intent #18 reached the deliberately reduced step/settlement guard and was saved as exhausted; its finding/fact were committed. Planner then proved the goal from finding #19 and completed the task. This is not a claim that every worker phase ended normally or that default-budget performance was benchmarked.

## Fixes made from live evidence

1. BFF same-origin writes: Next dev normalized its internal URL to localhost while the browser used 127.0.0.1. Compare the browser Origin with the actual request Host authority. Cross-origin writes remain blocked and covered by regression tests.
2. Real node-list DTOs provide `label`/`severity`, not full `payload`. UI now handles those lightweight records and fetches node detail before rendering a finding payload. Added tests for missing/null payloads.
3. Installed the already-required OpenAI adapter in the venv. Runtime versions observed: langchain-openai 1.7.4, openai 3.46.0, langchain-core 1.7.6. `pip check` passed.
4. Goals/constraints/todos now have explicit nested Pydantic inputs. Canonical `text`/`content` fields are advertised in tool schemas; observed `goal`/`value`/`description`/`step` aliases normalize without losing content. Malformed batches fail before any writes; unknown todo fields produce validation errors instead of silently dropping work. MainAgent directives use the same canonical inputs.
5. Graph context includes this task's original description and exact normalized typed scope. Planner and Worker receive them even if decomposition is incomplete. Coverage formulas and authorization rules are unchanged; direct-source task scope is not merged into the current task.

## Post-completion checks

- UI Report generated actual report job #1; job completed, finding #19 report status is `current`, evidence version 1, no failed findings. Markdown export returned 200.
- UI Chat created conversation #1 and a real MainAgent turn. It completed and read the stored goal/finding/evidence. No operator directives were created and the completed task was not resumed. This exercises the chat flow, not a systematic factuality evaluation of its prose.
- Dashboard shows actual recorded token metadata, model usage and traffic. At the post-report snapshot all 76 model responses across the three trials were metered; caching was also recorded. Counts may change with later interactions.
- The actual smoke covered Create/Start and Stop for failed attempts, model/tool logging, scope/evidence, goal proof, report and MainAgent. Pause/Resume was not exercised against the live successful task because it completed before the attempted pause; unit/previous UI fixture checks cover the action mapping only.

## Validation

- 53/53 selected backend tests passed: tool input contracts, agent context/logging, goal/report completion and overview. PostgreSQL tests used temporary schemas in the separate cluster, not the application database.
- The existing owned-engine/report test initially hit its 5s outer timeout on Windows. Its timing window was changed to 15s while natural deadline/worker/heartbeat timers were moved to 60s (planner 30s), so the test still requires goal-driven completion before those timers. Runtime engine logic was not changed to make the test pass. The final combined run passed.
- 14/14 frontend bridge/state tests passed, including the two live regressions. TypeScript passed.
- Live Playwright inspected real goal/finding DTOs, event records, bound evidence, chat and Markdown report. No browser route fixtures remain.
- No full backend suite, production frontend build, shell/Docker exercise or broad pentest benchmark was performed. This is one deliberately simple owned local IDOR test; it does not establish overall agent superiority.

Artifacts: runtime logs and test summaries under ignored `backend/.runtime/`; screenshots and exported Markdown under this chat's visualization directory (`live-task3-*`). Failed attempts remain in the application task history for review.
