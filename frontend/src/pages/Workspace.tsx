import { useState, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, History, RotateCcw, RotateCw, ShieldAlert, Tag, ThumbsUp } from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useAction } from "@/lib/queries";
import type { Issue, Label, Member, ToolExecution, Workspace as WorkspaceData } from "@/lib/types";
import { dateTime, humanize, relativeTime } from "@/lib/utils";
import { LabelBadge, PriorityMark, shortName, StatusBadge } from "@/components/domain";
import { ErrorState, InlineError } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Dialog, Drawer } from "@/components/ui/overlays";
import { Badge, Field, Mono, Panel, Select, Skeleton, Textarea } from "@/components/ui/primitives";
import { CasePanel, JsonBlock } from "@/components/workspace/CasePanel";
import { Conversation } from "@/components/workspace/Conversation";

const LABELS: Label[] = ["bug", "configuration", "new_feature", "enhancement", "duplicate", "undetermined"];

function OverrideDialog({ ws, open, onOpenChange }: { ws: WorkspaceData; open: boolean; onOpenChange: (o: boolean) => void }) {
  const [label, setLabel] = useState<Label>(ws.issue.classification ?? "bug");
  const [reason, setReason] = useState("");
  const [dup, setDup] = useState("");
  const issues = useQuery({
    queryKey: ["issues", { forDuplicate: true }],
    queryFn: () => api.get<{ items: Issue[] }>("/issues"),
    enabled: open && label === "duplicate",
  });
  const save = useAction(
    () => api.post(`/issues/${ws.issue.id}/classification`, { label, reason, duplicate_of_id: label === "duplicate" ? dup : undefined }),
    [["workspace", ws.issue.id], ["issues"], ["metrics"]],
  );
  const valid = reason.trim().length >= 3 && (label !== "duplicate" || dup);
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="Change classification"
      description="Your label takes precedence over the agent's. The agent sees it, and the reason, on its next run."
      footer={<>
        <Button variant="ghost" onClick={() => onOpenChange(false)}>Cancel</Button>
        <Button variant="primary" disabled={!valid} loading={save.isPending} onClick={() => save.mutate(undefined, { onSuccess: () => onOpenChange(false) })}>Save classification</Button>
      </>}
    >
      <div className="space-y-4">
        <Field label="Label" htmlFor="ov-label">
          <Select id="ov-label" value={label} onChange={(e) => setLabel(e.target.value as Label)}>
            {LABELS.map((l) => <option key={l} value={l}>{l === "new_feature" ? "New feature" : humanize(l)}</option>)}
          </Select>
        </Field>
        {label === "duplicate" && (
          <Field label="Duplicate of" htmlFor="ov-dup">
            <Select id="ov-dup" value={dup} onChange={(e) => setDup(e.target.value)} disabled={issues.isLoading}>
              <option value="">{issues.isLoading ? "Loading issues" : "Choose the original issue"}</option>
              {issues.data?.items.filter((i) => i.id !== ws.issue.id).map((i) => <option key={i.id} value={i.id}>{i.key}: {i.title}</option>)}
            </Select>
          </Field>
        )}
        <Field label="Reason" htmlFor="ov-reason" hint="Recorded in the audit log and the classification history.">
          <Textarea id="ov-reason" rows={3} value={reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
        <InlineError error={save.error} />
      </div>
    </Dialog>
  );
}

function ValidateDialog({ ws, open, onOpenChange }: { ws: WorkspaceData; open: boolean; onOpenChange: (o: boolean) => void }) {
  const [comment, setComment] = useState("");
  const save = useAction((resolved: boolean) => api.post(`/issues/${ws.issue.id}/validate`, { resolved, comment: comment || undefined }), [["workspace", ws.issue.id], ["issues"], ["metrics"]]);
  const go = (resolved: boolean) => save.mutate(resolved, { onSuccess: () => onOpenChange(false) });
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="Is it fixed for you?"
      description="Confirming closes the issue. If it still isn't right, it goes back to the agent with your comment."
      footer={<>
        <Button variant="secondary" loading={save.isPending && save.variables === false} disabled={save.isPending} onClick={() => go(false)}>Still not right</Button>
        <Button variant="primary" loading={save.isPending && save.variables === true} disabled={save.isPending} onClick={() => go(true)}>Yes, it's fixed</Button>
      </>}
    >
      <Field label="Comment (optional)" htmlFor="val-comment">
        <Textarea id="val-comment" rows={3} value={comment} onChange={(e) => setComment(e.target.value)} />
      </Field>
      <div className="mt-3"><InlineError error={save.error} /></div>
    </Dialog>
  );
}

