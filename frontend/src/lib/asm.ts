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
};
export type Exposure = {
  id: string;
  target_id: string;
  exploration_id: string | null;
  campaign_goal: string | null;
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
};
export type ExposureCampaign = { id: string; goal: string | null };
export type ExposurePage = { exposures: Exposure[]; total: number; tech: string[]; campaigns: ExposureCampaign[] };
export type Summary = {
  exposed_endpoints: number;
  high_risk: number;
  exploited: number;
  findings_linked: number;
  new_drifts: number;
  high_risk_threshold: number;
  campaigns: ExposureCampaign[];
};
export type Drift = { id: string; identifier: string; method: string; change: "added" | "removed" | "changed"; detail: Record<string, number> };
export type Profile = { key: string; name: string; description: string; probe_discovered: boolean; probes: number };
export type ExposureFilters = { q: string; testStatus: string; assetType: string; tech: string; minScore: number };

export const ASSET_TYPE_LABELS: Record<AssetType, string> = {
  endpoint: "Endpoint", api_route: "API route", js_route: "JS route", api_doc: "API doc",
  exposed_file: "Exposed file", auth_surface: "Auth surface", static_asset: "Static asset",
};

/** Risk band of an exposure_score; `high` matches the backend's high-risk KPI threshold. */
export function riskBand(score: number, highThreshold = 70): "high" | "medium" | "low" {
  if (score >= highThreshold) return "high";
  return score >= 40 ? "medium" : "low";
}

export function exposureQuery(targetId: string, taskId: string, f: ExposureFilters, limit: number, offset: number): string {
  const p = new URLSearchParams({ target_id: targetId, limit: String(limit), offset: String(offset) });
  if (taskId) p.set("task_id", taskId);
  if (f.q.trim()) p.set("q", f.q.trim());
  if (f.testStatus) p.set("test_status", f.testStatus);
  if (f.assetType) p.set("asset_type", f.assetType);
  if (f.tech) p.set("tech", f.tech);
  if (f.minScore > 0) p.set("min_score", String(f.minScore));
  return p.toString();
}

/** Short label for a campaign in the task filter: "#id · goal" (goal truncated). */
export function campaignLabel(c: ExposureCampaign): string {
  if (!c.goal) return `#${c.id}`;
  return `#${c.id} · ${c.goal.length > 48 ? c.goal.slice(0, 48) + "…" : c.goal}`;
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
