import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Columns3, List, Loader2, Plus, Search } from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { Issue, IssueStatus, Label } from "@/lib/types";
import { cn, humanize, relativeTime } from "@/lib/utils";
import { Avatar, IssueKey, LabelBadge, PageHeader, PriorityMark, shortName, StatusBadge } from "@/components/domain";
import { EmptyState, QueryView } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Input, Panel, Select } from "@/components/ui/primitives";

const STATUSES: IssueStatus[] = ["open", "needs_info", "investigating", "awaiting_approval", "escalated", "prd_in_review", "planned", "in_progress", "resolved", "closed"];
const LABELS: Label[] = ["bug", "new_feature", "enhancement", "configuration", "duplicate", "undetermined"];

const COLUMNS: { title: string; statuses: IssueStatus[] }[] = [
  { title: "Intake", statuses: ["open", "needs_info"] },
  { title: "Investigating", statuses: ["investigating", "escalated"] },
  { title: "Waiting for a decision", statuses: ["awaiting_approval", "prd_in_review"] },
  { title: "Delivery", statuses: ["planned", "in_progress"] },
  { title: "Done", statuses: ["resolved", "closed"] },
];

function AgentDot({ status }: { status: Issue["agent_status"] }) {
  if (status === "running" || status === "queued") {
    return <span title={`Agent ${status}`} className="inline-flex text-teal"><Loader2 className="size-3.5 animate-spin" aria-label={`Agent ${status}`} /></span>;
  }
  if (status === "failed") return <span title="Last agent run failed" className="size-2 rounded-full bg-rose" aria-label="Agent run failed" />;
  return null;
}

function useDebounced<T>(value: T, ms = 250): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

export default function IssueBoard() {
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  const [text, setText] = useState(params.get("q") ?? "");
  const q = useDebounced(text);
  const view = params.get("view") === "board" ? "board" : "list";
  const status = params.get("status") ?? "";
  const classification = params.get("classification") ?? "";
  const mine = params.get("mine") === "true";

  const set = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  };

  useEffect(() => {
    if ((params.get("q") ?? "") !== q) set("q", q);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q]);

  const filters = { status: view === "board" ? "" : status, classification, q, mine: mine || undefined };
  const query = useQuery({
    queryKey: ["issues", filters],
    queryFn: () => api.get<{ items: Issue[] }>("/issues", filters),
    refetchInterval: 15_000,
  });

  const filtered = !!(status || classification || q || mine);

  return (
    <>
      <PageHeader
        title="Issues"
        description={can("issues:read_all") ? "Every request in the organisation." : "Requests you have raised."}
        actions={<Button asChild variant="primary"><Link to="/app/new"><Plus /> New issue</Link></Button>}
      />
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <div className="relative w-full sm:w-64">
          <Search className="pointer-events-none absolute left-2.5 top-2 size-4 text-faint" aria-hidden />
          <Input aria-label="Search issues" placeholder="Search title and description" className="pl-8" value={text} onChange={(e) => setText(e.target.value)} />
        </div>
        {view === "list" && (
          <Select aria-label="Status" className="w-44" value={status} onChange={(e) => set("status", e.target.value)}>
            <option value="">Any status</option>
            {STATUSES.map((s) => <option key={s} value={s}>{humanize(s)}</option>)}
          </Select>
        )}
        <Select aria-label="Classification" className="w-40" value={classification} onChange={(e) => set("classification", e.target.value)}>
          <option value="">Any label</option>
          {LABELS.map((l) => <option key={l} value={l}>{l === "new_feature" ? "New feature" : humanize(l)}</option>)}
        </Select>
        {can("issues:read_all") && (
          <label className="flex items-center gap-1.5 text-xs text-muted">
            <input type="checkbox" checked={mine} onChange={(e) => set("mine", e.target.checked ? "true" : "")} className="accent-[var(--teal)]" />
            Raised by me
          </label>
        )}
        <div className="ml-auto flex rounded-md border border-line p-0.5" role="group" aria-label="View">
          <Button size="sm" variant="ghost" className={cn(view === "list" && "bg-raised text-ink")} aria-pressed={view === "list"} onClick={() => set("view", "")}><List /> List</Button>
          <Button size="sm" variant="ghost" className={cn(view === "board" && "bg-raised text-ink")} aria-pressed={view === "board"} onClick={() => set("view", "board")}><Columns3 /> Board</Button>
        </div>
      </div>

      <QueryView query={query} what="issues">
        {({ items }) => {
          if (items.length === 0) {
            return (
              <Panel>
                <EmptyState
                  title={filtered ? "No issues match these filters" : "No issues yet"}
                  body={filtered ? "Try a different status or label, or clear the search." : "Raised issues appear here as soon as they're submitted."}
                  action={filtered ? <Button size="sm" onClick={() => { setText(""); setParams({}, { replace: true }); }}>Clear filters</Button> : undefined}
                />
              </Panel>
            );
          }
          return view === "board" ? <Board items={items} /> : <IssueTable items={items} />;
        }}
      </QueryView>
    </>
  );
}

