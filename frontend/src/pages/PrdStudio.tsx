import { useEffect, useState, type ReactNode } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, GitCompareArrows, Loader2, Send, Sparkles, X } from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useAction } from "@/lib/queries";
import type { KeyedChange, PrdContent, PrdDetail, PrdDiff, PrdVersion, Requirement } from "@/lib/types";
import { cn, dateTime, humanize, relativeTime } from "@/lib/utils";
import { shortName } from "@/components/domain";
import { ErrorState, InlineError, QueryView } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/overlays";
import { Badge, Field, Mono, Panel, PanelHeader, Select, Skeleton, Textarea } from "@/components/ui/primitives";

/* ---------- document rendering ---------- */

function DocSection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="border-b border-line px-6 py-5 last:border-0">
      <h2 className="mb-2.5 text-sm font-semibold">{title}</h2>
      <div className="text-[13.5px] leading-relaxed text-ink">{children}</div>
    </section>
  );
}

const priorityTone = { must: "rose", should: "amber", could: "neutral" } as const;

function RequirementList({ items, agreed, disputed }: { items: Requirement[]; agreed: Set<string>; disputed: Set<string> }) {
  if (!items.length) return <p className="text-muted">None listed.</p>;
  return (
    <ul className="space-y-3">
      {items.map((r) => (
        <li key={r.key} id={`req-${r.key}`} className={cn("rounded-md border px-3 py-2.5", disputed.has(r.key) ? "border-amber/60 bg-amber-soft/40" : "border-line")}>
          <div className="flex flex-wrap items-center gap-2">
            <Mono className="font-medium">{r.key}</Mono>
            <Badge tone={priorityTone[r.priority]}>{humanize(r.priority)}</Badge>
            {agreed.has(r.key) && <Badge tone="teal">Agreed</Badge>}
            {disputed.has(r.key) && <Badge tone="amber">Open conflict</Badge>}
          </div>
          <p className="mt-1.5">{r.statement}</p>
          {r.rationale && <p className="mt-1 text-xs text-muted">Why: {r.rationale}</p>}
        </li>
      ))}
    </ul>
  );
}

function PrdDocument({ c, agreed, disputed }: { c: PrdContent; agreed: Set<string>; disputed: Set<string> }) {
  return (
    <>
      <DocSection title="Summary">{c.executive_summary}</DocSection>
      <DocSection title="Problem">{c.problem_statement}</DocSection>
      <DocSection title="Who it's for">
        <ul className="space-y-1.5">{c.target_users.map((u, i) => <li key={i}><span className="font-medium">{u.segment}.</span> {u.needs}</li>)}</ul>
      </DocSection>
      <DocSection title="Business objectives"><ul className="list-disc space-y-1 pl-5">{c.business_objectives.map((o, i) => <li key={i}>{o}</li>)}</ul></DocSection>
      <DocSection title="How it works today">{c.existing_workflow}</DocSection>
      <DocSection title="Proposed solution">
        <p>{c.proposed_solution.summary}</p>
        {c.proposed_solution.alternatives.length > 0 && (
          <div className="mt-3 space-y-2">
            <p className="text-xs font-medium text-muted">Alternatives considered</p>
            {c.proposed_solution.alternatives.map((a, i) => (
              <div key={i} className="rounded-md bg-raised/70 px-3 py-2 text-xs leading-relaxed">
                <p className="font-medium text-ink">{a.option}</p>
                <p className="mt-0.5"><span className="text-muted">For:</span> {a.pros} <span className="text-muted">Against:</span> {a.cons}</p>
                <p className="mt-0.5"><span className="text-muted">Not chosen because</span> {a.why_not_chosen}</p>
              </div>
            ))}
          </div>
        )}
      </DocSection>
      <DocSection title="Functional requirements"><RequirementList items={c.functional_requirements} agreed={agreed} disputed={disputed} /></DocSection>
      <DocSection title="Non-functional requirements"><RequirementList items={c.non_functional_requirements} agreed={agreed} disputed={disputed} /></DocSection>
      <DocSection title="User stories">
        <ul className="space-y-1.5">{c.user_stories.map((s) => <li key={s.key}><Mono className="mr-1.5 text-muted">{s.key}</Mono>As {s.as_a}, I want {s.i_want}, so that {s.so_that}.</li>)}</ul>
      </DocSection>
      <DocSection title="Acceptance criteria">
        <ul className="space-y-1.5">
          {c.acceptance_criteria.map((a) => (
            <li key={a.key}><Mono className="mr-1.5 text-muted">{a.key}</Mono>{a.criterion} <span className="text-xs text-faint">({a.requirement_keys.join(", ")})</span></li>
          ))}
        </ul>
      </DocSection>
      <DocSection title="Success metrics">
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="text-left text-muted"><tr><th className="py-1 font-medium">Metric</th><th className="font-medium">Baseline</th><th className="font-medium">Target</th><th className="font-medium">How measured</th></tr></thead>
            <tbody>{c.success_metrics.map((m, i) => <tr key={i} className="border-t border-line align-top"><td className="py-1.5 pr-2">{m.metric}</td><td className="pr-2">{m.baseline}</td><td className="pr-2">{m.target}</td><td>{m.measurement}</td></tr>)}</tbody>
          </table>
        </div>
      </DocSection>
      <DocSection title="Dependencies"><ul className="list-disc space-y-1 pl-5">{c.dependencies.map((d, i) => <li key={i}>{d}</li>)}</ul></DocSection>
      <DocSection title="Risks and edge cases">
        <ul className="space-y-1.5">{c.risks_and_edge_cases.map((r, i) => <li key={i}>{r.description} <span className="text-muted">Mitigation: {r.mitigation}</span></li>)}</ul>
      </DocSection>
      <DocSection title="Open questions">
        {c.open_questions.length === 0 ? <p className="text-muted">None.</p> : <ul className="space-y-1">{c.open_questions.map((q, i) => <li key={i}>{q.question} <span className="text-xs text-muted">Owner: {q.owner}</span></li>)}</ul>}
      </DocSection>
    </>
  );
}

