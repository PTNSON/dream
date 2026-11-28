-- Dream — a two-graph skeleton (LangGraph edition).
-- Idempotent: safe to rerun on every start ("restart = migrate").

-- =====================================================================
-- EXPLORATION GRAPH (per task) — "how far it has been explored"
-- One exploration row IS one task in this skeleton.
-- =====================================================================
CREATE TABLE IF NOT EXISTS explorations (
    id          BIGSERIAL PRIMARY KEY,
    goal        TEXT NOT NULL,
    description TEXT,
    status      TEXT NOT NULL DEFAULT 'open'
                  -- achieved=all goals met; failed=error/abandoned; timeout=wall-clock
                  -- deadline hit with goals unmet; stalled=stagnation guard (no new
                  -- findings/facts for N rounds while idle) with goals unmet;
                  -- stopped=explicit operator Stop, not goal completion.
                  CHECK (status IN ('open','achieved','failed','timeout','stalled','stopped')),
    round_no    BIGINT NOT NULL DEFAULT 0,          -- planner round counter
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- Existing installs: widen the status check, including explicit operator Stop.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_constraint
               WHERE conrelid='explorations'::regclass AND conname='explorations_status_check'
                 AND pg_get_constraintdef(oid) NOT LIKE '%stopped%') THEN
        ALTER TABLE explorations DROP CONSTRAINT explorations_status_check;
        ALTER TABLE explorations ADD CONSTRAINT explorations_status_check
            CHECK (status IN ('open','achieved','failed','timeout','stalled','stopped'));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS exploration_nodes (
    id             BIGSERIAL PRIMARY KEY,
    exploration_id BIGINT NOT NULL REFERENCES explorations(id) ON DELETE CASCADE,
    kind           TEXT NOT NULL CHECK (kind IN ('begin','goal','intent','fact','finding','hint','digest')),
    payload        JSONB NOT NULL DEFAULT '{}',
    priority       INT  NOT NULL DEFAULT 0,
    state          TEXT NOT NULL DEFAULT 'open',
    owner          TEXT,
    blocked_reason TEXT,
    -- cold-graph digest: cold_since_round stamps the planner round a settled node went
    -- "cold" (NULL = hot); folded nodes are those covered by an active digest.
    cold_since_round BIGINT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at   TIMESTAMPTZ,
    CONSTRAINT ck_node_state CHECK (
        (kind='begin'   AND state IN ('open')) OR
        (kind='intent'  AND state IN ('open','running','paused','done','blocked','exhausted','stopped','deleted')) OR
        (kind='goal'    AND state IN ('open','met','abandoned')) OR
        (kind='fact'    AND state IN ('confirmed','dismissed','origin')) OR
        (kind='finding' AND state IN ('confirmed','dismissed')) OR
        (kind='hint'    AND state IN ('active','consumed')) OR
        (kind='digest'  AND state IN ('active','superseded'))
    )
);
-- existing installs: add the cold stamp + widen the kind/state checks for 'digest'.
ALTER TABLE exploration_nodes ADD COLUMN IF NOT EXISTS cold_since_round BIGINT;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_constraint
               WHERE conrelid='exploration_nodes'::regclass AND conname='exploration_nodes_kind_check'
                 AND pg_get_constraintdef(oid) NOT LIKE '%digest%') THEN
        ALTER TABLE exploration_nodes DROP CONSTRAINT exploration_nodes_kind_check;
        ALTER TABLE exploration_nodes ADD CONSTRAINT exploration_nodes_kind_check
            CHECK (kind IN ('begin','goal','intent','fact','finding','hint','digest'));
    END IF;
    IF EXISTS (SELECT 1 FROM pg_constraint
               WHERE conrelid='exploration_nodes'::regclass AND conname='ck_node_state'
                 AND pg_get_constraintdef(oid) NOT LIKE '%digest%') THEN
        ALTER TABLE exploration_nodes DROP CONSTRAINT ck_node_state;
        ALTER TABLE exploration_nodes ADD CONSTRAINT ck_node_state CHECK (
            (kind='begin'   AND state IN ('open')) OR
            (kind='intent'  AND state IN ('open','running','paused','done','blocked','exhausted','stopped','deleted')) OR
            (kind='goal'    AND state IN ('open','met','abandoned')) OR
            (kind='fact'    AND state IN ('confirmed','dismissed','origin')) OR
            (kind='finding' AND state IN ('confirmed','dismissed')) OR
            (kind='hint'    AND state IN ('active','consumed')) OR
            (kind='digest'  AND state IN ('active','superseded'))
        );
    END IF;
END $$;
CREATE INDEX IF NOT EXISTS idx_expnodes_part ON exploration_nodes(exploration_id, kind);
-- frontier index: the hot path the worker pool claims from.
CREATE INDEX IF NOT EXISTS idx_expnodes_frontier ON exploration_nodes(exploration_id, priority DESC)
    WHERE kind='intent' AND state='open';
ALTER TABLE exploration_nodes ADD COLUMN IF NOT EXISTS run_started_at TIMESTAMPTZ;
ALTER TABLE exploration_nodes ADD COLUMN IF NOT EXISTS run_deadline_at TIMESTAMPTZ;

-- One durable CLI/Engine owner; advisory connection lock prevents concurrent owners.
CREATE TABLE IF NOT EXISTS task_runtime (
    exploration_id BIGINT PRIMARY KEY REFERENCES explorations(id) ON DELETE CASCADE,
    version INTEGER NOT NULL DEFAULT 1,
    owner_token UUID,
    heartbeat_at TIMESTAMPTZ,
    phase TEXT NOT NULL DEFAULT 'initializing',
    run_state TEXT NOT NULL DEFAULT 'idle',
    started_at TIMESTAMPTZ,
    deadline_at TIMESTAMPTZ,
    settle_deadline_at TIMESTAMPTZ,
    review_ids BIGINT[] NOT NULL DEFAULT '{}'
);
ALTER TABLE task_runtime ADD COLUMN IF NOT EXISTS workdir TEXT NOT NULL DEFAULT '';
ALTER TABLE task_runtime ADD COLUMN IF NOT EXISTS stop_reason TEXT;

