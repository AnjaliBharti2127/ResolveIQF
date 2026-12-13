import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { EvalCase, EvalRun, EvalRunSummary } from "@/lib/types";
import { cn, dateTime, duration, humanize, usd } from "@/lib/utils";
import { PageHeader } from "@/components/domain";
import { EmptyState, QueryView } from "@/components/states";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/overlays";
import { Badge, Mono, Panel, PanelHeader, Select } from "@/components/ui/primitives";

interface AgentMetrics {
  tools: { tool_name: string; calls: number; succeeded: number; failed: number; denied: number; timeouts: number; avg_ms: number; p95_ms: number }[];
  llm: { purpose: string; model: string; calls: number; input_tokens: number; output_tokens: number; cache_read_tokens: number; cost_usd: number; avg_latency_ms: number; errors: number }[];
  classification_revisions: { agent_revisions: number; human_overrides: number; with_ungrounded_refs: number };
  feedback: { target_type: string; rating: string; count: number }[];
}

const statusTone = { passed: "teal", failed: "rose", skipped: "amber", not_executed: "outline" } as const;
const statusText = { passed: "Passed", failed: "Failed", skipped: "Skipped", not_executed: "Not run" } as const;

function formatMetric(v: number, unit?: string): string {
  if (unit === "ratio") return `${(v * 100).toFixed(1)}%`;
  if (unit === "ms") return duration(Math.round(v));
  if (unit === "usd") return usd(v);
  return Number.isInteger(v) ? String(v) : v.toFixed(2);
}

function Counts({ s }: { s: EvalRunSummary["summary"] }) {
  const cells = [
    ["Passed", s.passed, "text-teal"], ["Failed", s.failed, "text-rose"], ["Skipped", s.skipped, "text-amber"], ["Not run", s.not_executed, "text-muted"],
  ] as const;
  return (
    <div className="grid grid-cols-2 divide-line border-b border-line sm:grid-cols-5 sm:divide-x">
      <div className="px-4 py-3"><p className="text-xs text-muted">Cases</p><p className="mt-0.5 text-2xl font-semibold tabular-nums">{s.total}</p></div>
      {cells.map(([label, n, cls]) => (
        <div key={label} className="px-4 py-3"><p className="text-xs text-muted">{label}</p><p className={cn("mt-0.5 text-2xl font-semibold tabular-nums", n > 0 && cls)}>{n}</p></div>
      ))}
    </div>
  );
}

function CaseRow({ c }: { c: EvalCase }) {
  return (
    <details className="group border-b border-line last:border-0">
      <summary className="flex cursor-pointer list-none items-center gap-3 px-4 py-2 text-xs hover:bg-raised/50">
        <Badge tone={statusTone[c.status]} className="w-16 justify-center">{statusText[c.status]}</Badge>
        <Mono className="w-24 shrink-0 text-muted">{c.id}</Mono>
        <span className="min-w-0 flex-1 truncate text-[13px]">{c.title}</span>
        <span className="hidden w-28 text-muted sm:block">{humanize(c.category)}</span>
        <span className="w-16 text-right tabular-nums text-faint">{duration(c.duration_ms)}</span>
      </summary>
      <div className="space-y-1.5 bg-raised/30 px-4 py-3 pl-[7.5rem] text-xs">
        {c.reason && <p className="text-muted">{c.reason}</p>}
        {c.checks?.map((ch, i) => (
          <p key={i} className="flex gap-2">
            <span className={ch.passed ? "text-teal" : "text-rose"}>{ch.passed ? "pass" : "fail"}</span>
            <span>{ch.name}{ch.detail && <span className="text-muted">: {ch.detail}</span>}</span>
          </p>
        ))}
        {!c.reason && !c.checks?.length && <p className="text-muted">No check details recorded.</p>}
      </div>
    </details>
  );
}

