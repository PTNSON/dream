# Execution limits aligned with Weaver — 2026-11-06

Update 2026-11-13: the default Worker run limit is now 0 (unlimited).
The earlier 1200-second live verification below records the 2026-11-06 state.
The local `.env` also sets the whole-task deadline to 0. Existing task deadlines
already saved in PostgreSQL remain explicit task budgets.
On the next database startup, a one-time registry migration clears run and step
limits from existing builtin agents. It does not reset later operator changes.
This unlimited Worker default is a deliberate difference from Weaver, whose builtin
Worker defaults to 1200 seconds per run; Weaver also accepts 0 for unlimited runs.

The local API was still launched with smoke-test overrides: a 300-second whole-task
deadline, 120-second agent runs, 32 steps and reduced model output/retries. All six
builtin registry rows had also been seeded with 32/120. Editing only `.env` could
not fix the live process or the persisted rows. Task #4 therefore legitimately
finished as `timeout` after the deadline plus initialization/settlement time; this
was unrelated to provider-account balance.

## Compared source

In the local Weaver checkout:

- `server/server.go`, `createTaskReq.TimeoutSeconds`: zero/omitted is unlimited.
- `agent/planner.go`: no independent Planner wall-clock cutoff; an explicit task
  deadline bounds the round. `MaxTurns=0` means unlimited.
- `db/db.go` builtin seeding and `db/schema.sql`: current run_seconds default is
  1200 seconds; zero remains supported. This is the per-run limit, not the whole task.

Dream now defaults to:

| Setting | Default | Meaning |
| --- | --- | --- |
| `DREAM_DEADLINE` | 0 | No automatic whole-task deadline |
| `DREAM_MAX_TURNS` | 0 | No configured agent step cutoff |
| `DREAM_PLANNER_TIMEOUT` | 0 | No independent Planner cutoff |
| `DREAM_RUN_TIMEOUT` | 0 | No default Worker intent run limit |
| `DREAM_STAGNATION_ROUNDS` | 0 | No automatic stop after four idle rounds |
| `DREAM_SETTLE_TIMEOUT` | 60 | Finite task wrap-up when explicitly timed out |

Positive task/run/step limits still work. Pause, Stop, cancellation, per-tool
timeouts, scope restrictions and bounded settlement remain in effect. This change
aligns execution limits; it does not claim full Weaver engine parity.

Zero is supported end to end: registry DTO validation, idempotent database CHECK
migration, runtime timeout contexts, Planner scheduling and conversation controls.
LangGraph requires a positive integer recursion_limit; `dream/budgets.py` translates
unlimited to `sys.maxsize` while preserving the smaller of any positive caller and
registry limits. Callers and standalone/fake agent builders use this translation too.

Schema migration preserves existing operator values; future builtin Planner rows
are seeded with run_seconds=0. The local six smoke-seeded builtin rows were explicitly
updated to max_turns=0, Planner run_seconds=0 and other builtin run_seconds=1200.
Profiles, prompts, bindings, findings, task history and terminal task states were
preserved. Backups of the old local timing values are in ignored `.runtime/` files.

`backend/run_local.py` replaces timing overrides with project `.env` configuration.
The ignored legacy launcher delegates to it. Local Windows retains its existing
HTTP-only capability; Linux Docker still supplies shell/proxy tooling. Defaults in
Python, Compose and `.env.example` agree. The actual local API was restarted and its
non-secret effective settings recorded in `.runtime/active-config.json`.

## Verification

- Four budget contract tests and 16 deadline/settlement/cancellation tests pass.
- Registry coverage includes 19 PostgreSQL cases, the positive-only schema upgrade,
  configured zero limits, real scripted LangGraph invocation, three local MCP
  transport cases and two input/profile validation cases.
- The 36 task-manager/control cases pass, including real child lifecycle,
  Pause/Resume/Stop, deadline preservation and checkpoint preservation.
- Initial parallel integration groups collided on database-scoped advisory locks
  despite separate schemas; failed cases were rerun in a separate test database.
  Two wall-clock-sensitive cases were rerun without competing test groups and pass.
  An initial PostgreSQL port setup error and a mistyped test-module name were test
  orchestration errors, not application failures; neither is counted as coverage.
- Four budget tests also pass on Linux Python 3.12 in the backend image with
  networking disabled and current source mounted read-only.
- Live API health and the UI Tasks bridge return 200. Effective task/Planner/step
  limits are zero and Worker run limit is 1200. Existing tasks #1–#4 are unchanged.

No new model run, task, report, retest or target request was started. Task #4 remains
terminal; new limits apply to future tasks. The isolated regression cluster is
stopped after verification; the user's main database/API/UI remain running.