function IssueTable({ items }: { items: Issue[] }) {
  return (
    <Panel className="overflow-x-auto">
      <table className="w-full min-w-[760px] text-[13px]">
        <thead>
          <tr className="border-b border-line text-left text-xs text-muted">
            <th className="w-12 py-2 pl-4 font-medium"><span className="sr-only">Priority</span></th>
            <th className="w-24 font-medium">Key</th>
            <th className="font-medium">Title</th>
            <th className="w-28 font-medium">Label</th>
            <th className="w-40 font-medium">Status</th>
            <th className="w-36 font-medium">Requester</th>
            <th className="w-28 pr-4 text-right font-medium">Updated</th>
          </tr>
        </thead>
        <tbody>
          {items.map((i) => (
            <tr key={i.id} className="border-b border-line last:border-0 hover:bg-raised/50">
              <td className="py-2 pl-4"><PriorityMark priority={i.priority} /></td>
              <td><IssueKey id={i.id} issueKey={i.key} /></td>
              <td className="max-w-0 pr-3">
                <span className="flex items-center gap-2">
                  <Link to={`/app/issues/${i.id}`} className="truncate hover:text-teal">{i.title}</Link>
                  <AgentDot status={i.agent_status} />
                  {i.reopen_count > 0 && <span className="shrink-0 text-2xs text-amber">reopened ×{i.reopen_count}</span>}
                </span>
              </td>
              <td><LabelBadge label={i.classification} /></td>
              <td><StatusBadge status={i.status} /></td>
              <td>
                <span className="flex items-center gap-1.5 text-xs text-muted">
                  <Avatar name={i.requester?.display_name} className="size-5" /> <span className="truncate">{shortName(i.requester?.display_name)}</span>
                </span>
              </td>
              <td className="pr-4 text-right text-xs text-muted">{relativeTime(i.updated_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Panel>
  );
}

function Board({ items }: { items: Issue[] }) {
  return (
    <div className="grid gap-3 overflow-x-auto pb-2 md:grid-cols-5">
      {COLUMNS.map((col) => {
        const cards = items.filter((i) => col.statuses.includes(i.status));
        return (
          <section key={col.title} className="min-w-56 rounded-[10px] bg-raised/60 p-2" aria-label={col.title}>
            <h2 className="flex items-center justify-between px-1.5 pb-2 pt-1 text-xs font-medium text-muted">
              {col.title} <span className="tabular-nums">{cards.length}</span>
            </h2>
            <ul className="space-y-2">
              {cards.map((i) => (
                <li key={i.id}>
                  <Link to={`/app/issues/${i.id}`} className="block rounded-lg border border-line bg-surface p-3 hover:border-line-strong">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-[12px] text-muted">{i.key}</span>
                      <span className="flex items-center gap-2"><AgentDot status={i.agent_status} /><PriorityMark priority={i.priority} /></span>
                    </div>
                    <p className="mt-1.5 line-clamp-2 text-[13px] leading-snug">{i.title}</p>
                    <div className="mt-2 flex flex-wrap items-center gap-1.5">
                      <LabelBadge label={i.classification} />
                      <StatusBadge status={i.status} />
                    </div>
                  </Link>
                </li>
              ))}
              {cards.length === 0 && <li className="px-1.5 py-3 text-xs text-faint">Nothing here</li>}
            </ul>
          </section>
        );
      })}
    </div>
  );
}