function RunView({ runId }: { runId: string }) {
  const [filter, setFilter] = useState("");
  const run = useQuery({ queryKey: ["evals", runId], queryFn: () => api.get<EvalRun>(`/evals/${runId}`) });
  return (
    <QueryView query={run} what="the evaluation run">
      {(r) => {
        const metrics = Object.entries(r.metrics);
        const cases = filter ? r.cases.filter((c) => c.status === filter) : r.cases;
        return (
          <div className="space-y-4">
            <Panel>
              <PanelHeader
                title={`${humanize(r.suite)} suite`}
                description={<>Run {dateTime(r.started_at)}{r.git_commit && <> at commit <Mono>{r.git_commit.slice(0, 8)}</Mono></>}, model: {r.model}</>}
              />
              <Counts s={r.summary} />
              <div className="overflow-x-auto px-4 py-3">
                <table className="w-full text-xs">
                  <thead className="text-left text-muted"><tr><th className="py-1 font-medium">Category</th><th className="text-right font-medium">Passed</th><th className="text-right font-medium">Failed</th><th className="text-right font-medium">Skipped</th><th className="text-right font-medium">Not run</th></tr></thead>
                  <tbody className="tabular-nums">
                    {Object.entries(r.summary.by_category).map(([cat, v]) => (
                      <tr key={cat} className="border-t border-line"><td className="py-1.5">{humanize(cat)}</td><td className="text-right">{v.passed}</td><td className={cn("text-right", v.failed && "text-rose")}>{v.failed}</td><td className="text-right">{v.skipped}</td><td className="text-right">{v.not_executed}</td></tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Panel>
            {metrics.length > 0 && (
              <Panel>
                <PanelHeader title="Measured metrics" description="Computed from the cases in this run. n is the number of cases each one is based on." />
                <dl className="grid grid-cols-1 gap-px bg-line sm:grid-cols-2 lg:grid-cols-3">
                  {metrics.map(([name, m]) => (
                    <div key={name} className="bg-surface px-4 py-3">
                      <dt className="text-xs text-muted">{humanize(name)}</dt>
                      <dd className="mt-0.5 text-lg font-semibold tabular-nums">
                        {m?.value == null ? <span className="text-muted">Not measured</span> : formatMetric(m.value, m.unit)}
                        {m && <span className="ml-1.5 text-xs font-normal text-faint">n={m.n}</span>}
                      </dd>
                      {m?.note && <p className="mt-0.5 text-2xs text-muted">{m.note}</p>}
                    </div>
                  ))}
                </dl>
              </Panel>
            )}
            <Panel>
              <PanelHeader title="Cases" actions={
                <Select aria-label="Filter cases" className="h-7 w-32 text-xs" value={filter} onChange={(e) => setFilter(e.target.value)}>
                  <option value="">All</option>{Object.entries(statusText).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </Select>
              } />
              {cases.length === 0 ? <p className="px-4 py-6 text-center text-xs text-muted">No cases with this status.</p> : cases.map((c) => <CaseRow key={c.id} c={c} />)}
            </Panel>
          </div>
        );
      }}
    </QueryView>
  );
}

function EvalRuns() {
  const runs = useQuery({ queryKey: ["evals"], queryFn: () => api.get<{ items: EvalRunSummary[]; unreadable?: string[] }>("/evals") });
  const [selected, setSelected] = useState<string | null>(null);
  return (
    <QueryView query={runs} what="evaluation runs">
      {({ items, unreadable = [] }) => {
        const broken = unreadable.length > 0 && (
          <p className="mb-3 rounded-md bg-amber-soft px-3 py-2 text-xs text-amber" role="alert">
            {unreadable.length} result file{unreadable.length === 1 ? " couldn't" : "s couldn't"} be read and {unreadable.length === 1 ? "is" : "are"} not shown: {unreadable.join(", ")}
          </p>
        );
        if (items.length === 0) {
          return (
            <Panel>
              {broken}
              <EmptyState title="No evaluation results yet" body={<>Run <Mono>python -m evals.run --suite deterministic</Mono> from the repository root. Results are written to <Mono>evals/results/</Mono> and show up here.</>} />
            </Panel>
          );
        }
        const current = selected ?? items[0].run_id;
        return (
          <div className="space-y-4">
            {broken}
            <div className="flex flex-wrap items-center gap-2">
              <Select aria-label="Evaluation run" className="w-full max-w-md" value={current} onChange={(e) => setSelected(e.target.value)}>
                {items.map((r) => (
                  <option key={r.run_id} value={r.run_id}>
                    {dateTime(r.started_at)}, {r.suite}: {r.summary.passed}/{r.summary.total} passed{r.summary.not_executed ? `, ${r.summary.not_executed} not run` : ""}
                  </option>
                ))}
              </Select>
            </div>
            <RunView runId={current} />
          </div>
        );
      }}
    </QueryView>
  );
}

function Production() {
  const q = useQuery({ queryKey: ["metrics", "agent"], queryFn: () => api.get<AgentMetrics>("/metrics/agent") });
  return (
    <QueryView query={q} what="agent metrics">
      {(m) => {
        const fb = (t: string, r: string) => m.feedback.find((f) => f.target_type === t && f.rating === r)?.count ?? 0;
        const helpful = fb("classification", "helpful");
        const wrong = fb("classification", "incorrect");
        return (
          <div className="space-y-4">
            <Panel className="grid grid-cols-2 divide-line sm:grid-cols-4 sm:divide-x">
              {[
                ["Classifications revised by the agent", m.classification_revisions.agent_revisions],
                ["Overridden by people", m.classification_revisions.human_overrides],
                ["Cited missing evidence", m.classification_revisions.with_ungrounded_refs],
                ["Feedback: right / wrong", `${helpful} / ${wrong}`],
              ].map(([label, v]) => (
                <div key={String(label)} className="px-4 py-3"><p className="text-xs text-muted">{label}</p><p className="mt-0.5 text-2xl font-semibold tabular-nums">{v}</p></div>
              ))}
            </Panel>
            <Panel className="overflow-x-auto">
              <PanelHeader title="Tool calls" description="Every call the agent or a person made through the tool layer, including ones the policy gate refused." />
              {m.tools.length === 0 ? <p className="px-4 py-6 text-center text-xs text-muted">No tool calls recorded.</p> : (
                <table className="w-full min-w-[640px] text-xs">
                  <thead className="text-left text-muted"><tr className="border-b border-line"><th className="py-2 pl-4 font-medium">Tool</th><th className="text-right font-medium">Calls</th><th className="text-right font-medium">Succeeded</th><th className="text-right font-medium">Failed</th><th className="text-right font-medium">Refused</th><th className="text-right font-medium">Timed out</th><th className="text-right font-medium">Avg</th><th className="pr-4 text-right font-medium">p95</th></tr></thead>
                  <tbody className="tabular-nums">
                    {m.tools.map((t) => (
                      <tr key={t.tool_name} className="border-b border-line last:border-0">
                        <td className="py-1.5 pl-4"><Mono>{t.tool_name}</Mono></td><td className="text-right">{t.calls}</td><td className="text-right">{t.succeeded}</td>
                        <td className={cn("text-right", t.failed && "text-rose")}>{t.failed}</td><td className={cn("text-right", t.denied && "text-amber")}>{t.denied}</td>
                        <td className="text-right">{t.timeouts}</td><td className="text-right">{duration(t.avg_ms)}</td><td className="pr-4 text-right">{duration(t.p95_ms)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Panel>
            <Panel className="overflow-x-auto">
              <PanelHeader title="Model usage" description="From the llm_calls table: every request, including failed ones." />
              {m.llm.length === 0 ? <p className="px-4 py-6 text-center text-xs text-muted">No model calls recorded.</p> : (
                <table className="w-full min-w-[640px] text-xs">
                  <thead className="text-left text-muted"><tr className="border-b border-line"><th className="py-2 pl-4 font-medium">Purpose</th><th className="font-medium">Model</th><th className="text-right font-medium">Calls</th><th className="text-right font-medium">Input</th><th className="text-right font-medium">Output</th><th className="text-right font-medium">Cache read</th><th className="text-right font-medium">Avg latency</th><th className="text-right font-medium">Errors</th><th className="pr-4 text-right font-medium">Cost</th></tr></thead>
                  <tbody className="tabular-nums">
                    {m.llm.map((l) => (
                      <tr key={`${l.purpose}-${l.model}`} className="border-b border-line last:border-0">
                        <td className="py-1.5 pl-4">{humanize(l.purpose)}</td><td className="font-mono text-[11px]">{l.model}</td><td className="text-right">{l.calls}</td>
                        <td className="text-right">{l.input_tokens.toLocaleString()}</td><td className="text-right">{l.output_tokens.toLocaleString()}</td><td className="text-right">{l.cache_read_tokens.toLocaleString()}</td>
                        <td className="text-right">{duration(l.avg_latency_ms)}</td><td className={cn("text-right", l.errors && "text-rose")}>{l.errors}</td><td className="pr-4 text-right">{usd(l.cost_usd)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Panel>
          </div>
        );
      }}
    </QueryView>
  );
}

export default function Evals() {
  return (
    <>
      <PageHeader
        title="AI evaluation"
        description="Offline evaluation runs and what the agent has actually done in this organisation. Passed, failed, skipped and not-run cases are counted separately; confidence the model reports about itself is not treated as accuracy."
      />
      <Tabs defaultValue="runs">
        <TabsList className="mb-4">
          <TabsTrigger value="runs">Evaluation runs</TabsTrigger>
          <TabsTrigger value="production">In this organisation</TabsTrigger>
        </TabsList>
        <TabsContent value="runs"><EvalRuns /></TabsContent>
        <TabsContent value="production"><Production /></TabsContent>
      </Tabs>
    </>
  );
}
