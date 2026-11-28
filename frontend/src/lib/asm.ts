// Web Attack Surface (ASM) client types and pure helpers. IDs arrive as strings (JS-safe bigints).

export const TEST_STATUSES = ["untested", "queued", "testing", "tested", "exploited", "ignored"] as const;
export type TestStatus = (typeof TEST_STATUSES)[number];
export const ASSET_TYPES = ["endpoint", "api_route", "js_route", "api_doc", "exposed_file", "auth_surface", "static_asset"] as const;
export type AssetType = (typeof ASSET_TYPES)[number];
export const SCOPE_KINDS = ["url", "host_port", "root_domain", "subdomain", "ip", "cidr"] as const;

export type ScopeRule = { kind: string; value: string };
export type Snapshot = {
  id: string;
  target_id: string;
  exploration_id: string | null;
  profile: string;
  status: "running" | "completed" | "partial" | "failed";
  error: string | null;
  started_at: string;
  finished_at: string | null;
  surface_size: number;
  drifts: number;
};
export type Target = {
  id: string;
  name: string;
  base_url: string;
  scope_rules: ScopeRule[];
  profile: string;
  exposures?: number;
  high_risk?: number;
  campaigns?: number;
  last_snapshot?: Pick<Snapshot, "id" | "status" | "profile" | "finished_at"> | null;
  scan_interval_minutes?: number | null;
  next_scan_at?: string | null;
};
/** An unconfirmed scanner candidate (nuclei/dalfox/crlfuzz); agents verify before it becomes a finding. */
export type Signal = { tool: string; id: string; name: string; severity: string; matched_url: string };
export type Exposure = {
  id: string;
  target_id: string;
  exploration_id: string | null;
  campaign_goal: string | null;
  /** Every task that has this endpoint ("All tasks" merges them into one row). */
  task_ids: string[];
  identifier: string;
  method: string;
  asset_type: AssetType;
  params: string[];
  tech_stack: string[];
  auth_required: boolean | null;
  exposure_score: number;
  risk_factors: { factor: string; points: number }[];
  source: "asm_prescan" | "agent_runtime";
  test_status: TestStatus;
  findings_count: number;
  hygiene?: string[];
  signals?: Signal[];
};
export type ExposurePage = { exposures: Exposure[]; total: number; tech: string[]; tasks?: { id: string; goal: string }[] };
export type Summary = {
  exposed_endpoints: number;
  high_risk: number;
  exploited: number;
  findings_linked: number;
  new_drifts: number;
  high_risk_threshold: number;
};
export type Drift = { id: string; identifier: string; method: string; change: "added" | "removed" | "changed"; detail: Record<string, number> };
export type Profile = { key: string; name: string; description: string; probe_discovered: boolean; probes: number };
export type ExposureFilters = { q: string; testStatus: string; assetType: string; tech: string; taskId: string; minScore: number; hasSignal: boolean };

/** Periodic scan choices (minutes); 0 = off. Backend accepts 30..10080. */
export const SCAN_INTERVALS = [
  { value: 0, label: "No schedule" }, { value: 60, label: "Every hour" }, { value: 360, label: "Every 6 hours" },
  { value: 1440, label: "Every day" }, { value: 10080, label: "Every week" },
] as const;

const SEVERITY_RANK = ["critical", "high", "medium", "low", "info"];

/** The most severe signal level, or null when there are none. */
export function worstSeverity(signals: Signal[] | undefined): string | null {
  const ranked = (signals ?? []).map((s) => s.severity).filter((s) => SEVERITY_RANK.includes(s))
    .sort((a, b) => SEVERITY_RANK.indexOf(a) - SEVERITY_RANK.indexOf(b));
  return ranked[0] ?? (signals?.length ? "info" : null);
}

export const ASSET_TYPE_LABELS: Record<AssetType, string> = {
  endpoint: "Endpoint", api_route: "API route", js_route: "JS route", api_doc: "API doc",
  exposed_file: "Exposed file", auth_surface: "Auth surface", static_asset: "Static asset",
};

