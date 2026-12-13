import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Check, ExternalLink, ThumbsDown, ThumbsUp } from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useAction } from "@/lib/queries";
import type { Classification, Patch, Run, Ticket, ToolExecution, Workspace } from "@/lib/types";
import { cn, dateTime, duration, humanize, relativeTime, usd } from "@/lib/utils";
import { EvidenceChip, EvidenceText, LabelBadge, shortName } from "@/components/domain";
import { InlineError, QueryView } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Drawer, Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/overlays";
import { Badge, Mono, Select, Textarea } from "@/components/ui/primitives";

export function JsonBlock({ value, className }: { value: unknown; className?: string }) {
  const text = typeof value === "string" ? value : JSON.stringify(value, null, 2);
  return (
    <pre className={cn("max-h-80 overflow-auto rounded-md bg-raised p-3 font-mono text-[11.5px] leading-relaxed text-ink scrollbar-thin", className)}>
      {text}
    </pre>
  );
}

function Section({ title, count, children }: { title: string; count?: number; children: ReactNode }) {
  return (
    <section className="border-b border-line px-4 py-4 last:border-0">
      <h3 className="mb-2 flex items-center gap-2 text-xs font-semibold text-ink">
        {title} {count != null && <span className="font-normal text-faint">{count}</span>}
      </h3>
      {children}
    </section>
  );
}

const toolTone = { succeeded: "teal", failed: "rose", denied: "amber", timeout: "rose" } as const;

export function ToolCallRow({ t, onOpen }: { t: ToolExecution; onOpen?: () => void }) {
  return (
    <button type="button" onClick={onOpen} className="flex w-full items-center gap-2 rounded px-1.5 py-1 text-left text-xs hover:bg-raised">
      <Mono className="min-w-0 flex-1 truncate">{t.tool_name}</Mono>
      <Badge tone={toolTone[t.status]}>{t.status}</Badge>
      <span className="w-14 text-right tabular-nums text-faint">{duration(t.duration_ms)}</span>
    </button>
  );
}

/* ---------- Case file ---------- */

function ClassificationHistory({ ws }: { ws: Workspace }) {
  const known = new Set(ws.evidence.map((e) => e.ref));
  const list = [...ws.classifications].reverse();
  if (list.length === 0) return <p className="text-xs text-muted">Not classified yet.</p>;
  return (
    <ol className="space-y-3">
      {list.map((c, i) => (
        <li key={c.id} className={cn("relative pl-4", i > 0 && "opacity-75")}>
          <span className={cn("absolute left-0 top-1.5 size-2 rounded-full", i === 0 ? "bg-teal" : "bg-line-strong")} aria-hidden />
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <LabelBadge label={c.label} />
            <span className="text-muted">v{c.version}, {c.source === "human" ? `set by ${c.created_by ? "a person" : "staff"}` : "agent"}</span>
            <span className="text-faint">{relativeTime(c.created_at)}</span>
          </div>
          <p className="mt-1 text-xs leading-relaxed text-ink"><EvidenceText text={c.rationale} known={known} /></p>
          {c.change_reason && <p className="mt-1 text-xs text-muted">Changed because: {c.change_reason}</p>}
          {c.self_reported_confidence && (
            <p className="mt-1 text-2xs text-faint">Model's own confidence: {c.self_reported_confidence} (self-reported, not calibrated)</p>
          )}
          {c.ungrounded_refs.length > 0 && (
            <p className="mt-1 text-2xs text-rose">Cited evidence that doesn't exist: {c.ungrounded_refs.join(", ")}</p>
          )}
          {i === 0 && c.source === "agent" && <FeedbackButtons issueId={ws.issue.id} target={c} />}
        </li>
      ))}
    </ol>
  );
}

