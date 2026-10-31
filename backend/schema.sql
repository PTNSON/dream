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
                  -- findings/facts for N rounds while idle) with goals unmet.
                  CHECK (status IN ('open','achieved','failed','timeout','stalled')),
    round_no    BIGINT NOT NULL DEFAULT 0,          -- planner round counter
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- existing installs: widen the status check to allow timeout/stalled.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_constraint
               WHERE conrelid='explorations'::regclass AND conname='explorations_status_check'
                 AND pg_get_constraintdef(oid) NOT LIKE '%timeout%') THEN
        ALTER TABLE explorations DROP CONSTRAINT explorations_status_check;
        ALTER TABLE explorations ADD CONSTRAINT explorations_status_check
            CHECK (status IN ('open','achieved','failed','timeout','stalled'));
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

CREATE TABLE IF NOT EXISTS exploration_edges (
    exploration_id BIGINT NOT NULL REFERENCES explorations(id) ON DELETE CASCADE,
    src_id         BIGINT NOT NULL REFERENCES exploration_nodes(id) ON DELETE CASCADE,
    dst_id         BIGINT NOT NULL REFERENCES exploration_nodes(id) ON DELETE CASCADE,
    rel            TEXT NOT NULL,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (exploration_id, src_id, rel, dst_id),
    CONSTRAINT ck_edge_noself CHECK (src_id <> dst_id),
    CONSTRAINT ck_edge_rel CHECK (rel IN ('spawns','derived_from','yields','proves','covers'))
);
CREATE INDEX IF NOT EXISTS idx_expedges_src ON exploration_edges(src_id, rel);
CREATE INDEX IF NOT EXISTS idx_expedges_dst ON exploration_edges(dst_id, rel);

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

-- =====================================================================
-- ASSET GRAPH (global, shared) — "what the target is"
-- Dedup keys are computed by code (unique indexes), not by the LLM.
-- =====================================================================
CREATE TABLE IF NOT EXISTS assets (
    id          BIGSERIAL PRIMARY KEY,
    type        TEXT NOT NULL CHECK (type IN ('root_domain','subdomain','ip','service','endpoint')),
    key         TEXT NOT NULL,              -- canonical dedup key computed by code
    payload     JSONB NOT NULL DEFAULT '{}',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_assets_type_key ON assets(type, key);

-- Parent-child hierarchy in the asset graph, computed by code:
-- root_domain -> subdomain -> service -> endpoint, and ip -> service.
CREATE TABLE IF NOT EXISTS asset_edges (
    parent_id BIGINT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    child_id  BIGINT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    rel       TEXT NOT NULL DEFAULT 'contains',
    PRIMARY KEY (parent_id, child_id),
    CONSTRAINT ck_asset_edge_noself CHECK (parent_id <> child_id)
);
CREATE INDEX IF NOT EXISTS idx_asset_edges_child ON asset_edges(child_id);

-- Bridge between the two graphs: anchors an intent/fact/finding to an asset.
CREATE TABLE IF NOT EXISTS exploration_anchors (
    node_id  BIGINT NOT NULL REFERENCES exploration_nodes(id) ON DELETE CASCADE,
    asset_id BIGINT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    PRIMARY KEY (node_id, asset_id)
);

-- Per-task authorized scope membership filters the task's targeted assets for coverage.
CREATE TABLE IF NOT EXISTS task_scope (
    exploration_id BIGINT NOT NULL REFERENCES explorations(id) ON DELETE CASCADE,
    asset_id       BIGINT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    PRIMARY KEY (exploration_id, asset_id)
);
-- Per-task typed authorization; NULL retains legacy scope interpretation.
-- Keep this outside the global mutable asset payload so tasks cannot change each other's rules.
ALTER TABLE task_scope ADD COLUMN IF NOT EXISTS scope_rules JSONB;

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

-- =====================================================================
-- SKILLS — per-agent visibility is a CODE constant (skillkit.DEFAULT_SKILL_VISIBILITY),
-- not a DB table. Only skill-invocation telemetry is persisted here.
-- =====================================================================
CREATE TABLE IF NOT EXISTS skill_usage (
    id             BIGSERIAL PRIMARY KEY,
    exploration_id BIGINT REFERENCES explorations(id) ON DELETE CASCADE,
    agent_key      TEXT,
    skill_name     TEXT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_skill_usage_exp ON skill_usage(exploration_id);