/** Risk band of an exposure_score; `high` matches the backend's high-risk KPI threshold. */
export function riskBand(score: number, highThreshold = 70): "high" | "medium" | "low" {
  if (score >= highThreshold) return "high";
  return score >= 40 ? "medium" : "low";
}

export function exposureQuery(targetId: string, f: ExposureFilters, limit: number, offset: number): string {
  const p = new URLSearchParams({ target_id: targetId, limit: String(limit), offset: String(offset) });
  if (f.q.trim()) p.set("q", f.q.trim());
  if (f.testStatus) p.set("test_status", f.testStatus);
  if (f.assetType) p.set("asset_type", f.assetType);
  if (f.tech) p.set("tech", f.tech);
  if (f.taskId) p.set("task_id", f.taskId);
  if (f.minScore > 0) p.set("min_score", String(f.minScore));
  if (f.hasSignal) p.set("has_signal", "true");
  return p.toString();
}

/** Drifts grouped for the Snapshot Diff tab, each group sorted riskiest first. */
export function groupDrifts(drifts: Drift[]): Record<Drift["change"], Drift[]> {
  const score = (d: Drift) => d.detail.exposure_score ?? d.detail.to ?? 0;
  const groups: Record<Drift["change"], Drift[]> = { added: [], removed: [], changed: [] };
  for (const d of drifts) groups[d.change].push(d);
  for (const list of Object.values(groups)) list.sort((a, b) => score(b) - score(a) || a.identifier.localeCompare(b.identifier));
  return groups;
}

/** One rule per line, "kind value" (e.g. "url http://juice:3000"). Blank lines and #comments are skipped. */
export function parseScopeRules(text: string): { rules: ScopeRule[]; errors: string[] } {
  const rules: ScopeRule[] = [];
  const errors: string[] = [];
  text.split("\n").forEach((raw, i) => {
    const line = raw.trim();
    if (!line || line.startsWith("#")) return;
    const [kind, value, ...rest] = line.split(/\s+/);
    if (!(SCOPE_KINDS as readonly string[]).includes(kind) || !value || rest.length)
      errors.push(`Line ${i + 1}: expected "<${SCOPE_KINDS.join("|")}> <value>"`);
    else rules.push({ kind, value });
  });
  return { rules, errors };
}

export const formatScopeRules = (rules: ScopeRule[]) => rules.map((r) => `${r.kind} ${r.value}`).join("\n");

/** Path + query of an identifier for compact display; the origin is shown once per target. */
export function displayPath(identifier: string): string {
  try {
    const u = new URL(identifier);
    return u.pathname + (u.search || "");
  } catch {
    return identifier;
  }
}

export function capitalize(text: string): string {
  return text ? text[0].toUpperCase() + text.slice(1) : "";
}

const FACTOR_LABELS: Record<string, string> = {
  unauthenticated: "Unauthenticated access",
  sensitive_path: "Sensitive path keyword",
  missing_csp: "Missing Content-Security-Policy",
  missing_xfo: "Missing X-Frame-Options",
  missing_hsts: "Missing Strict-Transport-Security",
  cors_wildcard: "Open CORS (wildcard origin)",
  cors_reflected: "Reflected CORS origin",
  cors_credentials: "CORS allows credentials with open origin",
  cookie_flags: "Cookie missing HttpOnly / Secure / SameSite",
  verbose_error: "Verbose stack trace / error disclosure",
};

/** Human-readable label for a risk_factors[].factor entry. */
export function formatRiskFactor(factor: string): string {
  if (FACTOR_LABELS[factor]) return FACTOR_LABELS[factor];
  if (factor.startsWith("asset_type:")) {
    const kind = factor.slice("asset_type:".length) as AssetType;
    return `Surface type: ${ASSET_TYPE_LABELS[kind] ?? kind.replaceAll("_", " ")}`;
  }
  if (factor.startsWith("signal:")) {
    const [, tool, id, sev] = factor.split(":");
    return `Scanner signal (${capitalize(tool ?? "scan")}: ${id ?? "hit"}${sev ? ` · ${capitalize(sev)}` : ""})`;
  }
  if (factor.startsWith("params:")) {
    return `Input parameters (${factor.slice("params:".length)})`;
  }
  return capitalize(factor.replaceAll("_", " "));
}