function FeedbackButtons({ issueId, target }: { issueId: string; target: Classification }) {
  const [rating, setRating] = useState<"helpful" | "incorrect" | null>(null);
  const [comment, setComment] = useState("");
  const [sent, setSent] = useState(false);
  const submit = useAction((body: object) => api.post(`/issues/${issueId}/feedback`, body), [["metrics"]]);
  if (sent) return <p className="mt-2 text-2xs text-teal">Thanks, feedback recorded.</p>;
  const send = (r: "helpful" | "incorrect", text?: string) =>
    submit.mutate({ target_type: "classification", target_id: target.id, rating: r, comment: text || undefined }, { onSuccess: () => setSent(true) });
  return (
    <div className="mt-2">
      <div className="flex items-center gap-1 text-2xs text-muted">
        Was this classification right?
        <Button size="sm" variant="ghost" className="h-6 px-1.5" aria-label="Classification is right" onClick={() => send("helpful")} disabled={submit.isPending}><ThumbsUp className="!size-3.5" /></Button>
        <Button size="sm" variant="ghost" className="h-6 px-1.5" aria-label="Classification is wrong" onClick={() => setRating("incorrect")} disabled={submit.isPending}><ThumbsDown className="!size-3.5" /></Button>
      </div>
      {rating === "incorrect" && (
        <div className="mt-1.5 space-y-1.5">
          <Textarea rows={2} aria-label="What's wrong with it" placeholder="What's wrong with it? (optional)" value={comment} onChange={(e) => setComment(e.target.value)} />
          <div className="flex gap-1.5">
            <Button size="sm" onClick={() => send("incorrect", comment)} loading={submit.isPending}>Send feedback</Button>
            <Button size="sm" variant="ghost" onClick={() => setRating(null)}>Cancel</Button>
          </div>
        </div>
      )}
      <InlineError error={submit.error} />
    </div>
  );
}