-- Persistent task admission. Execution status is separate from exploration outcome.
CREATE TABLE IF NOT EXISTS task_executions (
    exploration_id BIGINT PRIMARY KEY REFERENCES explorations(id) ON DELETE CASCADE,
    ticket BIGSERIAL NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('draft','queued','running','completed','failed','interrupted','cancelled','paused','stopped')),
    mode TEXT NOT NULL CHECK (mode IN ('bootstrap','resume')),
    workers INTEGER NOT NULL CHECK (workers BETWEEN 1 AND 32),
    token UUID,
    queued_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    started_at TIMESTAMPTZ,
    ended_at TIMESTAMPTZ,
    error TEXT
);
CREATE INDEX IF NOT EXISTS idx_task_execution_queue ON task_executions(ticket) WHERE state='queued';
ALTER TABLE task_executions ADD COLUMN IF NOT EXISTS control_action TEXT CHECK (control_action IN ('pause','stop'));
ALTER TABLE task_executions ADD COLUMN IF NOT EXISTS control_reason TEXT;
ALTER TABLE task_executions ADD COLUMN IF NOT EXISTS control_requested_at TIMESTAMPTZ;
ALTER TABLE task_executions ADD COLUMN IF NOT EXISTS control_ack_at TIMESTAMPTZ;
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='task_executions'::regclass
               AND conname='task_executions_state_check' AND pg_get_constraintdef(oid) NOT LIKE '%paused%') THEN
        ALTER TABLE task_executions DROP CONSTRAINT task_executions_state_check;
        ALTER TABLE task_executions ADD CONSTRAINT task_executions_state_check
            CHECK (state IN ('draft','queued','running','completed','failed','interrupted','cancelled','paused','stopped'));
    END IF;
END $$;

-- Full LangGraph snapshots and pending writes; task-scoped, async-only saver.
CREATE TABLE IF NOT EXISTS agent_checkpoints (
    exploration_id BIGINT NOT NULL REFERENCES explorations(id) ON DELETE CASCADE,
    thread_id TEXT NOT NULL,
    namespace TEXT NOT NULL,
    checkpoint_id TEXT NOT NULL,
    parent_id TEXT,
    library_version TEXT NOT NULL,
    checkpoint_type TEXT NOT NULL,
    checkpoint BYTEA NOT NULL,
    metadata_type TEXT NOT NULL,
    metadata BYTEA NOT NULL,
    PRIMARY KEY(exploration_id,thread_id,namespace,checkpoint_id)
);
CREATE TABLE IF NOT EXISTS agent_checkpoint_writes (
    exploration_id BIGINT NOT NULL REFERENCES explorations(id) ON DELETE CASCADE,
    thread_id TEXT NOT NULL,
    namespace TEXT NOT NULL,
    checkpoint_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    write_index INTEGER NOT NULL,
    task_path TEXT NOT NULL DEFAULT '',
    channel TEXT NOT NULL,
    value_type TEXT NOT NULL,
    value BYTEA NOT NULL,
    PRIMARY KEY(exploration_id,thread_id,namespace,checkpoint_id,task_id,write_index)
);

CREATE TABLE IF NOT EXISTS exploration_edges (
    exploration_id BIGINT NOT NULL REFERENCES explorations(id) ON DELETE CASCADE,
    src_id         BIGINT NOT NULL REFERENCES exploration_nodes(id) ON DELETE CASCADE,
    dst_id         BIGINT NOT NULL REFERENCES exploration_nodes(id) ON DELETE CASCADE,
    rel            TEXT NOT NULL,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (exploration_id, src_id, rel, dst_id),
    CONSTRAINT ck_edge_noself CHECK (src_id <> dst_id),
    CONSTRAINT ck_edge_rel CHECK (rel IN ('spawns','derived_from','yields','proves','covers','chains_to'))
);
CREATE INDEX IF NOT EXISTS idx_expedges_src ON exploration_edges(src_id, rel);
CREATE INDEX IF NOT EXISTS idx_expedges_dst ON exploration_edges(dst_id, rel);
-- Exploitation Graph: chains_to = a finding that a later exploit branch builds on (widen existing DBs).
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='exploration_edges'::regclass AND conname='ck_edge_rel'
               AND pg_get_constraintdef(oid) NOT LIKE '%chains_to%') THEN
        ALTER TABLE exploration_edges DROP CONSTRAINT ck_edge_rel;
        ALTER TABLE exploration_edges ADD CONSTRAINT ck_edge_rel
            CHECK (rel IN ('spawns','derived_from','yields','proves','covers','chains_to'));
    END IF;
END $$;

-- Legacy derived_from edges were written Intent -> Fact. Normalize only pairs
-- whose kinds AND task membership establish Fact -> Intent unambiguously.
-- Keep other kinds/cross-task anomalies untouched. Preserve the original timestamp;
-- an already-correct edge wins. One atomic statement, safe on repeated bootstraps.
DO $$
BEGIN
    LOCK TABLE exploration_edges IN SHARE ROW EXCLUSIVE MODE;
    WITH reversed AS (
        DELETE FROM exploration_edges e
        USING exploration_nodes src, exploration_nodes dst
        WHERE e.rel='derived_from'
          AND src.id=e.src_id AND src.kind='intent'
          AND dst.id=e.dst_id AND dst.kind='fact'
          AND src.exploration_id=e.exploration_id
          AND dst.exploration_id=e.exploration_id
        RETURNING e.exploration_id, e.dst_id, e.src_id, e.created_at
    )
    INSERT INTO exploration_edges(exploration_id, src_id, dst_id, rel, created_at)
    SELECT exploration_id, dst_id, src_id, 'derived_from', created_at FROM reversed
    ON CONFLICT DO NOTHING;
END $$;

-- Shared multi-round planner todolist (kept per exploration, survives wakes).
CREATE TABLE IF NOT EXISTS planner_todos (
    exploration_id BIGINT NOT NULL REFERENCES explorations(id) ON DELETE CASCADE,
    idx            INT    NOT NULL,
    content        TEXT   NOT NULL,
    status         TEXT   NOT NULL DEFAULT 'pending'
                     CHECK (status IN ('pending','in_progress','completed')),
    PRIMARY KEY (exploration_id, idx)
);

