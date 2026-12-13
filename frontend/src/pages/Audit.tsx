import { useState } from "react";
import { Link } from "react-router-dom";
import { useInfiniteQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { AuditEvent } from "@/lib/types";
import { dateTime, humanize } from "@/lib/utils";
import { PageHeader, shortName } from "@/components/domain";
import { EmptyState, ErrorState, LoadingRows } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Badge, Input, Mono, Panel, Select } from "@/components/ui/primitives";
import { JsonBlock } from "@/components/workspace/CasePanel";

const PAGE = 100;
const ACTION_PREFIXES = ["issue.", "classification.", "agent.", "approval.", "pull_request.", "prd.", "conflict.", "ticket.", "knowledge.", "member.", "org.", "sandbox.", "ai_feedback."];

export default function Audit() {
  const [action, setAction] = useState("");
  const [actorType, setActorType] = useState("");
  const [custom, setCustom] = useState("");
  const filters = { action: custom.trim() || action, actor_type: actorType };

  const query = useInfiniteQuery({
    queryKey: ["audit", filters],
    queryFn: ({ pageParam }) => api.get<{ items: AuditEvent[] }>("/audit", { ...filters, before_id: pageParam, limit: PAGE }),
    initialPageParam: undefined as number | undefined,
    getNextPageParam: (last) => (last.items.length === PAGE ? last.items[last.items.length - 1].id : undefined),
  });
  const rows = query.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <>
      <PageHeader
        title="Audit log"
        description="Append-only record of consequential actions: classifications, approvals, pull requests, PRD sign-offs, role and setting changes. Newest first. Individual tool calls, including refused ones, are on each issue's timeline."
      />
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <Select aria-label="Action" className="w-44" value={action} onChange={(e) => { setAction(e.target.value); setCustom(""); }}>
          <option value="">All actions</option>
          {ACTION_PREFIXES.map((a) => <option key={a} value={a}>{humanize(a.replace(".", ""))}</option>)}
        </Select>
        <Input aria-label="Action starts with" placeholder="Action starts with, e.g. approval.decided" className="w-64" value={custom} onChange={(e) => setCustom(e.target.value)} />
        <Select aria-label="Actor" className="w-36" value={actorType} onChange={(e) => setActorType(e.target.value)}>
          <option value="">Any actor</option>
          <option value="user">People</option>
          <option value="agent">Agent</option>
          <option value="system">System</option>
        </Select>
      </div>
      {query.isLoading ? <Panel><LoadingRows rows={8} /></Panel> : query.error ? (
        <Panel><ErrorState error={query.error} what="the audit log" onRetry={() => query.refetch()} /></Panel>
      ) : rows.length === 0 ? (
        <Panel><EmptyState title="No audit events match" /></Panel>
      ) : (
        <Panel className="overflow-x-auto">
          <table className="w-full min-w-[760px] text-xs">
            <thead>
              <tr className="border-b border-line text-left text-muted">
                <th className="w-40 py-2 pl-4 font-medium">When</th>
                <th className="w-36 font-medium">Actor</th>
                <th className="font-medium">Action</th>
                <th className="w-28 font-medium">Issue</th>
                <th className="w-80 pr-4 font-medium">Details</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((e) => (
                <tr key={e.id} className="border-b border-line align-top last:border-0">
                  <td className="whitespace-nowrap py-2 pl-4 text-muted">{dateTime(e.created_at)}</td>
                  <td>
                    {e.actor_type === "user" ? shortName(e.actor_name) : <Badge tone={e.actor_type === "agent" ? "teal" : "neutral"}>{humanize(e.actor_type)}</Badge>}
                  </td>
                  <td><Mono>{e.action}</Mono><span className="block text-faint">{humanize(e.entity_type)}</span></td>
                  <td>{e.issue_id ? <Link to={`/app/issues/${e.issue_id}`} className="text-teal hover:underline">Open</Link> : <span className="text-faint">None</span>}</td>
                  <td className="pr-4">
                    {Object.keys(e.details ?? {}).length === 0 ? <span className="text-faint">None</span> : (
                      <details><summary className="cursor-pointer truncate text-muted">{Object.keys(e.details).join(", ")}</summary><JsonBlock value={e.details} className="mt-1" /></details>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="flex items-center justify-between border-t border-line px-4 py-2.5 text-xs text-muted">
            <span>{rows.length} events shown</span>
            {query.hasNextPage ? <Button size="sm" loading={query.isFetchingNextPage} onClick={() => query.fetchNextPage()}>Load older</Button> : <span>End of the log</span>}
          </div>
        </Panel>
      )}
    </>
  );
}
