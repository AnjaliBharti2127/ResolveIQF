import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { Loader2, Send, TriangleAlert } from "lucide-react";
import { api } from "@/lib/api";
import { useAction } from "@/lib/queries";
import type { Message, ToolExecution, Workspace } from "@/lib/types";
import { cn, humanize, relativeTime } from "@/lib/utils";
import { Avatar, EvidenceText, shortName } from "@/components/domain";
import { InlineError } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Badge, Kbd, Textarea } from "@/components/ui/primitives";

const ACTION_TEXT: Record<string, string> = {
  ask_user: "Asked the requester",
  continue_investigation: "Kept investigating",
  await_approval: "Waiting for approval",
  draft_prd: "Drafting a PRD",
  escalate: "Escalated to a person",
  resolve: "Marked resolved",
  close_duplicate: "Closed as duplicate",
  forced_stop: "Stopped at a budget limit",
};

const actionText = (a?: string) => (a ? ACTION_TEXT[a] ?? humanize(a) : "");

function AgentMessage({ m, known, onEvidence }: { m: Message; known: Set<string>; onEvidence: (ref: string) => void }) {
  const meta = m.metadata;
  const downgraded = meta.applied_action && meta.next_action && meta.applied_action !== meta.next_action;
  return (
    <article className="flex gap-3" aria-label="Agent message">
      <span className="mt-0.5 inline-flex size-6 shrink-0 items-center justify-center rounded-full bg-teal-soft">
        <img src="/favicon.svg" alt="" className="size-3.5" />
      </span>
      <div className="min-w-0 flex-1">
        <header className="flex flex-wrap items-center gap-2 text-xs">
          <span className="font-medium text-ink">ResolveIQ agent</span>
          <time className="text-faint" dateTime={m.created_at} title={new Date(m.created_at).toLocaleString()}>{relativeTime(m.created_at)}</time>
          {meta.applied_action && <Badge tone={meta.applied_action === "escalate" ? "rose" : "neutral"}>{actionText(meta.applied_action)}</Badge>}
        </header>
        <div className="prose-msg mt-1 text-[13.5px] text-ink">
          <EvidenceText text={m.content} known={known} onOpen={onEvidence} />
        </div>
        {(meta.decision_summary || downgraded || meta.warnings?.length) && (
          <div className="mt-2 max-w-[68ch] space-y-1.5 border-l-2 border-line pl-3 text-xs text-muted">
            {meta.decision_summary && (
              <p><span className="font-medium text-ink">Decision.</span> <EvidenceText text={meta.decision_summary} known={known} onOpen={onEvidence} /></p>
            )}
            {downgraded && (
              <p>
                The agent proposed “{actionText(meta.next_action)}”; the backend rules applied “{actionText(meta.applied_action)}” instead.
              </p>
            )}
            {meta.warnings?.map((w, i) => (
              <p key={i} className="flex gap-1.5 text-amber"><TriangleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden />{w}</p>
            ))}
          </div>
        )}
      </div>
    </article>
  );
}

function UserMessage({ m, known, onEvidence }: { m: Message; known: Set<string>; onEvidence: (ref: string) => void }) {
  return (
    <article className="flex gap-3" aria-label={`Message from ${shortName(m.author?.display_name)}`}>
      <Avatar name={m.author?.display_name} className="mt-0.5" />
      <div className="min-w-0 flex-1">
        <header className="flex items-center gap-2 text-xs">
          <span className="font-medium text-ink">{shortName(m.author?.display_name)}</span>
          <time className="text-faint" dateTime={m.created_at} title={new Date(m.created_at).toLocaleString()}>{relativeTime(m.created_at)}</time>
        </header>
        <div className="prose-msg mt-1 text-[13.5px] text-ink"><EvidenceText text={m.content} known={known} onOpen={onEvidence} /></div>
      </div>
    </article>
  );
}