function ReopenDialog({ ws, open, onOpenChange }: { ws: WorkspaceData; open: boolean; onOpenChange: (o: boolean) => void }) {
  const [reason, setReason] = useState("");
  const save = useAction(() => api.post(`/issues/${ws.issue.id}/reopen`, { reason }), [["workspace", ws.issue.id], ["issues"], ["metrics"]]);
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={`Reopen ${ws.issue.key}`}
      description="The agent picks the issue up again with your reason and everything it learned before."
      footer={<>
        <Button variant="ghost" onClick={() => onOpenChange(false)}>Cancel</Button>
        <Button variant="primary" disabled={reason.trim().length < 3} loading={save.isPending} onClick={() => save.mutate(undefined, { onSuccess: () => onOpenChange(false) })}>Reopen issue</Button>
      </>}
    >
      <Field label="What's still wrong?" htmlFor="reopen-reason">
        <Textarea id="reopen-reason" rows={4} value={reason} onChange={(e) => setReason(e.target.value)} />
      </Field>
      <div className="mt-3"><InlineError error={save.error} /></div>
    </Dialog>
  );
}

function EvidenceDrawer({ ws, evidenceRef, tool, onClose }: { ws: WorkspaceData; evidenceRef: string | null; tool: ToolExecution | null; onClose: () => void }) {
  const ev = evidenceRef ? ws.evidence.find((e) => e.ref === evidenceRef) : undefined;
  const exec = tool ?? (ev?.tool_execution_id ? ws.tool_executions.find((t) => t.id === ev.tool_execution_id) : undefined);
  const msg = ev?.message_id ? ws.messages.find((m) => m.id === ev.message_id) : undefined;
  const open = !!evidenceRef || !!tool;
  return (
    <Drawer open={open} onOpenChange={(o) => !o && onClose()} title={ev ? <>Evidence <Mono>{ev.ref}</Mono></> : exec ? <>Tool call <Mono>{exec.tool_name}</Mono></> : "Evidence"}>
      {evidenceRef && !ev ? (
        <p className="text-xs text-rose">No evidence with id {evidenceRef} exists on this issue. The agent cited something it did not collect.</p>
      ) : (
        <div className="space-y-4 text-xs">
          {ev && (
            <div>
              <p className="text-[13px] leading-relaxed">{ev.summary}</p>
              <p className="mt-1 text-muted">{humanize(ev.kind)}, collected {dateTime(ev.created_at)}</p>
              {ev.knowledge_id && <Link to={`/app/knowledge?doc=${ev.knowledge_id}`} className="mt-1 inline-block text-teal hover:underline">Open knowledge document</Link>}
            </div>
          )}
          {msg && (
            <div><p className="mb-1 font-semibold">From the conversation</p><blockquote className="prose-msg border-l-2 border-line pl-3">{msg.content}</blockquote></div>
          )}
          {exec && (
            <div className="space-y-2">
              <div className="flex flex-wrap items-center gap-2">
                <Mono>{exec.tool_name}</Mono>
                <Badge tone={exec.status === "succeeded" ? "teal" : exec.status === "denied" ? "amber" : "rose"}>{exec.status}</Badge>
                <span className="text-muted">{exec.duration_ms} ms, by {exec.actor_type}</span>
              </div>
              {exec.denial_reason && <p className="flex gap-1.5 rounded-md bg-amber-soft px-3 py-2 text-amber"><ShieldAlert className="size-3.5 shrink-0" aria-hidden />Refused by policy: {exec.denial_reason}</p>}
              <p className="font-semibold">Input</p>
              <JsonBlock value={exec.input} />
              <p className="font-semibold">{exec.error ? "Error" : "Output"}</p>
              <JsonBlock value={exec.error ?? exec.output} />
            </div>
          )}
        </div>
      )}
    </Drawer>
  );
}

function Detail({ label, children }: { label: string; children: ReactNode }) {
  return <div className="min-w-0"><dt className="text-muted">{label}</dt><dd className="mt-0.5 truncate">{children}</dd></div>;
}

function IssueDetails({ ws }: { ws: WorkspaceData }) {
  const { can } = useAuth();
  const manage = can("issues:manage");
  const members = useQuery({ queryKey: ["members"], queryFn: () => api.get<{ items: Member[] }>("/org/members"), enabled: manage });
  const update = useAction((body: object) => api.patch(`/issues/${ws.issue.id}`, body), [["workspace", ws.issue.id], ["issues"]]);
  const i = ws.issue;
  return (
    <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-xs sm:grid-cols-5">
      <Detail label="Requester">{shortName(i.requester?.display_name)}</Detail>
      <Detail label="Owner">
        {manage ? (
          <Select aria-label="Owner" className="h-7 text-xs" value={i.owner?.id ?? ""} disabled={update.isPending}
            onChange={(e) => update.mutate(e.target.value ? { owner_id: e.target.value } : { clear_owner: true })}>
            <option value="">Unassigned</option>
            {members.data?.items.filter((m) => m.role !== "requester").map((m) => <option key={m.id} value={m.id}>{shortName(m.display_name)}</option>)}
          </Select>
        ) : shortName(i.owner?.display_name ?? "Unassigned")}
      </Detail>
      <Detail label="Priority">
        {manage ? (
          <Select aria-label="Priority" className="h-7 text-xs" value={i.priority} disabled={update.isPending} onChange={(e) => update.mutate({ priority: e.target.value })}>
            {["low", "medium", "high", "critical"].map((p) => <option key={p} value={p}>{humanize(p)}</option>)}
          </Select>
        ) : <span className="inline-flex items-center gap-1.5"><PriorityMark priority={i.priority} /> {humanize(i.priority)}</span>}
      </Detail>
      <Detail label="Raised"><span title={dateTime(i.created_at)}>{relativeTime(i.created_at)}</span></Detail>
      <Detail label="Reopened">{i.reopen_count ? `${i.reopen_count} time${i.reopen_count === 1 ? "" : "s"}` : "Never"}</Detail>
      {update.error && <div className="col-span-full"><InlineError error={update.error} /></div>}
    </dl>
  );
}

