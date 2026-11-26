// CVSS 3.1 base score — deterministic, mirrors the backend (FIRST CVSS v3.1 spec).
// Used to preview a score while editing a vector and to label a stored one.

export const METRICS = [
  { key: "AV", name: "Attack Vector", values: { N: "Network", A: "Adjacent", L: "Local", P: "Physical" } },
  { key: "AC", name: "Attack Complexity", values: { L: "Low", H: "High" } },
  { key: "PR", name: "Privileges Required", values: { N: "None", L: "Low", H: "High" } },
  { key: "UI", name: "User Interaction", values: { N: "None", R: "Required" } },
  { key: "S", name: "Scope", values: { U: "Unchanged", C: "Changed" } },
  { key: "C", name: "Confidentiality", values: { H: "High", L: "Low", N: "None" } },
  { key: "I", name: "Integrity", values: { H: "High", L: "Low", N: "None" } },
  { key: "A", name: "Availability", values: { H: "High", L: "Low", N: "None" } },
] as const;

export type MetricKey = (typeof METRICS)[number]["key"];
export type Vector = Record<MetricKey, string>;

const W = {
  AV: { N: 0.85, A: 0.62, L: 0.55, P: 0.2 },
  AC: { L: 0.77, H: 0.44 },
  UI: { N: 0.85, R: 0.62 },
  C: { H: 0.56, L: 0.22, N: 0 },
  I: { H: 0.56, L: 0.22, N: 0 },
  A: { H: 0.56, L: 0.22, N: 0 },
} as const;
const PR_U = { N: 0.85, L: 0.62, H: 0.27 } as const;
const PR_C = { N: 0.85, L: 0.68, H: 0.5 } as const;
const ORDER: MetricKey[] = ["AV", "AC", "PR", "UI", "S", "C", "I", "A"];

/** Parse a base vector into its 8 metrics, or null if incomplete/invalid. */
export function parseVector(vector: string): Vector | null {
  if (!vector) return null;
  const found: Partial<Record<MetricKey, string>> = {};
  for (const part of vector.split("/")) {
    if (!part || /^cvss:/i.test(part)) continue;
    const [k, v] = part.split(":");
    const metric = METRICS.find((m) => m.key === (k ?? "").toUpperCase());
    const value = (v ?? "").toUpperCase();
    if (!metric || !(value in metric.values)) return null;
    found[metric.key] = value;
  }
  if (ORDER.some((k) => !found[k])) return null;
  return found as Vector;
}

function roundUp(value: number) {
  const scaled = Math.round(value * 100000);
  return scaled % 10000 === 0 ? scaled / 100000 : (Math.floor(scaled / 10000) + 1) / 10;
}

export function baseScore(vector: Vector): number {
  const changed = vector.S === "C";
  const pr = (changed ? PR_C : PR_U)[vector.PR as "N"];
  const iss = 1 - (1 - W.C[vector.C as "N"]) * (1 - W.I[vector.I as "N"]) * (1 - W.A[vector.A as "N"]);
  const impact = changed ? 7.52 * (iss - 0.029) - 3.25 * (iss - 0.02) ** 15 : 6.42 * iss;
  const exploit = 8.22 * W.AV[vector.AV as "N"] * W.AC[vector.AC as "L"] * pr * W.UI[vector.UI as "N"];
  if (impact <= 0) return 0;
  return roundUp(Math.min(changed ? 1.08 * (impact + exploit) : impact + exploit, 10));
}

export function severityOf(score: number): "none" | "low" | "medium" | "high" | "critical" {
  if (score <= 0) return "none";
  if (score < 4) return "low";
  if (score < 7) return "medium";
  if (score < 9) return "high";
  return "critical";
}

export const normalizeVector = (vector: Vector) => "CVSS:3.1/" + ORDER.map((k) => `${k}:${vector[k]}`).join("/");

/** {vector, score, severity} for a vector string, or null if it cannot be parsed. */
export function evaluate(vectorText: string) {
  const parsed = parseVector(vectorText);
  if (!parsed) return null;
  const score = baseScore(parsed);
  return { vector: normalizeVector(parsed), metrics: parsed, score, severity: severityOf(score) };
}

export const SEVERITY_COLOR: Record<string, string> = {
  critical: "text-red-700 bg-red-600",
  high: "text-orange-700 bg-orange-500",
  medium: "text-amber-700 bg-amber-400",
  low: "text-blue-700 bg-blue-500",
  none: "text-slate-600 bg-slate-300",
};