/* ---------- comparison ---------- */

const show = (v: unknown) => (typeof v === "string" ? v : v == null ? "" : JSON.stringify(v, null, 2));
const stmt = (o?: Record<string, unknown>) => (o ? String(o.statement ?? o.criterion ?? o.i_want ?? JSON.stringify(o)) : "");

function ChangeRow({ c }: { c: KeyedChange }) {
  const tone = c.change === "added" ? "teal" : c.change === "removed" ? "rose" : "amber";
  return (
    <li className="rounded-md border border-line px-3 py-2 text-xs">
      <div className="flex items-center gap-2"><Mono className="font-medium">{c.key}</Mono><Badge tone={tone}>{humanize(c.change)}</Badge></div>
      {c.before && <p className={cn("mt-1.5", c.change !== "removed" ? "text-muted line-through decoration-rose/60" : "text-rose")}>{stmt(c.before)}</p>}
      {c.after && <p className="mt-1 text-ink">{stmt(c.after)}</p>}
    </li>
  );
}

function Compare({ prdId, versions, initialTo, onClose }: { prdId: string; versions: Omit<PrdVersion, "content">[]; initialTo: number; onClose: () => void }) {
  const [to, setTo] = useState(initialTo);
  const [from, setFrom] = useState(Math.max(1, initialTo - 1));
  const query = useQuery({
    queryKey: ["prd-compare", prdId, from, to],
    queryFn: () => api.get<{ from: PrdVersion; to: PrdVersion; diff: PrdDiff }>(`/prds/${prdId}/compare`, { from_version: from, to_version: to }),
    enabled: from !== to,
  });
  return (
    <Panel>
      <PanelHeader
        title="Compare versions"
        actions={<>
          <Select aria-label="From version" className="h-7 w-20 text-xs" value={from} onChange={(e) => setFrom(Number(e.target.value))}>{versions.map((v) => <option key={v.version} value={v.version}>v{v.version}</option>)}</Select>
          <span className="text-xs text-muted">to</span>
          <Select aria-label="To version" className="h-7 w-20 text-xs" value={to} onChange={(e) => setTo(Number(e.target.value))}>{versions.map((v) => <option key={v.version} value={v.version}>v{v.version}</option>)}</Select>
          <Button size="icon" variant="ghost" aria-label="Close comparison" onClick={onClose}><X /></Button>
        </>}
      />
      {from === to ? <p className="px-6 py-8 text-center text-xs text-muted">Pick two different versions.</p> : (
        <QueryView query={query} what="the comparison">
          {({ diff, to: target }) => {
            const empty = !Object.keys(diff.text).length && !Object.keys(diff.keyed).length && !Object.keys(diff.lists).length;
            return (
              <div className="space-y-5 px-6 py-5">
                {target.change_summary && <p className="text-[13px]"><span className="font-medium">What changed in v{target.version}:</span> {target.change_summary}</p>}
                {empty && <p className="text-xs text-muted">These versions have the same content.</p>}
                {Object.entries(diff.keyed).map(([section, changes]) => (
                  <div key={section}>
                    <h3 className="mb-2 text-xs font-semibold">{humanize(section)}</h3>
                    <ul className="space-y-2">{changes.map((c) => <ChangeRow key={c.key} c={c} />)}</ul>
                  </div>
                ))}
                {Object.entries(diff.text).map(([section, { before, after }]) => (
                  <div key={section}>
                    <h3 className="mb-2 text-xs font-semibold">{humanize(section)}</h3>
                    <div className="grid gap-2 md:grid-cols-2">
                      <div className="rounded-md bg-rose-soft/50 p-3 text-xs leading-relaxed"><p className="mb-1 text-2xs text-muted">v{from}</p><p className="whitespace-pre-wrap">{show(before)}</p></div>
                      <div className="rounded-md bg-teal-soft/50 p-3 text-xs leading-relaxed"><p className="mb-1 text-2xs text-muted">v{to}</p><p className="whitespace-pre-wrap">{show(after)}</p></div>
                    </div>
                  </div>
                ))}
                {Object.entries(diff.lists).map(([section, { added, removed }]) => (
                  <div key={section}>
                    <h3 className="mb-2 text-xs font-semibold">{humanize(section)}</h3>
                    <ul className="space-y-1 text-xs">
                      {added.map((x, i) => <li key={`a${i}`} className="text-teal">+ {show(x)}</li>)}
                      {removed.map((x, i) => <li key={`r${i}`} className="text-rose line-through">− {show(x)}</li>)}
                    </ul>
                  </div>
                ))}
              </div>
            );
          }}
        </QueryView>
      )}
    </Panel>
  );
}

