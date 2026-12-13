import { useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Table2, BarChart3 } from "lucide-react";
import { cn } from "@/lib/utils";
import { Button } from "./ui/button";

export interface DailyPoint { day: string; created: number; resolved: number }

/** Fill the last `days` calendar days so gaps show as real zeros instead of being skipped. */
export function fillDays(rows: DailyPoint[], days = 30, today = new Date()): DailyPoint[] {
  const byDay = new Map(rows.map((r) => [r.day, r]));
  const out: DailyPoint[] = [];
  for (let i = days - 1; i >= 0; i--) {
    const d = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate() - i));
    const key = d.toISOString().slice(0, 10);
    out.push(byDay.get(key) ?? { day: key, created: 0, resolved: 0 });
  }
  return out;
}

const shortDay = (iso: string) =>
  new Date(`${iso}T00:00:00Z`).toLocaleDateString(undefined, { month: "short", day: "numeric", timeZone: "UTC" });

const SERIES = [
  { key: "created", name: "Raised", color: "var(--series-1)" },
  { key: "resolved", name: "Of those, now resolved", color: "var(--series-2)" },
] as const;

function ChartTooltip({ active, payload, label }: { active?: boolean; payload?: { dataKey?: unknown; value?: unknown }[]; label?: unknown }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-md border border-line bg-surface px-3 py-2 text-xs shadow-lg shadow-black/10">
      <p className="mb-1 font-medium text-ink">{shortDay(String(label))}</p>
      {SERIES.map((s) => {
        const v = payload.find((p) => p.dataKey === s.key)?.value ?? 0;
        return (
          <p key={s.key} className="flex items-center gap-2 text-muted">
            <span className="size-2 rounded-sm" style={{ background: s.color }} aria-hidden />
            {s.name} <span className="ml-auto pl-3 font-medium tabular-nums text-ink">{String(v)}</span>
          </p>
        );
      })}
    </div>
  );
}

/** Issues raised per day with how many of them are resolved now. Chart and table views. */
export function DailyIssuesChart({ data }: { data: DailyPoint[] }) {
  const [table, setTable] = useState(false);
  const total = data.reduce((n, d) => n + d.created, 0);
  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-4 text-xs text-muted" aria-label="Legend">
          {SERIES.map((s) => (
            <span key={s.key} className="inline-flex items-center gap-1.5">
              <span className="size-2.5 rounded-sm" style={{ background: s.color }} aria-hidden />
              {s.name}
            </span>
          ))}
        </div>
        <Button size="sm" variant="ghost" onClick={() => setTable((t) => !t)} aria-pressed={table}>
          {table ? <BarChart3 /> : <Table2 />} {table ? "Chart" : "Table"}
        </Button>
      </div>
      {total === 0 ? (
        <p className="py-10 text-center text-xs text-muted">No issues were raised in this period.</p>
      ) : table ? (
        <div className="max-h-64 overflow-y-auto scrollbar-thin">
          <table className="w-full text-xs">
            <thead className="sticky top-0 bg-surface text-left text-muted">
              <tr><th className="py-1.5 font-medium">Day</th><th className="text-right font-medium">Raised</th><th className="text-right font-medium">Now resolved</th></tr>
            </thead>
            <tbody className="tabular-nums">
              {data.filter((d) => d.created > 0).reverse().map((d) => (
                <tr key={d.day} className="border-t border-line">
                  <td className="py-1.5">{shortDay(d.day)}</td>
                  <td className="text-right">{d.created}</td>
                  <td className="text-right">{d.resolved}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="h-56" role="img" aria-label={`Bar chart of issues raised per day; ${total} in the last ${data.length} days. Use the table view for exact values.`}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data} barGap={2} barCategoryGap="22%" margin={{ top: 4, right: 4, bottom: 0, left: -24 }}>
              <CartesianGrid vertical={false} stroke="var(--grid)" />
              <XAxis dataKey="day" tickFormatter={shortDay} tick={{ fontSize: 11, fill: "var(--muted)" }} tickLine={false}
                axisLine={{ stroke: "var(--line-strong)" }} interval="preserveStartEnd" minTickGap={28} />
              <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: "var(--muted)" }} tickLine={false} axisLine={false} width={48} />
              <Tooltip content={<ChartTooltip />} cursor={{ fill: "var(--raised)" }} />
              {SERIES.map((s) => (
                <Bar key={s.key} dataKey={s.key} name={s.name} fill={s.color} radius={[4, 4, 0, 0]} maxBarSize={14} isAnimationActive={false} />
              ))}
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  );
}

/** One-series horizontal bars with direct value labels; no legend needed. */
export function BarList({ rows, format = (n) => String(n), className }: {
  rows: { label: string; value: number; href?: string }[];
  format?: (n: number) => string;
  className?: string;
}) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  if (rows.length === 0) return <p className="py-6 text-center text-xs text-muted">Nothing to show yet.</p>;
  return (
    <ul className={cn("space-y-2.5", className)}>
      {rows.map((r) => (
        <li key={r.label} className="grid grid-cols-[7.5rem_1fr_2.5rem] items-center gap-3 text-xs">
          <span className="truncate text-muted">{r.label}</span>
          <span className="h-2 rounded-r-[4px] bg-raised">
            <span className="block h-2 rounded-r-[4px] bg-series-1" style={{ width: `${(r.value / max) * 100}%` }} />
          </span>
          <span className="text-right font-medium tabular-nums">{format(r.value)}</span>
        </li>
      ))}
    </ul>
  );
}