export default function Workspace() {
  const { id = "" } = useParams();
  const { me, can } = useAuth();
  const [dialog, setDialog] = useState<"override" | "validate" | "reopen" | null>(null);
  const [evidenceRef, setEvidenceRef] = useState<string | null>(null);
  const [tool, setTool] = useState<ToolExecution | null>(null);

  const query = useQuery({
    queryKey: ["workspace", id],
    queryFn: () => api.get<WorkspaceData>(`/issues/${id}/workspace`),
    refetchInterval: (q) => {
      const s = q.state.data?.issue.agent_status;
      return s === "running" || s === "queued" ? 3000 : 20_000;
    },
  });
  const retry = useAction(() => api.post(`/issues/${id}/agent/retry`), [["workspace", id], ["issues"]]);

  if (query.isLoading) {
    return (
      <div className="space-y-4" role="status" aria-label="Loading issue">
        <Skeleton className="h-8 w-2/3" />
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_24rem]"><Skeleton className="h-96" /><Skeleton className="h-96" /></div>
      </div>
    );
  }
  if (query.error || !query.data) return <ErrorState error={query.error} what="this issue" onRetry={() => query.refetch()} />;

  const ws = query.data;
  const i = ws.issue;
  const isRequester = me?.user.id === i.requester?.id;
  const participant = isRequester || can("issues:manage");
  const working = i.agent_status === "running" || i.agent_status === "queued";

  return (
    <div className="flex flex-col gap-4">
      <div>
        <Link to="/app/issues" className="inline-flex items-center gap-1 text-xs text-muted hover:text-ink"><ArrowLeft className="size-3.5" /> Issues</Link>
        <div className="mt-2 flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <Mono className="text-muted">{i.key}</Mono>
              <StatusBadge status={i.status} />
              <LabelBadge label={i.classification} />
              {i.agent_status === "failed" && <Badge tone="rose">Last run failed</Badge>}
            </div>
            <h1 className="mt-1.5 text-xl font-semibold tracking-[-0.01em]">{i.title}</h1>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {isRequester && i.status === "resolved" && <Button variant="primary" size="sm" onClick={() => setDialog("validate")}><ThumbsUp /> Confirm fix</Button>}
            {participant && (i.status === "resolved" || i.status === "closed") && <Button size="sm" onClick={() => setDialog("reopen")}><RotateCcw /> Reopen</Button>}
            {can("classification:override") && <Button size="sm" onClick={() => setDialog("override")}><Tag /> Classification</Button>}
            {can("issues:manage") && !working && i.status !== "closed" && (
              <Button size="sm" loading={retry.isPending} onClick={() => retry.mutate(undefined)}><RotateCw /> Run agent</Button>
            )}
            <Button size="sm" variant="ghost" asChild><Link to={`/app/issues/${i.id}/timeline`}><History /> Timeline</Link></Button>
          </div>
        </div>
        {retry.error && <div className="mt-2"><InlineError error={retry.error} /></div>}
      </div>

      {ws.blockers.length > 0 && (
        <div className="space-y-1.5" role="status">
          {ws.blockers.map((b, n) => (
            <p key={n} className={`flex items-start gap-2 rounded-md px-3 py-2 text-xs ${b.severity === "high" ? "bg-rose-soft text-rose" : "bg-amber-soft text-amber"}`}>
              <ShieldAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden />
              <span><span className="font-medium">{humanize(b.kind)}.</span> {b.message} <span className="opacity-75">Since {relativeTime(b.since)}.</span></span>
            </p>
          ))}
        </div>
      )}

      <Panel className="px-4 py-3"><IssueDetails ws={ws} /></Panel>

      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(0,1fr)_26rem]">
        <Panel className="min-w-0 overflow-hidden">
          <Conversation ws={ws} canPost={participant} onEvidence={setEvidenceRef} />
        </Panel>
        <Panel className="min-w-0 lg:sticky lg:top-4 lg:max-h-[calc(100vh-2rem)] lg:overflow-y-auto scrollbar-thin">
          <CasePanel ws={ws} onEvidence={setEvidenceRef} onTool={setTool} />
        </Panel>
      </div>

      {dialog === "override" && <OverrideDialog ws={ws} open onOpenChange={(o) => !o && setDialog(null)} />}
      {dialog === "validate" && <ValidateDialog ws={ws} open onOpenChange={(o) => !o && setDialog(null)} />}
      {dialog === "reopen" && <ReopenDialog ws={ws} open onOpenChange={(o) => !o && setDialog(null)} />}
      <EvidenceDrawer ws={ws} evidenceRef={evidenceRef} tool={tool} onClose={() => { setEvidenceRef(null); setTool(null); }} />
    </div>
  );
}