/* ---------- side rail ---------- */

function FeedbackBox({ d, onSent }: { d: PrdDetail; onSent: () => void }) {
  const [body, setBody] = useState("");
  const [req, setReq] = useState("");
  const keys = [...d.version.content.functional_requirements, ...d.version.content.non_functional_requirements].map((r) => r.key);
  const send = useAction(() => api.post(`/prds/${d.prd.id}/feedback`, { body, requirement_key: req || undefined }), [["prd", d.prd.id]]);
  return (
    <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); send.mutate(undefined, { onSuccess: () => { setBody(""); setReq(""); onSent(); } }); }}>
      <label htmlFor="fb-body" className="sr-only">Feedback</label>
      <Textarea id="fb-body" rows={3} placeholder="What should change, and why?" value={body} onChange={(e) => setBody(e.target.value)} maxLength={4000} />
      <div className="flex gap-2">
        <Select aria-label="About requirement" className="h-7 flex-1 text-xs" value={req} onChange={(e) => setReq(e.target.value)}>
          <option value="">Whole document</option>
          {keys.map((k) => <option key={k} value={k}>{k}</option>)}
        </Select>
        <Button size="sm" type="submit" disabled={body.trim().length < 2} loading={send.isPending}><Send /> Add</Button>
      </div>
      <InlineError error={send.error} />
    </form>
  );
}

function ReviseDialog({ prdId, open, onOpenChange, onQueued }: { prdId: string; open: boolean; onOpenChange: (o: boolean) => void; onQueued: () => void }) {
  const [note, setNote] = useState("");
  const revise = useAction(() => api.post(`/prds/${prdId}/revise`, { note: note || undefined }), [["prd", prdId]]);
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="Ask the agent for a revision"
      description="The agent rewrites the PRD using all open feedback. Agreed decisions are kept; if the new draft contradicts one, the change is held back and recorded as a conflict."
      footer={<>
        <Button variant="ghost" onClick={() => onOpenChange(false)}>Cancel</Button>
        <Button variant="primary" loading={revise.isPending} onClick={() => revise.mutate(undefined, { onSuccess: () => { onQueued(); onOpenChange(false); } })}><Sparkles /> Request revision</Button>
      </>}
    >
      <Field label="Note for the agent (optional)" htmlFor="rev-note">
        <Textarea id="rev-note" rows={3} value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000} />
      </Field>
      <div className="mt-3"><InlineError error={revise.error} /></div>
    </Dialog>
  );
}

