"""Runtime configuration, all env-driven (see .env.example)."""
from __future__ import annotations

import os
import math
import pathlib
from dataclasses import dataclass

try:  # optional: load a local .env if python-dotenv is installed
    from dotenv import load_dotenv

    load_dotenv()
except Exception:  # pragma: no cover
    pass


@dataclass(frozen=True)
class Config:
    # Postgres DSN, e.g. postgresql://user:pass@127.0.0.1:5432/dream
    pg_dsn: str = os.environ.get("DREAM_PG_DSN", "postgresql://dream:dream@127.0.0.1:5432/dream")
    # LangChain init_chat_model id, e.g. "anthropic:claude-sonnet-4-5" or "openai:gpt-4.1".
    # For DeepSeek (OpenAI-compatible): "openai:deepseek-chat" + DREAM_LLM_BASE_URL/API_KEY below.
    model: str = os.environ.get("DREAM_MODEL", "anthropic:claude-sonnet-4-5")
    # Custom endpoint for the PRIMARY model (OpenAI-compatible gateways like DeepSeek).
    # Empty = use the provider's default endpoint + its standard API-key env var.
    llm_base_url: str = os.environ.get("DREAM_LLM_BASE_URL", "")
    llm_api_key: str = os.environ.get("DREAM_LLM_API_KEY", "")
    # Transient-error retries on the model (passed as max_retries to init_chat_model).
    model_retries: int = int(os.environ.get("DREAM_MODEL_RETRIES", "2"))
    # Cap output tokens PER REPLY. Bounds reasoning models so each
    # call can't emit unbounded thinking. 0 = no cap. This is the main token-bloat lever.
    max_output_tokens: int = int(os.environ.get("DREAM_MAX_OUTPUT_TOKENS", "8192"))
    # Reasoning intensity for thinking models (DeepSeek/OpenAI): "", "low", "medium", "high".
    # Empty = omit (provider default). Lower = fewer thinking tokens + less over-exploration.
    reasoning_effort: str = os.environ.get("DREAM_REASONING_EFFORT", "")

    # Number of concurrent worker agents per task (default is 3).
    workers: int = int(os.environ.get("DREAM_WORKERS", "3"))
    # Managed tasks run in separate processes; each has its own worker pool.
    max_tasks: int = int(os.environ.get('DREAM_MAX_TASKS', '1'))
    max_operations: int = int(os.environ.get('DREAM_MAX_OPERATIONS','2'))
    operation_timeout_seconds: float = float(os.environ.get('DREAM_OPERATION_TIMEOUT','900'))
    trace_agents: bool = os.environ.get("DREAM_TRACE", "0").lower() in ("1", "true", "yes")
    # Debounce window: coalesce a burst of graph changes into one planner round.
    debounce_seconds: float = float(os.environ.get("DREAM_DEBOUNCE", "0.8"))
    # Heartbeat: periodic fallback planner wake even with no edge signal.
    heartbeat_seconds: float = float(os.environ.get("DREAM_HEARTBEAT", "600"))
    # Optional per-agent step cap. Zero means unlimited.
    max_turns: int = int(os.environ.get("DREAM_MAX_TURNS", "0"))

    # Deadline + settlement (cut by WALL CLOCK, not step count).
    # Whole-task wall-clock budget in seconds (0 = unlimited). On expiry the engine stops
    # dispatching new intents and drives a final settlement round. Hard outer stop.
    deadline_seconds: float = float(os.environ.get("DREAM_DEADLINE", "0"))
    # Optional per-intent wall-clock budget (0 = unlimited).
    run_timeout_seconds: float = float(os.environ.get("DREAM_RUN_TIMEOUT", "600"))
    # Step budget for the forced settlement turn.
    settle_turns: int = int(os.environ.get("DREAM_SETTLE_TURNS", "8"))
    # Planner has no independent cutoff by default; a task deadline still bounds it.
    planner_timeout_seconds: float = float(os.environ.get("DREAM_PLANNER_TIMEOUT", "0"))
    settle_timeout_seconds: float = float(os.environ.get("DREAM_SETTLE_TIMEOUT", "60"))
    # Stagnation guard: stop after this many consecutive planner rounds with NO new
    # finding/fact (0 = disabled). Backstop against churn, fires before the deadline.
    stagnation_rounds: int = int(os.environ.get("DREAM_STAGNATION_ROUNDS", "0"))

    # Compaction: approximate token budget before the pre-model hook trims history.
    compaction_tokens: int = int(os.environ.get("DREAM_COMPACTION_TOKENS", "30000"))

    # Context-size levers. Overview: total text budget for the
    # graph_overview snapshot handed to planner/worker; long node fields are capped and
    # the whole snapshot is bounded (total text budget ≈ 48_000).
    # Full node content stays available on demand via node_detail.
    overview_text_budget: int = int(os.environ.get("DREAM_OVERVIEW_BUDGET", "48000"))
    # Universal tool-output valve: any tool result longer than this many chars is spilled
    # full to cmd-output/ with a head+pointer (head default = 30_000), so
    # no single tool can dump an unbounded payload into the agent's context.
    tool_output_chars: int = int(os.environ.get("DREAM_TOOL_OUTPUT_CHARS", "30000"))

    # Cold-graph digest (cold-digest §7). R: planner rounds a settled node must
    # stay continuously cold before it is eligible to fold. K: min connected block size to
    # fold (2 skips only degenerate singletons). max: cap on members folded per background run.
    cold_fold_rounds: int = int(os.environ.get("DREAM_COLD_ROUNDS", "2"))
    cold_fold_min: int = int(os.environ.get("DREAM_COLD_MIN", "2"))
    cold_fold_max: int = int(os.environ.get("DREAM_COLD_MAX", "40"))
    # Background compaction triggers: minor when >= N eligible-cold nodes are uncovered;
    # major when >= M active digests exist (merge fragments, reuse unchanged bodies by signature).
    cold_minor_threshold: int = int(os.environ.get("DREAM_COLD_MINOR", "20"))
    cold_major_threshold: int = int(os.environ.get("DREAM_COLD_MAJOR", "8"))

    # Evidence recording (fallback when the MITM proxy is off).
    evidence_enabled: bool = os.environ.get("DREAM_EVIDENCE", "1") not in ("0", "false", "")

    # Evidence-only report writing, separate from the testing workers.
    auto_report: bool = os.environ.get("DREAM_AUTO_REPORT", "0").lower() not in ("0", "false", "")
    report_timeout_seconds: float = float(os.environ.get("DREAM_REPORT_TIMEOUT", "180"))

    # ---- command/Bash tool (ENABLED by default; gated by the Guard) ----
    # The worker's "hands". Bash ships on; the Guard is the safety gate.
    command_enabled: bool = os.environ.get("DREAM_CMD_ENABLED", "1") not in ("0", "false", "")
    # Guard mode: "approve" (human OKs each command — default, safe), "deny" (block),
    # "allow" (run freely — ONLY in an isolated, authorized lab).
    command_mode: str = os.environ.get("DREAM_CMD_MODE", "approve")
    # Per-command wall-clock timeout (seconds).
    command_timeout: float = float(os.environ.get("DREAM_CMD_TIMEOUT", "300"))
    # Hard cap for one background command (auto-backgrounded at command_timeout).
    bg_timeout: float = float(os.environ.get("DREAM_BG_TIMEOUT", "1800"))
    # Working directory commands/files run in (artifacts confined here).
    command_workdir: str = os.environ.get("DREAM_WORKDIR", "./dream-work")

    # Optional web search tool (off by default). Needs the 'ddgs' package.
    websearch_enabled: bool = os.environ.get("DREAM_WEBSEARCH", "0") not in ("0", "false", "")

    # Directory of on-disk skills (SKILL.md + scripts). Default: <project>/skills.
    skills_dir: str = os.environ.get(
        "DREAM_SKILLS_DIR", str(pathlib.Path(__file__).resolve().parents[1] / "skills"))

    # Recording MITM proxy (captures ALL tool traffic as evidence; needs 'mitmproxy').
    # On by default; falls back to tool-layer evidence if it can't start.
    proxy_enabled: bool = os.environ.get("DREAM_PROXY", "1") not in ("0", "false", "")
    proxy_port: int = int(os.environ.get("DREAM_PROXY_PORT", "8899"))
    proxy_confdir: str = os.environ.get("DREAM_PROXY_CONFDIR", "./dream-proxy")
    proxy_upstream: str = os.environ.get("DREAM_PROXY_UPSTREAM", "")
    # Docker ships the browser runtime. Native hosts opt in after installing it.
    browser_enabled: bool = os.environ.get('DREAM_BROWSER', '0').lower() in ('1', 'true', 'yes')

    def __post_init__(self):
        if not 1 <= self.max_tasks <= 32:
            raise ValueError('DREAM_MAX_TASKS must be from 1 to 32')
        if not 1 <= self.max_operations <= 16 or not math.isfinite(self.operation_timeout_seconds) or self.operation_timeout_seconds <= 0:
            raise ValueError('operation concurrency must be 1..16 and timeout must be finite and positive')
        for name in ("deadline_seconds", "run_timeout_seconds", "planner_timeout_seconds"):
            value = getattr(self, name)
            if not math.isfinite(value) or value < 0:
                raise ValueError(f"{name} must be finite and nonnegative (0 = unlimited)")
        if not 0 <= self.max_turns <= 1000 or self.stagnation_rounds < 0:
            raise ValueError('max_turns must be 0..1000 and stagnation_rounds nonnegative')
        for name in ("settle_timeout_seconds", "bg_timeout"):
            value = getattr(self, name)
            if not math.isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be finite and greater than zero")


CONFIG = Config()