function CaseTab({ ws, onEvidence }: { ws: Workspace; onEvidence: (ref: string) => void }) {
  const cf = ws.case_file;
  const known = new Set(ws.evidence.map((e) => e.ref));
  const open = cf?.questions.filter((q) => q.status === "open") ?? [];
  const closedQs = cf?.questions.filter((q) => q.status !== "open") ?? [];
  return (
    <div>
      <Section title="Current understanding">
        <p className="text-[13px] leading-relaxed">{cf?.understanding || <span className="text-muted">The agent hasn't summarised this yet.</span>}</p>
      </Section>
      {cf?.root_cause && (
        <Section title="Root cause">
          <Badge tone={cf.root_cause.status === "confirmed" ? "teal" : cf.root_cause.status === "ruled_out" ? "neutral" : "amber"}>{humanize(cf.root_cause.status)}</Badge>
          <p className="mt-1.5 text-[13px] leading-relaxed"><EvidenceText text={cf.root_cause.hypothesis} known={known} onOpen={onEvidence} /></p>
          {cf.root_cause.evidence_ids.length > 0 && (
            <p className="mt-1.5 text-xs text-muted">Supported by {cf.root_cause.evidence_ids.map((r) => <EvidenceChip key={r} evidenceRef={r} onOpen={onEvidence} />)}</p>
          )}
        </Section>
      )}
      <Section title="Classification">
        <ClassificationHistory ws={ws} />
      </Section>
      <Section title="Open questions" count={open.length}>
        {open.length === 0 ? <p className="text-xs text-muted">None right now.</p> : (
          <ul className="space-y-2">
            {open.map((q) => (
              <li key={q.id} className="text-xs"><p className="text-[13px]">{q.question}</p><p className="mt-0.5 text-muted">Why it matters: {q.why}</p></li>
            ))}
          </ul>
        )}
        {closedQs.length > 0 && (
          <details className="mt-2 text-xs text-muted">
            <summary className="cursor-pointer">{closedQs.length} answered or dropped</summary>
            <ul className="mt-1.5 space-y-1">
              {closedQs.map((q) => <li key={q.id} className={cn(q.status === "dropped" && "line-through")}>{q.question}</li>)}
            </ul>
          </details>
        )}
      </Section>
      <Section title="Established facts" count={cf?.facts.length ?? 0}>
        {!cf?.facts.length ? <p className="text-xs text-muted">Nothing established yet.</p> : (
          <ul className="space-y-1.5">
            {cf.facts.map((f) => (
              <li key={f.id} className="flex gap-2 text-xs leading-relaxed">
                <Check className="mt-0.5 size-3.5 shrink-0 text-teal" aria-hidden />
                <span><EvidenceText text={f.statement} known={known} onOpen={onEvidence} /> <span className="text-faint">({f.source})</span></span>
              </li>
            ))}
          </ul>
        )}
      </Section>
      {!!cf?.assumptions.length && (
        <Section title="Working assumptions" count={cf.assumptions.length}>
          <ul className="space-y-1.5">
            {cf.assumptions.map((a) => (
              <li key={a.id} className="flex items-start justify-between gap-2 text-xs">
                <span className={cn(a.status === "rejected" && "line-through text-muted")}>{a.statement}</span>
                <Badge tone={a.status === "confirmed" ? "teal" : a.status === "rejected" ? "neutral" : "amber"}>{humanize(a.status)}</Badge>
              </li>
            ))}
          </ul>
        </Section>
      )}
      {!!cf?.warnings.length && (
        <Section title="Warnings">
          <ul className="space-y-1 text-xs text-amber">{cf.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
        </Section>
      )}
    </div>
  );
}

/* ---------- Evidence ---------- */

function EvidenceTab({ ws, onEvidence, onTool }: { ws: Workspace; onEvidence: (ref: string) => void; onTool: (t: ToolExecution) => void }) {
  const denied = ws.tool_executions.filter((t) => t.status === "denied").length;
  return (
    <div>
      <Section title="Evidence" count={ws.evidence.length}>
        {ws.evidence.length === 0 ? <p className="text-xs text-muted">No evidence collected yet.</p> : (
          <ul className="space-y-2">
            {ws.evidence.map((e) => (
              <li key={e.id} className="flex gap-2 text-xs">
                <EvidenceChip evidenceRef={e.ref} onOpen={onEvidence} />
                <span className="min-w-0 flex-1 leading-relaxed">{e.summary} <span className="text-faint">{humanize(e.kind).toLowerCase()}</span></span>
              </li>
            ))}
          </ul>
        )}
      </Section>
      <Section title="Tool calls" count={ws.tool_executions.length}>
        {denied > 0 && <p className="mb-2 text-xs text-amber">{denied} call{denied === 1 ? " was" : "s were"} refused by the policy gate.</p>}
        {ws.tool_executions.length === 0 ? <p className="text-xs text-muted">No tools have run on this issue.</p> : (
          <div className="-mx-1.5">{[...ws.tool_executions].reverse().map((t) => <ToolCallRow key={t.id} t={t} onOpen={() => onTool(t)} />)}</div>
        )}
      </Section>
    </div>
  );
}

/* ---------- Fixes ---------- */

function PatchCard({ p }: { p: Patch }) {
  const t = p.test_result;
  return (
    <li className="rounded-lg border border-line">
      <div className="flex flex-wrap items-center gap-2 border-b border-line px-3 py-2 text-xs">
        <span className="font-medium">Attempt {p.attempt}</span>
        <Badge tone={p.purpose === "reproduction" ? "blue" : "neutral"}>{p.purpose === "reproduction" ? "Reproduction test" : "Fix"}</Badge>
        <Badge tone={p.status === "tests_passed" || p.status === "pr_created" ? "teal" : p.status === "tests_failed" ? "rose" : "outline"}>{humanize(p.status)}</Badge>
        <span className="ml-auto text-faint">{relativeTime(p.created_at)}</span>
      </div>
      <div className="space-y-2 px-3 py-2.5 text-xs">
        {p.root_cause && <p className="leading-relaxed"><span className="font-medium">Root cause.</span> {p.root_cause}</p>}
        {t && (
          <div className={cn("rounded-md px-2.5 py-2", t.passed ? "bg-teal-soft text-teal" : "bg-rose-soft text-rose")}>
            <p className="font-medium">
              {t.passed ? "Tests passed" : "Tests failed"}: {t.total - t.failed - (t.errors ?? 0)}/{t.total} passing
              {t.duration_ms != null && <span className="font-normal"> in {duration(t.duration_ms)}</span>}
              {t.isolation && <span className="font-normal">, isolation {t.isolation}</span>}
            </p>
            {t.failures?.slice(0, 4).map((f) => <p key={f.test} className="mt-1 font-mono text-[11px] text-ink/80">{f.test}: {f.message}</p>)}
            {t.interpretation && <p className="mt-1 text-ink/80">{t.interpretation}</p>}
          </div>
        )}
        <details>
          <summary className="cursor-pointer text-muted">Diff ({p.edits.length} edit{p.edits.length === 1 ? "" : "s"})</summary>
          <JsonBlock value={p.diff || "No diff recorded."} className="mt-1.5" />
        </details>
        {p.pr_url && <a href={p.pr_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-teal hover:underline">Pull request <ExternalLink className="size-3" /></a>}
      </div>
    </li>
  );
}

function FixesTab({ ws }: { ws: Workspace }) {
  return (
    <div>
      <Section title="Approvals" count={ws.approvals.length}>
        {ws.approvals.length === 0 ? <p className="text-xs text-muted">Nothing on this issue has needed approval.</p> : (
          <ul className="space-y-2">
            {ws.approvals.map((a) => (
              <li key={a.id} className="text-xs">
                <div className="flex items-center gap-2">
                  <Badge tone={a.status === "pending" ? "amber" : a.status === "approved" ? "teal" : "neutral"}>{humanize(a.status)}</Badge>
                  <span className="text-muted">{humanize(a.kind)}</span>
                </div>
                <p className="mt-1 text-[13px]">{a.summary}</p>
                {a.decided_by && <p className="mt-0.5 text-muted">{humanize(a.status)} by {shortName(a.decided_by.display_name)} {relativeTime(a.decided_at)}{a.decision_note ? `: “${a.decision_note}”` : ""}</p>}
                {a.status === "pending" && <Link to="/app/approvals" className="mt-0.5 inline-block text-teal hover:underline">Review in approvals</Link>}
              </li>
            ))}
          </ul>
        )}
      </Section>
      <Section title="Patches and test runs" count={ws.patches.length}>
        {ws.patches.length === 0 ? <p className="text-xs text-muted">No patches proposed. The agent only writes patches for confirmed bugs.</p> : (
          <ul className="space-y-3">{[...ws.patches].reverse().map((p) => <PatchCard key={p.id} p={p} />)}</ul>
        )}
      </Section>
    </div>
  );
}

/* ---------- Runs ---------- */

interface RunDetail extends Run {
  outcome: { decision_summary?: string; next_action?: string; message_to_user?: string } | null;
  llm_calls: { purpose: string; model: string; input_tokens: number; output_tokens: number; cost_usd: number; latency_ms: number; stop_reason: string | null; error: string | null }[];
}

function RunDrawer({ run, ws, onClose }: { run: Run | null; ws: Workspace; onClose: () => void }) {
  const detail = useQuery({ queryKey: ["run", run?.id], queryFn: () => api.get<RunDetail>(`/runs/${run!.id}`), enabled: !!run });
  const tools = run ? ws.tool_executions.filter((t) => t.run_id === run.id) : [];
  return (
    <Drawer open={!!run} onOpenChange={(o) => !o && onClose()} title={run ? `Run from ${dateTime(run.created_at)}` : ""}>
      <QueryView query={detail} what="the run">
        {(d) => (
          <div className="space-y-5 text-xs">
            <dl className="grid grid-cols-3 gap-3">
              {[["Status", humanize(d.status)], ["Trigger", humanize(d.trigger)], ["Duration", duration(d.duration_ms)],
                ["Steps", d.steps], ["Tool calls", d.tool_calls], ["Cost", usd(d.cost_usd)],
                ["Input tokens", d.input_tokens.toLocaleString()], ["Output tokens", d.output_tokens.toLocaleString()]].map(([k, v]) => (
                <div key={String(k)}><dt className="text-muted">{k}</dt><dd className="mt-0.5 font-medium tabular-nums">{v}</dd></div>
              ))}
            </dl>
            {d.error && <p className="rounded-md bg-rose-soft px-3 py-2 text-rose">{d.error}</p>}
            {d.outcome?.decision_summary && (
              <div><p className="mb-1 font-semibold">Decision summary</p><p className="leading-relaxed">{d.outcome.decision_summary}</p></div>
            )}
            <div>
              <p className="mb-1 font-semibold">Model calls</p>
              {d.llm_calls.length === 0 ? <p className="text-muted">No model calls recorded.</p> : (
                <table className="w-full">
                  <thead className="text-left text-muted"><tr><th className="py-1 font-medium">Purpose</th><th className="font-medium">Tokens in/out</th><th className="font-medium">Latency</th><th className="text-right font-medium">Cost</th></tr></thead>
                  <tbody className="tabular-nums">
                    {d.llm_calls.map((c, i) => (
                      <tr key={i} className="border-t border-line">
                        <td className="py-1">{humanize(c.purpose)}{c.error && <span className="block text-rose">{c.error}</span>}</td>
                        <td>{c.input_tokens.toLocaleString()} / {c.output_tokens.toLocaleString()}</td>
                        <td>{duration(c.latency_ms)}</td>
                        <td className="text-right">{usd(c.cost_usd)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
            <div>
              <p className="mb-1 font-semibold">Tool calls in this run</p>
              {tools.length === 0 ? <p className="text-muted">None.</p> : tools.map((t) => (
                <details key={t.id} className="border-t border-line py-1.5">
                  <summary className="flex cursor-pointer items-center gap-2"><Mono className="flex-1">{t.tool_name}</Mono><Badge tone={toolTone[t.status]}>{t.status}</Badge></summary>
                  {t.denial_reason && <p className="mt-1 text-amber">Refused: {t.denial_reason}</p>}
                  <p className="mt-1.5 text-muted">Input</p><JsonBlock value={t.input} />
                  <p className="mt-1.5 text-muted">Output</p><JsonBlock value={t.error ?? t.output} />
                </details>
              ))}
            </div>
          </div>
        )}
      </QueryView>
    </Drawer>
  );
}

function RunsTab({ ws }: { ws: Workspace }) {
  const [open, setOpen] = useState<Run | null>(null);
  return (
    <Section title="Agent runs" count={ws.runs.length}>
      {ws.runs.length === 0 ? <p className="text-xs text-muted">The agent hasn't run yet.</p> : (
        <ul className="-mx-1.5">
          {[...ws.runs].reverse().map((r) => (
            <li key={r.id}>
              <button type="button" onClick={() => setOpen(r)} className="flex w-full items-center gap-2 rounded px-1.5 py-1.5 text-left text-xs hover:bg-raised">
                <Badge tone={r.status === "completed" ? "teal" : r.status === "failed" ? "rose" : "blue"}>{humanize(r.status)}</Badge>
                <span className="min-w-0 flex-1 truncate">{humanize(r.trigger)}</span>
                <span className="tabular-nums text-muted">{r.tool_calls} tools</span>
                <span className="w-14 text-right tabular-nums text-faint">{usd(r.cost_usd)}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      <RunDrawer run={open} ws={ws} onClose={() => setOpen(null)} />
    </Section>
  );
}

/* ---------- Delivery ---------- */

function TicketRow({ t, canEdit, issueId }: { t: Ticket; canEdit: boolean; issueId: string }) {
  const update = useAction((status: string) => api.patch(`/tickets/${t.id}`, { status }), [["workspace", issueId], ["tickets"], ["metrics"]]);
  return (
    <li className="py-2 text-xs">
      <div className="flex items-center gap-2">
        <Mono className="text-muted">{t.key}</Mono>
        <span className="min-w-0 flex-1 truncate text-[13px]">{t.title}</span>
        {canEdit ? (
          <Select aria-label={`Status of ${t.key}`} className="h-7 w-28 text-xs" value={t.status} disabled={update.isPending} onChange={(e) => update.mutate(e.target.value)}>
            {["todo", "in_progress", "blocked", "done"].map((s) => <option key={s} value={s}>{humanize(s)}</option>)}
          </Select>
        ) : <Badge>{humanize(t.status)}</Badge>}
      </div>
      {t.requirement_keys.length > 0 && <p className="mt-0.5 text-faint">Covers {t.requirement_keys.join(", ")}</p>}
      <InlineError error={update.error} />
    </li>
  );
}

function DeliveryTab({ ws }: { ws: Workspace }) {
  const { can } = useAuth();
  return (
    <div>
      <Section title="PRD">
        {ws.prd ? (
          <Link to={`/app/prds/${ws.prd.id}`} className="block rounded-md border border-line px-3 py-2 text-xs hover:border-line-strong">
            <span className="text-[13px] font-medium">{ws.prd.title}</span>
            <span className="mt-0.5 block text-muted">Version {ws.prd.current_version}, {humanize(ws.prd.status).toLowerCase()}{ws.prd.approved_version ? `, v${ws.prd.approved_version} approved` : ""}</span>
          </Link>
        ) : <p className="text-xs text-muted">No PRD. The agent drafts one for new features and enhancements.</p>}
      </Section>
      {can("tickets:read") && (
        <Section title="Tickets" count={ws.tickets.length}>
          {ws.tickets.length === 0 ? <p className="text-xs text-muted">Tickets are cut when a PRD version is signed off.</p> : (
            <ul className="divide-y divide-line">{ws.tickets.map((t) => <TicketRow key={t.id} t={t} canEdit={can("tickets:update")} issueId={ws.issue.id} />)}</ul>
          )}
        </Section>
      )}
      <Section title="Follow-ups" count={ws.followups.length}>
        {ws.followups.length === 0 ? <p className="text-xs text-muted">No follow-ups scheduled.</p> : (
          <ul className="space-y-1.5">
            {ws.followups.map((f) => (
              <li key={f.id} className="text-xs">
                <div className="flex items-center gap-2"><Badge tone={f.status === "sent" ? "teal" : f.status === "pending" ? "amber" : "neutral"}>{humanize(f.status)}</Badge><span className="text-muted">{humanize(f.kind)}</span></div>
                <p className="mt-0.5">{f.message}</p>
                <p className="text-faint">{f.sent_at ? `Sent ${relativeTime(f.sent_at)}` : `Due ${relativeTime(f.due_at)}`}</p>
              </li>
            ))}
          </ul>
        )}
      </Section>
    </div>
  );
}

/* ---------- Panel ---------- */

export function CasePanel({ ws, onEvidence, onTool }: { ws: Workspace; onEvidence: (ref: string) => void; onTool: (t: ToolExecution) => void }) {
  const pendingApprovals = ws.approvals.filter((a) => a.status === "pending").length;
  return (
    <Tabs defaultValue="case">
      <TabsList className="overflow-x-auto px-2">
        <TabsTrigger value="case">Case file</TabsTrigger>
        <TabsTrigger value="evidence">Evidence <span className="text-faint">{ws.evidence.length}</span></TabsTrigger>
        <TabsTrigger value="fixes">Fixes{pendingApprovals > 0 && <span className="size-1.5 rounded-full bg-amber" aria-label="Approval pending" />}</TabsTrigger>
        <TabsTrigger value="runs">Runs</TabsTrigger>
        <TabsTrigger value="delivery">Delivery</TabsTrigger>
      </TabsList>
      <TabsContent value="case"><CaseTab ws={ws} onEvidence={onEvidence} /></TabsContent>
      <TabsContent value="evidence"><EvidenceTab ws={ws} onEvidence={onEvidence} onTool={onTool} /></TabsContent>
      <TabsContent value="fixes"><FixesTab ws={ws} /></TabsContent>
      <TabsContent value="runs"><RunsTab ws={ws} /></TabsContent>
      <TabsContent value="delivery"><DeliveryTab ws={ws} /></TabsContent>
    </Tabs>
  );
}

