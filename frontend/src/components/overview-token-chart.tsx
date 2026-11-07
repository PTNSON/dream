"use client";

import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { TooltipContentProps } from "recharts";
import type { TokenDay } from "@/lib/overview-types";
import styles from "./overview-token-chart.module.css";

export const tokenColors = { input: "#2864d6", output: "#d36a26", cache: "#00a776" };
const labels: Record<string, string> = { input: "Input (cache miss)", output: "Output", cache: "Cache read" };
const format = (value: number) => new Intl.NumberFormat("en-US").format(value);

function UsageTooltip({ active, payload }: TooltipContentProps) {
  if (!active || !payload?.length) return null;
  const day = payload[0].payload as { day: string; end: string };
  return <div className={styles.tooltip}>
    <strong>{day.day === day.end ? day.day : `${day.day} – ${day.end}`}</strong>
    {payload.map(item => <div key={item.dataKey as string}><span><i style={{ background: item.color }} />{labels[item.dataKey as string]}</span><b>{format(Number(item.value))}</b></div>)}
    <div className={styles.tooltipTotal}><span>Total</span><b>{format(payload.reduce((sum, item) => sum + Number(item.value ?? 0), 0))}</b></div>
  </div>;
}

export function TokenChart({ daily, available, connected }: { daily: TokenDay[]; available: boolean; connected: boolean }) {
  // Keep the existing accounting and date grouping; Recharts owns the rendering and interactions.
  const groupSize = Math.max(1, Math.ceil(daily.length / 30));
  const bars = [];
  for (let index = 0; index < daily.length; index += groupSize) {
    const group = daily.slice(index, index + groupSize);
    bars.push({ day: group[0].day, end: group[group.length - 1].day,
      input: group.reduce((sum, row) => sum + Math.max(0, row.input_tokens - row.cache_read_tokens), 0),
      output: group.reduce((sum, row) => sum + row.output_tokens, 0),
      cache: group.reduce((sum, row) => sum + row.cache_read_tokens, 0) });
  }
  const hasUsage = bars.some(row => row.input + row.output + row.cache > 0);
  return <div className={styles.chart} role="group" aria-label="Recorded LLM input, output and cache-read token usage">
    {available && hasUsage ? <ResponsiveContainer width="100%" height="100%" minWidth={0}>
      <BarChart data={bars} margin={{ top: 12, right: 4, bottom: 0, left: 0 }} maxBarSize={24} accessibilityLayer>
        <CartesianGrid vertical={false} stroke="#e6e9ec" />
        <XAxis dataKey="day" tickFormatter={value => String(value).slice(5)} axisLine={false} tickLine={false} minTickGap={30} tickMargin={12} height={36} stroke="#525e69" fontSize={11} />
        <YAxis width={48} axisLine={false} tickLine={false} tickCount={5} allowDecimals={false} tickMargin={8} stroke="#525e69" fontSize={11} tickFormatter={value => new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }).format(value)} />
        <Tooltip content={UsageTooltip} cursor={{ fill: "#18212b06" }} isAnimationActive={false} />
        <Bar dataKey="input" name="Input (cache miss)" stackId="tokens" fill={tokenColors.input} isAnimationActive={false} />
        <Bar dataKey="output" name="Output" stackId="tokens" fill={tokenColors.output} isAnimationActive={false} />
        <Bar dataKey="cache" name="Cache read" stackId="tokens" fill={tokenColors.cache} isAnimationActive={false} />
      </BarChart>
    </ResponsiveContainer> : <div className={styles.empty}>{!connected ? "Backend not connected" : !available ? "Token usage has not been recorded" : "No recorded token usage in this period"}</div>}
  </div>;
}