export default function PrdStudio() {
  const { id = "" } = useParams();
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  const version = params.get("version") ? Number(params.get("version")) : undefined;
  const [comparing, setComparing] = useState(false);
  const [revising, setRevising] = useState(false);
  const [waitingFor, setWaitingFor] = useState<number | null>(null);

  const query = useQuery({
    queryKey: ["prd", id, version],
    queryFn: () => api.get<PrdDetail>(`/prds/${id}`, { version }),
    refetchInterval: (q) => (waitingFor != null && (q.state.data?.prd.current_version ?? 0) < waitingFor ? 4000 : false),
  });
  const submit = useAction(() => api.post(`/prds/${id}/submit`), [["prd", id], ["approvals"], ["prds"]]);
  const latest = query.data?.prd.current_version;
  useEffect(() => {
    if (waitingFor != null && latest != null && latest >= waitingFor) setWaitingFor(null);
  }, [latest, waitingFor]);

  if (query.isLoading) return <div className="space-y-3" role="status" aria-label="Loading PRD"><Skeleton className="h-8 w-1/2" /><Skeleton className="h-[60vh]" /></div>;
  if (query.error || !query.data) return <ErrorState error={query.error} what="this PRD" onRetry={() => query.refetch()} />;

  const d = query.data;
  const agreed = new Set(d.decisions.filter((x) => x.status === "agreed").map((x) => x.requirement_key));
  const openConflicts = d.conflicts.filter((c) => c.status === "open");
  const disputed = new Set(openConflicts.map((c) => c.requirement_key).filter(Boolean) as string[]);
  const viewingCurrent = d.version.version === d.prd.current_version;
  const pendingSignoff = d.prd.status === "in_review";

  return (
    <div className="space-y-4">
      <div>
        <Link to="/app/prds" className="inline-flex items-center gap-1 text-xs text-muted hover:text-ink"><ArrowLeft className="size-3.5" /> PRDs</Link>
        <div className="mt-2 flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <Link to={`/app/issues/${d.prd.issue_id}`}><Mono className="text-muted hover:text-teal">{d.prd.issue_key}</Mono></Link>
              <Badge tone={d.prd.status === "approved" ? "teal" : d.prd.status === "in_review" ? "violet" : "outline"}>{humanize(d.prd.status)}</Badge>
              {d.prd.approved_version && <span className="text-muted">v{d.prd.approved_version} signed off</span>}
            </div>
            <h1 className="mt-1.5 text-xl font-semibold tracking-[-0.01em]">{d.prd.title}</h1>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Select aria-label="Version" className="h-7 w-36 text-xs" value={d.version.version} onChange={(e) => setParams({ version: e.target.value })}>
              {d.versions.map((v) => <option key={v.version} value={v.version}>Version {v.version}{v.version === d.prd.current_version ? " (latest)" : ""}</option>)}
            </Select>
            {d.versions.length > 1 && <Button size="sm" onClick={() => setComparing((c) => !c)} aria-pressed={comparing}><GitCompareArrows /> Compare</Button>}
            {d.can_manage && <Button size="sm" onClick={() => setRevising(true)} disabled={waitingFor != null}><Sparkles /> Revise</Button>}
            {d.can_manage && (
              <Button size="sm" variant="primary" loading={submit.isPending}
                disabled={openConflicts.length > 0 || pendingSignoff || d.prd.approved_version === d.prd.current_version}
                title={openConflicts.length ? "Resolve open conflicts before sign-off" : undefined}
                onClick={() => submit.mutate(undefined)}>
                Submit for sign-off
              </Button>
            )}
          </div>
        </div>
        <div className="mt-2 space-y-2">
          <InlineError error={submit.error} />
          {submit.isSuccess && <p className="rounded-md bg-teal-soft px-3 py-2 text-xs text-teal">Submitted. A product manager signs it off in <Link to="/app/approvals" className="underline">Approvals</Link>; tickets are cut from the approved version.</p>}
          {waitingFor != null && (
            <p className="flex items-center gap-2 rounded-md bg-blue-soft px-3 py-2 text-xs text-blue" role="status">
              <Loader2 className="size-3.5 animate-spin" aria-hidden /> Revision queued. Version {waitingFor} appears here when the agent finishes; failures are posted on the issue.
            </p>
          )}
          {openConflicts.length > 0 && (
            <p className="rounded-md bg-amber-soft px-3 py-2 text-xs text-amber">
              {openConflicts.length} open conflict{openConflicts.length === 1 ? "" : "s"} must be resolved before sign-off. <Link to="/app/conflicts" className="underline">Resolve conflicts</Link>
            </p>
          )}
          {!viewingCurrent && <p className="rounded-md bg-raised px-3 py-2 text-xs text-muted">You're viewing version {d.version.version}. <button className="text-teal underline" onClick={() => setParams({})}>Go to the latest</button></p>}
        </div>
      </div>

      {comparing && <Compare prdId={id} versions={d.versions} initialTo={d.version.version} onClose={() => setComparing(false)} />}

      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <Panel>
          <div className="border-b border-line px-6 py-3 text-xs text-muted">
            Version {d.version.version}, written by {d.version.created_by_type === "agent" ? "the agent" : "a person"} {relativeTime(d.version.created_at)}
            {d.version.change_summary && <span className="block mt-0.5 text-ink">{d.version.change_summary}</span>}
          </div>
          <PrdDocument c={d.version.content} agreed={agreed} disputed={disputed} />
        </Panel>

        <div className="space-y-4">
          <Panel>
            <PanelHeader title="Feedback" description={`${d.feedback.filter((f) => f.status === "open").length} open`} />
            <div className="space-y-3 px-4 py-3">
              {d.feedback.length === 0 && <p className="text-xs text-muted">No feedback yet.</p>}
              <ul className="space-y-2.5">
                {d.feedback.map((f) => (
                  <li key={f.id} className={cn("text-xs", f.status !== "open" && "opacity-60")}>
                    <p className="text-muted">{shortName(f.author?.display_name)} on v{f.version}{f.requirement_key && <> about <Mono>{f.requirement_key}</Mono></>}{f.status !== "open" && `, ${f.status}`}</p>
                    <p className="mt-0.5 text-[13px]">{f.body}</p>
                  </li>
                ))}
              </ul>
              {can("prds:feedback") && <FeedbackBox d={d} onSent={() => undefined} />}
            </div>
          </Panel>
          <Panel>
            <PanelHeader title="Agreed decisions" />
            <ul className="space-y-2 px-4 py-3 text-xs">
              {d.decisions.length === 0 && <li className="text-muted">Decisions are recorded when a version is signed off or a conflict is resolved.</li>}
              {d.decisions.map((x) => (
                <li key={x.id} className={cn(x.status !== "agreed" && "opacity-60")}>
                  <Mono className="mr-1.5">{x.requirement_key}</Mono>{x.statement}
                  <span className="block text-faint">{humanize(x.source)}{x.source_version ? `, v${x.source_version}` : ""}{x.status !== "agreed" ? `, ${x.status}` : ""}</span>
                </li>
              ))}
            </ul>
          </Panel>
          <Panel>
            <PanelHeader title="Versions" />
            <ol className="divide-y divide-line">
              {[...d.versions].reverse().map((v) => (
                <li key={v.version}>
                  <button type="button" onClick={() => setParams({ version: String(v.version) })}
                    className={cn("w-full px-4 py-2 text-left text-xs hover:bg-raised/60", v.version === d.version.version && "bg-raised/60")}>
                    <span className="font-medium">v{v.version}</span>
                    {v.approved_at && <Badge tone="teal" className="ml-2">Signed off</Badge>}
                    <span className="float-right text-faint">{dateTime(v.created_at)}</span>
                    {v.change_summary && <span className="mt-0.5 block text-muted line-clamp-2">{v.change_summary}</span>}
                  </button>
                </li>
              ))}
            </ol>
          </Panel>
        </div>
      </div>

      {revising && <ReviseDialog prdId={id} open onOpenChange={setRevising} onQueued={() => setWaitingFor(d.prd.current_version + 1)} />}
    </div>
  );
}
