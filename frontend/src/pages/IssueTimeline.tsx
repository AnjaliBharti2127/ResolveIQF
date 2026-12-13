import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, Bot, MessageSquare, ScrollText, Wrench } from "lucide-react";
import { api } from "@/lib/api";
import type { AuditEvent, Issue, Message, ToolExecution } from "@/lib/types";
import { cn, dateTime, humanize } from "@/lib/utils";
import { PageHeader, shortName } from "@/components/domain";
import { EmptyState, QueryView } from "@/components/states";
import { Badge, Mono, Panel } from "@/components/ui/primitives";
import { JsonBlock } from "@/components/workspace/CasePanel";

type Item =
  | { type: "message"; at: string; data: Message }
  | { type: "audit"; at: string; data: AuditEvent }
  | { type: "tool"; at: string; data: ToolExecution };

const KINDS = [
  { key: "message", label: "Messages" },
  { key: "audit", label: "Decisions and changes" },
  { key: "tool", label: "Tool calls" },
] as const;

function ItemBody({ item }: { item: Item }) {
  if (item.type === "message") {
    const m = item.data;
    const who = m.author_type === "agent" ? "Agent" : m.author_type === "system" ? "System" : shortName(m.author?.display_name);
    return (
      <>
        <p className="text-xs font-medium">{who} wrote</p>
        <p className="prose-msg mt-1 line-clamp-4 text-[13px] text-ink">{m.content}</p>
        {m.metadata.decision_summary && <p className="mt-1 text-xs text-muted">Decision: {m.metadata.decision_summary}</p>}
      </>
    );
  }
  if (item.type === "audit") {
    const a = item.data;
    const actor = a.actor_type === "agent" ? "Agent" : a.actor_type === "system" ? "System" : "A person";
    const details = Object.keys(a.details ?? {}).length > 0;
    return (
      <>
        <p className="text-xs"><span className="font-medium">{actor}</span> <Mono className="text-muted">{a.action}</Mono></p>
        {details && (
          <details className="mt-1 text-xs"><summary className="cursor-pointer text-muted">Details</summary><JsonBlock value={a.details} className="mt-1" /></details>
        )}
      </>
    );
  }
  const t = item.data;
  return (
    <>
      <p className="flex flex-wrap items-center gap-2 text-xs">
        <Mono>{t.tool_name}</Mono>
        <Badge tone={t.status === "succeeded" ? "teal" : t.status === "denied" ? "amber" : "rose"}>{t.status}</Badge>
        <span className="text-faint">{t.duration_ms} ms, {t.actor_type}</span>
      </p>
      {t.denial_reason && <p className="mt-1 text-xs text-amber">Refused: {t.denial_reason}</p>}
      <details className="mt-1 text-xs">
        <summary className="cursor-pointer text-muted">Input and output</summary>
        <JsonBlock value={t.input} className="mt-1" />
        <JsonBlock value={t.error ?? t.output} className="mt-1" />
      </details>
    </>
  );
}

const icon = (item: Item) =>
  item.type === "tool" ? <Wrench /> : item.type === "audit" ? <ScrollText /> : item.data.author_type === "agent" ? <Bot /> : <MessageSquare />;

export default function IssueTimeline() {
  const { id = "" } = useParams();
  const [shown, setShown] = useState<Set<string>>(new Set(["message", "audit", "tool"]));
  const issue = useQuery({ queryKey: ["issue", id], queryFn: () => api.get<Issue>(`/issues/${id}`) });
  const query = useQuery({ queryKey: ["timeline", id], queryFn: () => api.get<{ items: Item[] }>(`/issues/${id}/timeline`) });

  const toggle = (k: string) => setShown((s) => {
    const n = new Set(s);
    if (n.has(k)) n.delete(k);
    else n.add(k);
    return n;
  });

  return (
    <div className="mx-auto max-w-3xl">
      <Link to={`/app/issues/${id}`} className="inline-flex items-center gap-1 text-xs text-muted hover:text-ink"><ArrowLeft className="size-3.5" /> Back to the issue</Link>
      <PageHeader
        title={issue.data ? <><Mono className="mr-2 text-base text-muted">{issue.data.key}</Mono>Timeline</> : "Timeline"}
        description="Everything that happened on this issue in order: messages, recorded decisions and every tool call, including refused ones."
      />
      <div className="mb-3 flex flex-wrap gap-2" role="group" aria-label="Show">
        {KINDS.map((k) => (
          <label key={k.key} className={cn("flex cursor-pointer items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs", shown.has(k.key) ? "border-teal/50 bg-teal-soft text-teal" : "border-line text-muted")}>
            <input type="checkbox" className="sr-only" checked={shown.has(k.key)} onChange={() => toggle(k.key)} />
            {k.label}
          </label>
        ))}
      </div>
      <QueryView query={query} what="the timeline">
        {({ items }) => {
          const visible = items.filter((x) => shown.has(x.type));
          if (visible.length === 0) return <Panel><EmptyState title="Nothing to show" body="Turn on another kind of event above." /></Panel>;
          return (
            <ol className="relative space-y-3 border-l border-line pl-6">
              {visible.map((item, n) => (
                <li key={`${item.type}-${"id" in item.data ? item.data.id : n}`} className="relative">
                  <span className="absolute -left-[35px] top-2 flex size-[22px] items-center justify-center rounded-full border border-line bg-surface text-muted [&_svg]:size-3">
                    {icon(item)}
                  </span>
                  <Panel className="px-3.5 py-2.5">
                    <time className="float-right ml-2 text-2xs text-faint" dateTime={item.at}>{dateTime(item.at)}</time>
                    <span className="sr-only">{humanize(item.type)}</span>
                    <ItemBody item={item} />
                  </Panel>
                </li>
              ))}
            </ol>
          );
        }}
      </QueryView>
    </div>
  );
}