-- Per-step activity log (process trace): lets later workers reuse others' in-process
-- observations via search (the "process-level information exchange" idea).
CREATE TABLE IF NOT EXISTS activity (
    id             BIGSERIAL PRIMARY KEY,
    exploration_id BIGINT NOT NULL REFERENCES explorations(id) ON DELETE CASCADE,
    node_id        BIGINT,                 -- owning intent (NULL for planner)
    worker         TEXT,
    kind           TEXT,                   -- round | text | tool_use | result
    summary        TEXT,
    detail         TEXT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_activity_node ON activity(exploration_id, node_id);

-- Operator-facing agent history, separate from cross-agent activity/trace tools.
CREATE TABLE IF NOT EXISTS agent_sessions (
    id BIGSERIAL PRIMARY KEY,
    exploration_id BIGINT NOT NULL REFERENCES explorations(id) ON DELETE CASCADE,
    agent TEXT NOT NULL CHECK (agent IN ('goals','planner','worker','reporter','retester')),
    node_id BIGINT REFERENCES exploration_nodes(id) ON DELETE SET NULL,
    phase TEXT NOT NULL DEFAULT 'run',
    state TEXT NOT NULL DEFAULT 'running' CHECK (state IN ('running','completed','interrupted','error')),
    log_complete BOOLEAN NOT NULL DEFAULT true,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    ended_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_agent_sessions_task ON agent_sessions(exploration_id,node_id,id);
ALTER TABLE agent_sessions DROP CONSTRAINT IF EXISTS agent_sessions_agent_check;
ALTER TABLE agent_sessions ADD CONSTRAINT agent_sessions_agent_check
    CHECK (agent IN ('goals','planner','worker','reporter','retester','custom','mainagent'));
CREATE TABLE IF NOT EXISTS agent_events (
    id BIGSERIAL PRIMARY KEY,
    session_id BIGINT NOT NULL REFERENCES agent_sessions(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('session_start','session_end','model_request','model_response',
                                     'model_error','tool_start','tool_end','tool_error')),
    run_id TEXT NOT NULL,
    parent_run_id TEXT,
    name TEXT,
    data JSONB NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE(session_id,kind,run_id)
);
CREATE INDEX IF NOT EXISTS idx_agent_events_session ON agent_events(session_id,id);

-- The ScopeWeaver-era asset graph (companies/assets/anchors/task_scope/asset blocks) was replaced
-- by Web ASM below: scope lives on asm_targets, surface on asm_exposures. Drop it on upgrade.
DROP TABLE IF EXISTS exploration_anchors, task_scope, asset_edges, assets, company_scope, companies,
    asset_block_rules CASCADE;

-- =====================================================================
-- WEB ATTACK SURFACE MANAGEMENT (ASM) — "what the web app exposes"
-- A target owns its scope; each scan is a snapshot; exposures are the scored
-- surface a campaign (exploration) works through; drifts diff two snapshots.
-- =====================================================================
CREATE TABLE IF NOT EXISTS asm_targets (
    id          BIGSERIAL PRIMARY KEY,
    name        TEXT NOT NULL,
    base_url    TEXT NOT NULL UNIQUE,                 -- canonical origin
    scope_rules JSONB NOT NULL DEFAULT '[]',          -- [{kind,value}] in ScopeRule format
    profile     TEXT NOT NULL DEFAULT 'quick-web-surface',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE explorations ADD COLUMN IF NOT EXISTS asm_target_id BIGINT REFERENCES asm_targets(id) ON DELETE SET NULL;

CREATE TABLE IF NOT EXISTS asm_snapshots (
    id             BIGSERIAL PRIMARY KEY,
    target_id      BIGINT NOT NULL REFERENCES asm_targets(id) ON DELETE CASCADE,
    exploration_id BIGINT REFERENCES explorations(id) ON DELETE SET NULL,  -- NULL = manual scan
    profile        TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'running' CHECK (status IN ('running','completed','partial','failed')),
    surface        JSONB NOT NULL DEFAULT '[]',       -- [{identifier,method,...}] seen by this scan, for drift
    error          TEXT,
    started_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at    TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_asm_snapshots_target ON asm_snapshots(target_id, id DESC);

CREATE TABLE IF NOT EXISTS asm_exposures (
    id             BIGSERIAL PRIMARY KEY,
    target_id      BIGINT NOT NULL REFERENCES asm_targets(id) ON DELETE CASCADE,
    exploration_id BIGINT REFERENCES explorations(id) ON DELETE CASCADE,  -- NULL = manual scan inventory
    snapshot_id    BIGINT REFERENCES asm_snapshots(id) ON DELETE SET NULL, -- scan that first saw it
    identifier     TEXT NOT NULL,                     -- normalized URL (see asm/scoring.py)
    method         TEXT NOT NULL DEFAULT 'GET',
    asset_type     TEXT NOT NULL CHECK (asset_type IN
                       ('endpoint','api_route','js_route','api_doc','exposed_file','auth_surface','static_asset')),
    params         JSONB NOT NULL DEFAULT '[]',
    tech_stack     JSONB NOT NULL DEFAULT '[]',
    auth_required  BOOLEAN,                           -- NULL = unknown
    exposure_score INT NOT NULL DEFAULT 0 CHECK (exposure_score BETWEEN 0 AND 100),
    risk_factors   JSONB NOT NULL DEFAULT '[]',
    source         TEXT NOT NULL CHECK (source IN ('asm_prescan','agent_runtime')),
    test_status    TEXT NOT NULL DEFAULT 'untested' CHECK (test_status IN
                       ('untested','queued','testing','tested','exploited','ignored')),
    findings_count INT NOT NULL DEFAULT 0 CHECK (findings_count >= 0),
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_asm_exposure UNIQUE NULLS NOT DISTINCT (target_id, exploration_id, identifier, method)
);
-- Orchestrator read path: a campaign's untested surface, highest risk first.
CREATE INDEX IF NOT EXISTS idx_asm_exposures_queue ON asm_exposures(exploration_id, test_status, exposure_score DESC);
CREATE INDEX IF NOT EXISTS idx_asm_exposures_target ON asm_exposures(target_id, exposure_score DESC);

CREATE TABLE IF NOT EXISTS asm_drifts (
    id                   BIGSERIAL PRIMARY KEY,
    target_id            BIGINT NOT NULL REFERENCES asm_targets(id) ON DELETE CASCADE,
    snapshot_id          BIGINT NOT NULL REFERENCES asm_snapshots(id) ON DELETE CASCADE,
    previous_snapshot_id BIGINT REFERENCES asm_snapshots(id) ON DELETE SET NULL,
    identifier           TEXT NOT NULL,
    method               TEXT NOT NULL,
    change               TEXT NOT NULL CHECK (change IN ('added','removed','changed')),
    detail               JSONB NOT NULL DEFAULT '{}',
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (snapshot_id, identifier, method)
);
CREATE INDEX IF NOT EXISTS idx_asm_drifts_target ON asm_drifts(target_id, snapshot_id DESC);

-- Recon V2: passive header findings and unconfirmed scanner candidates on each exposure.
ALTER TABLE asm_exposures ADD COLUMN IF NOT EXISTS hygiene JSONB NOT NULL DEFAULT '[]';  -- factor names (asm/headers.py)
ALTER TABLE asm_exposures ADD COLUMN IF NOT EXISTS signals JSONB NOT NULL DEFAULT '[]';  -- [{tool,id,name,severity,matched_url}]
-- Periodic scans: NULL interval = off; the API scheduler claims rows whose next_scan_at is due.
ALTER TABLE asm_targets ADD COLUMN IF NOT EXISTS scan_interval_minutes INT
    CHECK (scan_interval_minutes IS NULL OR scan_interval_minutes BETWEEN 30 AND 10080);
ALTER TABLE asm_targets ADD COLUMN IF NOT EXISTS next_scan_at TIMESTAMPTZ;
CREATE INDEX IF NOT EXISTS idx_asm_targets_due ON asm_targets(next_scan_at) WHERE scan_interval_minutes IS NOT NULL;

-- Links an Exploitation Graph node (intent or finding) to the exposure it works on.
ALTER TABLE exploration_nodes ADD COLUMN IF NOT EXISTS exposure_id BIGINT REFERENCES asm_exposures(id) ON DELETE SET NULL;

-- A campaign's progress on an exposure is mirrored onto the target's manual-scan row (same
-- identifier/method), so the Attack Surface inventory shows what campaigns did with it. Same rules
-- as set_exposure_status: progress never overwrites exploited/ignored; untested only undoes queued/testing.
CREATE OR REPLACE FUNCTION dream_asm_mirror_status() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    UPDATE asm_exposures m SET
        test_status = CASE
            WHEN NEW.test_status = 'exploited' THEN 'exploited'
            WHEN m.test_status IN ('exploited','ignored') THEN m.test_status
            WHEN NEW.test_status IN ('queued','testing','tested') THEN NEW.test_status
            WHEN NEW.test_status = 'untested' AND m.test_status IN ('queued','testing') THEN 'untested'
            ELSE m.test_status END,
        findings_count = m.findings_count + GREATEST(NEW.findings_count - OLD.findings_count, 0),
        updated_at = now()
    WHERE m.target_id = NEW.target_id AND m.exploration_id IS NULL
      AND m.identifier = NEW.identifier AND m.method = NEW.method;
    RETURN NULL;
END $$;
DROP TRIGGER IF EXISTS dream_asm_mirror ON asm_exposures;
CREATE TRIGGER dream_asm_mirror AFTER UPDATE OF test_status, findings_count ON asm_exposures FOR EACH ROW
    WHEN (NEW.exploration_id IS NOT NULL AND (NEW.test_status IS DISTINCT FROM OLD.test_status
          OR NEW.findings_count <> OLD.findings_count))
    EXECUTE FUNCTION dream_asm_mirror_status();
CREATE INDEX IF NOT EXISTS idx_expnodes_exposure ON exploration_nodes(exposure_id) WHERE exposure_id IS NOT NULL;

-- Manual Reporter/Retester jobs. A running job is never automatically replayed.
CREATE TABLE IF NOT EXISTS operation_jobs (
    id BIGSERIAL PRIMARY KEY,
    exploration_id BIGINT NOT NULL REFERENCES explorations(id) ON DELETE CASCADE,
    finding_id BIGINT REFERENCES exploration_nodes(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK(kind IN ('report','report_task','retest')),
    state TEXT NOT NULL DEFAULT 'queued' CHECK(state IN ('queued','running','completed','failed','interrupted','cancelled')),
    notes TEXT NOT NULL DEFAULT '',
    request_key TEXT,
    owner_token UUID,
    cancel_requested BOOLEAN NOT NULL DEFAULT false,
    session_low_id BIGINT,
    session_ids BIGINT[] NOT NULL DEFAULT '{}',
    result JSONB NOT NULL DEFAULT '{}',
    error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    UNIQUE(exploration_id,request_key)
);
CREATE INDEX IF NOT EXISTS idx_operation_jobs_queue ON operation_jobs(state,id);
CREATE TABLE IF NOT EXISTS execution_limits (
    singleton BOOLEAN PRIMARY KEY DEFAULT true CHECK(singleton),
    tasks INTEGER NOT NULL CHECK(tasks BETWEEN 1 AND 32),
    operations INTEGER NOT NULL CHECK(operations BETWEEN 1 AND 16)
);
ALTER TABLE agent_sessions ADD COLUMN IF NOT EXISTS operation_job_id BIGINT REFERENCES operation_jobs(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS idx_agent_sessions_operation ON agent_sessions(operation_job_id,id) WHERE operation_job_id IS NOT NULL;

-- =====================================================================
-- EVIDENCE — traced request/response pairs that back facts/findings.
-- A lightweight stand-in for a recording MITM proxy: domain tools
-- record what they sent/received so a finding is verifiable, not just asserted.
-- =====================================================================
CREATE TABLE IF NOT EXISTS evidence (
    id             BIGSERIAL PRIMARY KEY,
    exploration_id BIGINT NOT NULL REFERENCES explorations(id) ON DELETE CASCADE,
    node_id        BIGINT,                 -- the fact/finding/intent it supports (nullable)
    method         TEXT,
    url            TEXT,
    status         INT,
    request        JSONB NOT NULL DEFAULT '{}',
    response       JSONB NOT NULL DEFAULT '{}',
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_evidence_node ON evidence(exploration_id, node_id);

-- Immutable full body bytes, deduplicated across captures. JSON retains a readable
-- preview; existing evidence IDs and all legacy request/response JSON stay valid.
CREATE TABLE IF NOT EXISTS traffic_bodies (
    sha256 TEXT PRIMARY KEY CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    content BYTEA NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE evidence ADD COLUMN IF NOT EXISTS request_body_sha TEXT REFERENCES traffic_bodies(sha256);
ALTER TABLE evidence ADD COLUMN IF NOT EXISTS response_body_sha TEXT REFERENCES traffic_bodies(sha256);
ALTER TABLE evidence ADD COLUMN IF NOT EXISTS request_bytes BIGINT;
ALTER TABLE evidence ADD COLUMN IF NOT EXISTS response_bytes BIGINT;
ALTER TABLE evidence ADD COLUMN IF NOT EXISTS host TEXT;
ALTER TABLE evidence ADD COLUMN IF NOT EXISTS port INT;
ALTER TABLE evidence ADD COLUMN IF NOT EXISTS search_text TEXT;
CREATE INDEX IF NOT EXISTS idx_evidence_host_page ON evidence(host,port,id);
CREATE INDEX IF NOT EXISTS idx_evidence_task_page ON evidence(exploration_id,id);
CREATE INDEX IF NOT EXISTS idx_evidence_request_body ON evidence(request_body_sha) WHERE request_body_sha IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_evidence_response_body ON evidence(response_body_sha) WHERE response_body_sha IS NOT NULL;
-- Legacy host metadata is derived once. No extension/superuser dependency.
UPDATE evidence SET host=lower(CASE WHEN url ~ '^https?://\['
    THEN substring(url FROM '^https?://\[([^]]+)\]') ELSE substring(url FROM '^https?://([^/:?#]+)') END),
    port=COALESCE(substring(url FROM '^https?://(?:\[[^]]+\]|[^/:?#]+):([0-9]{1,5})(?:/|$|\?)')::int,
                  CASE WHEN url LIKE 'https://%' THEN 443 ELSE 80 END)
WHERE host IS NULL AND url ~ '^https?://';

-- Explicit, ordered finding evidence, independent of mutable/disposable source logs.
ALTER TABLE exploration_nodes ADD COLUMN IF NOT EXISTS evidence_version BIGINT NOT NULL DEFAULT 0 CHECK (evidence_version >= 0);
-- NULL: historical report, version unknown. -1: save omitted a version while
-- bindings existed. Neither is silently certified as based on current evidence.
ALTER TABLE exploration_nodes ADD COLUMN IF NOT EXISTS report_evidence_version BIGINT CHECK (report_evidence_version >= -1);
CREATE TABLE IF NOT EXISTS finding_evidence_snapshots (
    id TEXT PRIMARY KEY,
    exploration_id BIGINT NOT NULL REFERENCES explorations(id) ON DELETE CASCADE,
    source_kind TEXT NOT NULL CHECK (source_kind IN ('traffic','activity')),
    source_id BIGINT NOT NULL CHECK (source_id > 0),
    content JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS finding_evidence_bindings (
    id BIGSERIAL PRIMARY KEY,
    finding_id BIGINT NOT NULL REFERENCES exploration_nodes(id) ON DELETE CASCADE,
    snapshot_id TEXT NOT NULL REFERENCES finding_evidence_snapshots(id),
    role TEXT NOT NULL CHECK (role IN ('baseline','proof','verification','supporting')),
    note TEXT NOT NULL DEFAULT '',
    position INT NOT NULL CHECK (position >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (finding_id, snapshot_id)
);
CREATE INDEX IF NOT EXISTS idx_finding_evidence_order ON finding_evidence_bindings(finding_id, position, id);
-- Snapshots pin full bytes even after a user removes the original traffic rows.
CREATE TABLE IF NOT EXISTS finding_evidence_bodies (
    snapshot_id TEXT NOT NULL REFERENCES finding_evidence_snapshots(id) ON DELETE CASCADE,
    sha256 TEXT NOT NULL REFERENCES traffic_bodies(sha256),
    PRIMARY KEY(snapshot_id,sha256)
);
CREATE INDEX IF NOT EXISTS idx_finding_evidence_body ON finding_evidence_bodies(sha256);

-- =====================================================================
-- RETESTS — re-verification of a finding (fixed / still reproducible / unsure).
-- =====================================================================
CREATE TABLE IF NOT EXISTS finding_retests (
    id          BIGSERIAL PRIMARY KEY,
    finding_id  BIGINT NOT NULL REFERENCES exploration_nodes(id) ON DELETE CASCADE,
    conclusion  TEXT NOT NULL CHECK (conclusion IN ('reproducible','fixed','cannot_confirm')),
    detail      TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_retests_finding ON finding_retests(finding_id);
ALTER TABLE finding_retests ADD COLUMN IF NOT EXISTS session_id BIGINT REFERENCES agent_sessions(id) ON DELETE SET NULL;
ALTER TABLE finding_retests ADD COLUMN IF NOT EXISTS verification JSONB NOT NULL DEFAULT '{}';
ALTER TABLE finding_retests ADD COLUMN IF NOT EXISTS finalized BOOLEAN NOT NULL DEFAULT true;
CREATE UNIQUE INDEX IF NOT EXISTS uq_retests_session ON finding_retests(session_id) WHERE session_id IS NOT NULL;

-- Agent configuration is global; execution/history remain task scoped.
CREATE TABLE IF NOT EXISTS registry_seed_flags (key TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS registry_profiles (
    key TEXT PRIMARY KEY, name TEXT NOT NULL, model TEXT NOT NULL,
    base_url TEXT NOT NULL DEFAULT '', api_key_env TEXT NOT NULL DEFAULT '',
    max_tokens INT NOT NULL DEFAULT 8192 CHECK (max_tokens>0),
    retries INT NOT NULL DEFAULT 2 CHECK (retries BETWEEN 0 AND 10),
    reasoning_effort TEXT NOT NULL DEFAULT '', enabled BOOLEAN NOT NULL DEFAULT true,
    revision BIGINT NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS registry_agents (
    key TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL CHECK (role IN ('goals','planner','worker','reporter','retester','custom')),
    builtin BOOLEAN NOT NULL DEFAULT false, enabled BOOLEAN NOT NULL DEFAULT true,
    profile_key TEXT REFERENCES registry_profiles(key),
    max_turns INT NOT NULL DEFAULT 0 CHECK (max_turns BETWEEN 0 AND 1000),
    run_seconds INT NOT NULL DEFAULT 0 CHECK (run_seconds BETWEEN 0 AND 86400),
    max_parallel INT NOT NULL DEFAULT 1 CHECK (max_parallel BETWEEN 1 AND 20)
);
ALTER TABLE registry_agents DROP CONSTRAINT IF EXISTS registry_agents_role_check;
ALTER TABLE registry_agents ADD CONSTRAINT registry_agents_role_check
    CHECK (role IN ('goals','planner','worker','reporter','retester','custom','mainagent'));
-- Zero disables an optional run/step limit. Preserve all existing configured values.
ALTER TABLE registry_agents ALTER COLUMN max_turns SET DEFAULT 0;
ALTER TABLE registry_agents ALTER COLUMN run_seconds SET DEFAULT 0;
ALTER TABLE registry_agents DROP CONSTRAINT IF EXISTS registry_agents_max_turns_check;
ALTER TABLE registry_agents ADD CONSTRAINT registry_agents_max_turns_check CHECK (max_turns BETWEEN 0 AND 1000);
ALTER TABLE registry_agents DROP CONSTRAINT IF EXISTS registry_agents_run_seconds_check;
ALTER TABLE registry_agents ADD CONSTRAINT registry_agents_run_seconds_check CHECK (run_seconds BETWEEN 0 AND 86400);
CREATE TABLE IF NOT EXISTS registry_prompts (
    agent_key TEXT NOT NULL REFERENCES registry_agents(key) ON DELETE CASCADE,
    revision INT NOT NULL, body TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (agent_key,revision)
);
CREATE TABLE IF NOT EXISTS registry_tools (
    name TEXT PRIMARY KEY, description TEXT NOT NULL, input_schema JSONB NOT NULL,
    roles TEXT[] NOT NULL, enabled BOOLEAN NOT NULL DEFAULT true
);
CREATE TABLE IF NOT EXISTS registry_agent_tools (
    agent_key TEXT REFERENCES registry_agents(key) ON DELETE CASCADE,
    tool_name TEXT REFERENCES registry_tools(name) ON DELETE CASCADE,
    PRIMARY KEY(agent_key,tool_name)
);
CREATE TABLE IF NOT EXISTS registry_tool_defaults (
    agent_key TEXT PRIMARY KEY REFERENCES registry_agents(key) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS registry_agent_skills (
    agent_key TEXT REFERENCES registry_agents(key) ON DELETE CASCADE,
    skill_name TEXT NOT NULL, PRIMARY KEY(agent_key,skill_name)
);
-- CUSTOM TOOLS — operator-defined tools in ONE table (Weaver parity: a single `tools`
-- concept with a `kind`). kind='shell' is a non-callable CLI hint appended to run_command's
-- description at assembly (flags/paths live in the matching skill); command/script/http are
-- callable, authored in the System UI and bound per agent, each run through an existing safety
-- gate (Guard for command/script, scope-checked http_request for http). Never model-authored.
CREATE TABLE IF NOT EXISTS registry_custom_tools (
    key TEXT PRIMARY KEY, description TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('shell','command','script','http')),
    exec JSONB NOT NULL DEFAULT '{}', input_schema JSONB NOT NULL DEFAULT '{}',
    enabled BOOLEAN NOT NULL DEFAULT true
);
CREATE TABLE IF NOT EXISTS registry_agent_custom_tools (
    agent_key TEXT REFERENCES registry_agents(key) ON DELETE CASCADE,
    tool_key TEXT REFERENCES registry_custom_tools(key) ON DELETE CASCADE,
    PRIMARY KEY(agent_key,tool_key)
);
-- Installs created before shell + custom tools were unified had a kind check without 'shell';
-- widen it in place (CREATE TABLE IF NOT EXISTS won't touch an existing table's constraint).
ALTER TABLE registry_custom_tools DROP CONSTRAINT IF EXISTS registry_custom_tools_kind_check;
ALTER TABLE registry_custom_tools ADD CONSTRAINT registry_custom_tools_kind_check
    CHECK (kind IN ('shell','command','script','http'));
-- Fold the old separate shell-hint tables into registry_custom_tools (kind='shell'), carry
-- their per-agent bindings over, then drop them. Idempotent: gone after the first startup.
DO $$
BEGIN
    IF to_regclass('public.registry_shell_hints') IS NOT NULL THEN
        INSERT INTO registry_custom_tools(key,description,kind,exec,input_schema,enabled)
            SELECT key,description,'shell','{}'::jsonb,'{}'::jsonb,enabled
            FROM registry_shell_hints ON CONFLICT (key) DO NOTHING;
        IF to_regclass('public.registry_agent_shell_hints') IS NOT NULL THEN
            INSERT INTO registry_agent_custom_tools(agent_key,tool_key)
                SELECT agent_key,hint_key FROM registry_agent_shell_hints ON CONFLICT DO NOTHING;
            DROP TABLE registry_agent_shell_hints;
        END IF;
        DROP TABLE registry_shell_hints;
    END IF;
END $$;
CREATE TABLE IF NOT EXISTS registry_mcp (
    key TEXT PRIMARY KEY, name TEXT NOT NULL,
    transport TEXT NOT NULL CHECK (transport IN ('stdio','http','sse')),
    command TEXT NOT NULL DEFAULT '', args JSONB NOT NULL DEFAULT '[]', url TEXT NOT NULL DEFAULT '',
    env_refs JSONB NOT NULL DEFAULT '{}', header_refs JSONB NOT NULL DEFAULT '{}',
    enabled BOOLEAN NOT NULL DEFAULT true, timeout_seconds INT NOT NULL DEFAULT 30 CHECK (timeout_seconds BETWEEN 1 AND 300),
    tools JSONB NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS registry_agent_mcp (
    agent_key TEXT REFERENCES registry_agents(key) ON DELETE CASCADE,
    server_key TEXT REFERENCES registry_mcp(key) ON DELETE CASCADE,
    PRIMARY KEY(agent_key,server_key)
);
CREATE TABLE IF NOT EXISTS registry_triggers (
    id BIGSERIAL PRIMARY KEY, agent_key TEXT NOT NULL REFERENCES registry_agents(key) ON DELETE CASCADE,
    event TEXT NOT NULL CHECK (event IN ('finding.created','task.completed','task.timeout','task.created','tool.called','interval')),
    enabled BOOLEAN NOT NULL DEFAULT true, message TEXT NOT NULL,
    filters JSONB NOT NULL DEFAULT '{}', interval_seconds INT CHECK (interval_seconds>=10),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS registry_events (
    id BIGSERIAL PRIMARY KEY, event TEXT NOT NULL, event_key TEXT NOT NULL UNIQUE,
    exploration_id BIGINT NOT NULL REFERENCES explorations(id) ON DELETE CASCADE,
    data JSONB NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_registry_event_type ON registry_events(event,created_at,id);
CREATE TABLE IF NOT EXISTS registry_conversations (
    id UUID PRIMARY KEY, agent_key TEXT NOT NULL REFERENCES registry_agents(key),
    exploration_id BIGINT NOT NULL REFERENCES explorations(id) ON DELETE CASCADE,
    profile_key TEXT REFERENCES registry_profiles(key),
    title TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'idle',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS registry_jobs (
    id BIGSERIAL PRIMARY KEY, trigger_id BIGINT NOT NULL REFERENCES registry_triggers(id) ON DELETE CASCADE,
    event_id BIGINT NOT NULL REFERENCES registry_events(id) ON DELETE CASCADE,
    state TEXT NOT NULL DEFAULT 'queued' CHECK (state IN ('queued','running','completed','failed','interrupted')),
    owner_token UUID, conversation_id UUID REFERENCES registry_conversations(id) ON DELETE SET NULL,
    error TEXT, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), finished_at TIMESTAMPTZ,
    UNIQUE(trigger_id,event_id)
);
CREATE INDEX IF NOT EXISTS idx_registry_pending_jobs ON registry_jobs(state,id);
ALTER TABLE explorations ADD COLUMN IF NOT EXISTS conversation_only BOOLEAN NOT NULL DEFAULT false;

-- Durable source events: insert in the same transaction as the result/status.
CREATE OR REPLACE FUNCTION dream_registry_event() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE event_name TEXT; event_data JSONB; task_id BIGINT; source_key TEXT;
BEGIN
    IF TG_TABLE_NAME='exploration_nodes' THEN
        IF NEW.kind<>'finding' THEN RETURN NEW; END IF;
        event_name := 'finding.created'; task_id := NEW.exploration_id;
        source_key := 'finding:'||NEW.id;
        event_data := jsonb_build_object('finding_id',NEW.id,'severity',NEW.payload->>'severity','title',NEW.payload->>'title');
    ELSIF TG_TABLE_NAME='explorations' THEN
        IF NEW.conversation_only THEN RETURN NEW; END IF;
        task_id := NEW.id;
        IF TG_OP='INSERT' THEN event_name := 'task.created';
        ELSIF NEW.status=OLD.status THEN RETURN NEW;
        ELSIF NEW.status='achieved' THEN event_name := 'task.completed';
        ELSIF NEW.status='timeout' THEN event_name := 'task.timeout';
        ELSE RETURN NEW; END IF;
        source_key := event_name||':'||NEW.id;
        event_data := jsonb_build_object('status',NEW.status,'goal',NEW.goal);
    ELSE
        IF NEW.kind<>'tool_end' THEN RETURN NEW; END IF;
        SELECT exploration_id INTO task_id FROM agent_sessions
            WHERE id=NEW.session_id AND agent NOT IN ('custom','reporter');
        IF task_id IS NULL THEN RETURN NEW; END IF;
        event_name := 'tool.called'; source_key := 'tool:'||NEW.id;
        event_data := jsonb_build_object('tool_name',NEW.name,'event_id',NEW.id);
    END IF;
    INSERT INTO registry_events(event,event_key,exploration_id,data)
        VALUES(event_name,source_key,task_id,event_data) ON CONFLICT(event_key) DO NOTHING;
    RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS dream_finding_event ON exploration_nodes;
CREATE TRIGGER dream_finding_event AFTER INSERT ON exploration_nodes FOR EACH ROW EXECUTE FUNCTION dream_registry_event();
DROP TRIGGER IF EXISTS dream_task_event ON explorations;
CREATE TRIGGER dream_task_event AFTER INSERT OR UPDATE OF status ON explorations FOR EACH ROW EXECUTE FUNCTION dream_registry_event();
DROP TRIGGER IF EXISTS dream_tool_event ON agent_events;
CREATE TRIGGER dream_tool_event AFTER INSERT ON agent_events FOR EACH ROW EXECUTE FUNCTION dream_registry_event();

-- =====================================================================
-- SKILLS — registry_agent_skills controls visibility; code supplies seed defaults.
-- The table below records skill-invocation telemetry.
-- =====================================================================
CREATE TABLE IF NOT EXISTS skill_usage (
    id             BIGSERIAL PRIMARY KEY,
    exploration_id BIGINT REFERENCES explorations(id) ON DELETE CASCADE,
    agent_key      TEXT,
    skill_name     TEXT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_skill_usage_exp ON skill_usage(exploration_id);

-- MainAgent has its own conversation lock; it never takes the Engine task owner.
CREATE TABLE IF NOT EXISTS task_sources (
    exploration_id BIGINT NOT NULL REFERENCES explorations(id) ON DELETE CASCADE,
    source_task_id BIGINT NOT NULL REFERENCES explorations(id) ON DELETE CASCADE,
    position INT NOT NULL,
    PRIMARY KEY(exploration_id,source_task_id),
    CHECK (exploration_id<>source_task_id)
);
CREATE INDEX IF NOT EXISTS idx_task_sources_reverse ON task_sources(source_task_id);
CREATE TABLE IF NOT EXISTS task_chat_conversations (
    id BIGSERIAL PRIMARY KEY,
    exploration_id BIGINT NOT NULL REFERENCES explorations(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_task_chat_conversations ON task_chat_conversations(exploration_id,id);
CREATE TABLE IF NOT EXISTS task_chat_turns (
    id BIGSERIAL PRIMARY KEY,
    exploration_id BIGINT NOT NULL REFERENCES explorations(id) ON DELETE CASCADE,
    conversation_id BIGINT NOT NULL REFERENCES task_chat_conversations(id) ON DELETE CASCADE,
    message TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'queued' CHECK (state IN ('queued','running','completed','failed','interrupted','cancelled')),
    reply JSONB, error TEXT,
    request_key TEXT,
    token UUID,
    cancel_requested BOOLEAN NOT NULL DEFAULT false,
    session_id BIGINT REFERENCES agent_sessions(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(), started_at TIMESTAMPTZ, ended_at TIMESTAMPTZ,
    UNIQUE(exploration_id,request_key)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_task_chat_active ON task_chat_turns(exploration_id) WHERE state IN ('queued','running');
CREATE INDEX IF NOT EXISTS idx_task_chat_history ON task_chat_turns(conversation_id,id);
CREATE TABLE IF NOT EXISTS task_directives (
    id BIGSERIAL PRIMARY KEY,
    exploration_id BIGINT NOT NULL REFERENCES explorations(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('hint','changed','constraints','steer','kill')),
    node_id BIGINT REFERENCES exploration_nodes(id) ON DELETE SET NULL,
    payload JSONB NOT NULL,
    resume_requested BOOLEAN NOT NULL DEFAULT false,
    state TEXT NOT NULL DEFAULT 'pending' CHECK (state IN ('pending','applied','rejected')),
    result TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(), applied_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_task_directives_pending ON task_directives(exploration_id,id) WHERE state='pending';
CREATE INDEX IF NOT EXISTS idx_task_directives_worker ON task_directives(exploration_id,node_id,id)
    WHERE kind IN ('steer','kill') AND state IN ('pending','applied');

-- Durable UI outbox. Assign the transaction ID BEFORE the sequence ID. Readers
-- expose only transactions older than snapshot xmin: reconnect cursors cannot
-- skip a lower event ID belonging to a slower, still-uncommitted writer.
CREATE SEQUENCE IF NOT EXISTS task_event_sequence;
CREATE TABLE IF NOT EXISTS task_events (
    id BIGINT PRIMARY KEY,
    transaction_id BIGINT NOT NULL,
    exploration_id BIGINT REFERENCES explorations(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    data JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS idx_task_events_task ON task_events(exploration_id,id);
CREATE OR REPLACE FUNCTION dream_ui_event() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE r jsonb; tid bigint; payload jsonb; xid bigint; sid bigint;
BEGIN
    IF TG_OP='DELETE' THEN r:=to_jsonb(OLD); ELSE r:=to_jsonb(NEW); END IF;
    payload:=jsonb_build_object('operation',lower(TG_OP),'table',TG_TABLE_NAME);
    IF TG_TABLE_NAME='explorations' THEN
        tid:=(r->>'id')::bigint;
        payload:=payload||jsonb_build_object('id',r->>'id','status',r->>'status');
    ELSIF TG_TABLE_NAME='exploration_nodes' THEN
        tid:=(r->>'exploration_id')::bigint;
        payload:=payload||jsonb_build_object('id',r->>'id','kind',r->>'kind','state',r->>'state',
            'label',left(COALESCE(r->'payload'->>'title',r->'payload'->>'summary',r->'payload'->>'text',''),500));
    ELSIF TG_TABLE_NAME='agent_events' THEN
        SELECT exploration_id,node_id INTO tid,sid FROM agent_sessions WHERE id=(r->>'session_id')::bigint;
        payload:=payload||jsonb_build_object('id',r->>'id','session_id',r->>'session_id','node_id',sid::text,
            'kind',r->>'kind','name',r->>'name','run_id',r->>'run_id');
    ELSIF TG_TABLE_NAME='finding_retests' THEN
        SELECT exploration_id INTO tid FROM exploration_nodes WHERE id=(r->>'finding_id')::bigint;
        payload:=payload||jsonb_build_object('id',r->>'id','finding_id',r->>'finding_id','conclusion',r->>'conclusion','finalized',r->'finalized');
    ELSIF TG_TABLE_NAME='exploration_edges' THEN
        tid:=(r->>'exploration_id')::bigint;
        payload:=payload||jsonb_build_object('src',r->>'src_id','dst',r->>'dst_id','rel',r->>'rel');
    ELSE
        tid:=(r->>'exploration_id')::bigint;
        payload:=payload||jsonb_build_object('id',COALESCE(r->>'id',r->>'exploration_id'),'node_id',r->>'node_id',
            'state',r->>'state','control_action',r->>'control_action','owner',r->>'owner','kind',r->>'kind');
        payload:=payload||jsonb_build_object('agent',r->>'agent','phase',r->>'phase','finding_id',r->>'finding_id','conversation_id',r->>'conversation_id','session_id',r->>'session_id');
    END IF;
    IF tid IS NOT NULL AND NOT EXISTS(SELECT 1 FROM explorations WHERE id=tid) THEN tid:=NULL; END IF;
    xid:=txid_current();
    INSERT INTO task_events(id,transaction_id,exploration_id,kind,data)
    VALUES(nextval('task_event_sequence'),xid,tid,TG_TABLE_NAME||'.'||lower(TG_OP),payload);
    RETURN NULL;
END $$;
DO $$ DECLARE name text;
BEGIN
    FOREACH name IN ARRAY ARRAY['explorations','exploration_nodes','exploration_edges',
        'task_executions','agent_sessions','agent_events','evidence','activity',
        'task_chat_conversations','task_chat_turns','task_directives',
        'finding_retests','operation_jobs'] LOOP
        EXECUTE format('DROP TRIGGER IF EXISTS dream_ui_outbox ON %I',name);
        EXECUTE format('CREATE TRIGGER dream_ui_outbox AFTER INSERT OR UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION dream_ui_event()',name);
    END LOOP;
END $$;

CREATE TABLE IF NOT EXISTS intercept_rules (
    id BIGSERIAL PRIMARY KEY,
    name TEXT NOT NULL,
    enabled BOOLEAN NOT NULL DEFAULT true,
    priority INTEGER NOT NULL DEFAULT 0,
    match_target TEXT NOT NULL CHECK (match_target IN ('tool_name', 'tool_input')),
    match_type TEXT NOT NULL CHECK (match_type IN ('string', 'regex')),
    pattern TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('allow', 'deny', 'ask')),
    message TEXT NOT NULL DEFAULT '',
    timeout_enabled BOOLEAN NOT NULL DEFAULT true,
    timeout_seconds INTEGER NOT NULL DEFAULT 60 CHECK (timeout_seconds BETWEEN 1 AND 86400),
    timeout_action TEXT NOT NULL DEFAULT 'deny' CHECK (timeout_action IN ('allow', 'deny'))
);

CREATE INDEX IF NOT EXISTS intercept_rules_enabled_order
    ON intercept_rules (priority DESC, id) WHERE enabled;

CREATE TABLE IF NOT EXISTS intercept_approvals (
    id BIGSERIAL PRIMARY KEY,
    rule_id BIGINT REFERENCES intercept_rules(id) ON DELETE SET NULL,
    rule_name TEXT NOT NULL,
    task_id BIGINT REFERENCES explorations(id) ON DELETE SET NULL,
    agent TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    tool_input TEXT NOT NULL,
    message TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'allowed', 'denied', 'timeout', 'cancelled')),
    effective_action TEXT CHECK (effective_action IN ('allow', 'deny')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_at TIMESTAMPTZ,
    deadline TIMESTAMPTZ,
    live_until TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS intercept_approvals_pending
    ON intercept_approvals (live_until, id) WHERE status = 'pending';

ALTER TABLE intercept_approvals ADD COLUMN IF NOT EXISTS tool_result TEXT;
ALTER TABLE intercept_approvals ADD COLUMN IF NOT EXISTS tool_result_status TEXT;
ALTER TABLE intercept_approvals ADD COLUMN IF NOT EXISTS rule_snapshot JSONB;

CREATE TABLE IF NOT EXISTS system_governance (
    singleton BOOLEAN PRIMARY KEY DEFAULT true CHECK (singleton),
    intercept_tools TEXT[],
    notifications_enabled BOOLEAN NOT NULL DEFAULT true
);

CREATE TABLE IF NOT EXISTS notification_deliveries (
    id BIGINT PRIMARY KEY REFERENCES registry_events(id) ON DELETE CASCADE,
    delivered_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE OR REPLACE FUNCTION dream_deliver_in_app() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.event IN ('finding.created', 'task.completed', 'task.timeout')
       AND COALESCE((SELECT notifications_enabled FROM system_governance WHERE singleton), true)
    THEN
        INSERT INTO notification_deliveries(id) VALUES(NEW.id) ON CONFLICT DO NOTHING;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS dream_in_app_delivery ON registry_events;
CREATE TRIGGER dream_in_app_delivery AFTER INSERT ON registry_events
    FOR EACH ROW EXECUTE FUNCTION dream_deliver_in_app();