function SystemMessage({ m }: { m: Message }) {
  const failed = m.metadata.event === "agent_failed";
  return (
    <div className={cn("flex items-start gap-2 rounded-md px-3 py-2 text-xs", failed ? "bg-rose-soft text-rose" : "bg-raised/70 text-muted")} role={failed ? "alert" : undefined}>
      <span className="prose-msg min-w-0 flex-1">{m.content}</span>
      <time className="ml-auto shrink-0 text-faint" dateTime={m.created_at}>{relativeTime(m.created_at)}</time>
    </div>
  );
}

function WorkingIndicator({ ws }: { ws: Workspace }) {
  const run = [...ws.runs].reverse().find((r) => r.status === "running" || r.status === "queued");
  const calls: ToolExecution[] = run ? ws.tool_executions.filter((t) => t.run_id === run.id) : [];
  const last = calls.at(-1);
  return (
    <div className="flex items-center gap-2 rounded-md border border-dashed border-line px-3 py-2 text-xs text-muted" role="status" aria-live="polite">
      <Loader2 className="size-3.5 animate-spin text-teal" aria-hidden />
      {ws.issue.agent_status === "queued" ? (
        "The agent is queued and will pick this up shortly."
      ) : (
        <span>
          The agent is working{calls.length ? `: ${calls.length} tool call${calls.length === 1 ? "" : "s"} so far` : ""}
          {last && <>, latest <span className="font-mono text-[12px]">{last.tool_name}</span> ({last.status})</>}.
        </span>
      )}
    </div>
  );
}

export function Conversation({ ws, canPost, onEvidence }: { ws: Workspace; canPost: boolean; onEvidence: (ref: string) => void }) {
  const known = new Set(ws.evidence.map((e) => e.ref));
  const [draft, setDraft] = useState("");
  const end = useRef<HTMLDivElement>(null);
  const send = useAction(
    (content: string) => api.post(`/issues/${ws.issue.id}/messages`, { content }),
    [["workspace", ws.issue.id], ["issues"]],
  );
  const working = ws.issue.agent_status === "running" || ws.issue.agent_status === "queued";
  const closed = ws.issue.status === "closed";

  useEffect(() => {
    end.current?.scrollIntoView({ block: "nearest" });
  }, [ws.messages.length, working]);

  const submit = (e?: FormEvent) => {
    e?.preventDefault();
    const content = draft.trim();
    if (!content) return;
    send.mutate(content, { onSuccess: () => setDraft("") });
  };

  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) submit();
  };

  return (
    <div className="flex min-h-0 flex-col">
      <div className="space-y-5 px-5 py-5">
        {ws.messages.map((m) =>
          m.author_type === "agent" ? <AgentMessage key={m.id} m={m} known={known} onEvidence={onEvidence} />
            : m.author_type === "system" ? <SystemMessage key={m.id} m={m} />
              : <UserMessage key={m.id} m={m} known={known} onEvidence={onEvidence} />,
        )}
        {working && <WorkingIndicator ws={ws} />}
        <div ref={end} />
      </div>
      {canPost && (
        <form onSubmit={submit} className="sticky bottom-0 border-t border-line bg-surface px-5 py-3">
          {closed ? (
            <p className="text-xs text-muted">This issue is closed. Reopen it to continue the conversation.</p>
          ) : (
            <>
              <label htmlFor="reply" className="sr-only">Reply</label>
              <Textarea
                id="reply"
                rows={3}
                maxLength={8000}
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                onKeyDown={onKey}
                placeholder={working ? "You can reply now; the agent reads it on its next run." : "Answer the agent's questions or add detail"}
              />
              <div className="mt-2 flex items-center justify-between gap-2">
                <span className="text-2xs text-faint"><Kbd>Ctrl</Kbd> + <Kbd>Enter</Kbd> to send</span>
                <Button type="submit" size="sm" variant="primary" loading={send.isPending} disabled={!draft.trim()}><Send /> Send</Button>
              </div>
              <div className="mt-2"><InlineError error={send.error} /></div>
            </>
          )}
        </form>
      )}
    </div>
  );
}
