import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { Approval, Issue, IssueStatus, Label } from "@/lib/types";
import { cn, humanize, relativeTime, usd } from "@/lib/utils";
import { BarList, DailyIssuesChart, fillDays, type DailyPoint } from "@/components/charts";
import { IssueKey, LabelBadge, PageHeader, StatusBadge } from "@/components/domain";
import { EmptyState, QueryView } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Panel, PanelHeader, Skeleton } from "@/components/ui/primitives";

interface OverviewMetrics {
  by_status: { status: IssueStatus; count: number }[];
  by_classification: { classification: Label | "unclassified"; count: number }[];
  issues_per_day: DailyPoint[];
  pending_approvals: number;
  open_conflicts: number;
  blocked_tickets: number;
  tickets_by_status: { status: string; count: number }[];
  prds_by_status: { status: string; count: number }[];
  followups_sent: number;
  reopened: number;
  agent: { runs: number; failed_runs: number; avg_run_seconds: number; total_cost_usd: number; total_tokens: number };
  spend_today_usd: number;
}

const STATUS_ORDER: IssueStatus[] = [
  "open", "needs_info", "investigating", "awaiting_approval", "escalated", "prd_in_review", "planned", "in_progress", "resolved", "closed",
];

const labelName = (l: string) => (l === "new_feature" ? "New feature" : humanize(l));

function Figure({ label, value, sub, to, tone }: { label: string; value: ReactNode; sub?: ReactNode; to?: string; tone?: "attention" }) {
  const body = (
    <>
      <p className="text-xs text-muted">{label}</p>
      <p className={cn("mt-1 text-2xl font-semibold tabular-nums tracking-[-0.02em]", tone === "attention" && "text-amber")}>{value}</p>
      {sub && <p className="mt-0.5 text-xs text-muted">{sub}</p>}
    </>
  );
  const cls = "block px-4 py-3.5";
  return to ? <Link to={to} className={cn(cls, "hover:bg-raised/60")}>{body}</Link> : <div className={cls}>{body}</div>;
}

function StaffOverview() {
  const query = useQuery({ queryKey: ["metrics", "overview"], queryFn: () => api.get<OverviewMetrics>("/metrics/overview"), refetchInterval: 30_000 });
  return (
    <QueryView query={query} what="the overview" loading={<OverviewSkeleton />}>
      {(m) => {
        const statusCounts = new Map(m.by_status.map((s) => [s.status, s.count]));
        const totalIssues = m.by_status.reduce((n, s) => n + s.count, 0);
        return (
          <div className="space-y-4">
            <Panel className="grid grid-cols-2 divide-line sm:grid-cols-3 lg:grid-cols-6 lg:divide-x [&>*]:border-line max-lg:[&>*]:border-b">
              <Figure label="Waiting for approval" value={m.pending_approvals} to="/app/approvals" tone={m.pending_approvals ? "attention" : undefined} />
              <Figure label="Open PRD conflicts" value={m.open_conflicts} to="/app/conflicts" tone={m.open_conflicts ? "attention" : undefined} />
              <Figure label="Blocked tickets" value={m.blocked_tickets} sub={`${m.tickets_by_status.reduce((n, t) => n + t.count, 0)} tickets in all`} />
              <Figure label="Agent runs" value={m.agent.runs} sub={m.agent.failed_runs ? `${m.agent.failed_runs} failed` : "none failed"} />
              <Figure label="Model spend today" value={usd(m.spend_today_usd)} sub={`${usd(m.agent.total_cost_usd)} all time`} />
              <Figure label="Reopened issues" value={m.reopened} sub={`${m.followups_sent} follow-ups sent`} />
            </Panel>

            <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]">
              <Panel>
                <PanelHeader title="Issues raised, last 30 days" description="Bars show how many issues were raised each day and how many of those are resolved now." />
                <div className="p-4"><DailyIssuesChart data={fillDays(m.issues_per_day)} /></div>
              </Panel>
              <Panel>
                <PanelHeader title="Classification" description={`${totalIssues} issue${totalIssues === 1 ? "" : "s"}, current label`} />
                <div className="p-4">
                  <BarList rows={[...m.by_classification].sort((a, b) => b.count - a.count).map((c) => ({ label: labelName(c.classification), value: c.count }))} />
                </div>
              </Panel>
            </div>

            <div className="grid gap-4 md:grid-cols-3">
              <Panel>
                <PanelHeader title="Where issues are" actions={<Link to="/app/issues" className="text-xs text-teal hover:underline">Open board</Link>} />
                <ul className="divide-y divide-line">
                  {STATUS_ORDER.filter((s) => statusCounts.get(s)).map((s) => (
                    <li key={s}>
                      <Link to={`/app/issues?status=${s}`} className="flex items-center justify-between px-4 py-2 text-xs hover:bg-raised/60">
                        <StatusBadge status={s} /> <span className="font-medium tabular-nums">{statusCounts.get(s)}</span>
                      </Link>
                    </li>
                  ))}
                  {totalIssues === 0 && <li className="px-4 py-6 text-center text-xs text-muted">No issues yet.</li>}
                </ul>
              </Panel>
              <Panel>
                <PanelHeader title="Delivery" description="PRDs and the tickets cut from approved versions" />
                {m.prds_by_status.length + m.tickets_by_status.length === 0 ? (
                  <p className="px-4 py-8 text-center text-xs text-muted">No PRDs yet. They appear when the agent classifies an issue as a new feature or enhancement.</p>
                ) : (
                  <div className="space-y-4 p-4">
                    {m.prds_by_status.length > 0 && <BarList rows={m.prds_by_status.map((p) => ({ label: `PRD ${humanize(p.status).toLowerCase()}`, value: p.count }))} />}
                    {m.tickets_by_status.length > 0 && <BarList rows={m.tickets_by_status.map((t) => ({ label: `Ticket ${humanize(t.status).toLowerCase()}`, value: t.count }))} />}
                  </div>
                )}
              </Panel>
              <Panel>
                <PanelHeader title="Agent usage" description="Totals from recorded runs and model calls" />
                <dl className="grid grid-cols-2 gap-x-4 gap-y-3 p-4 text-xs">
                  <div><dt className="text-muted">Average run</dt><dd className="mt-0.5 text-base font-semibold tabular-nums">{m.agent.avg_run_seconds}s</dd></div>
                  <div><dt className="text-muted">Tokens</dt><dd className="mt-0.5 text-base font-semibold tabular-nums">{m.agent.total_tokens.toLocaleString()}</dd></div>
                  <div><dt className="text-muted">Failed runs</dt><dd className="mt-0.5 text-base font-semibold tabular-nums">{m.agent.failed_runs}</dd></div>
                  <div><dt className="text-muted">Total cost</dt><dd className="mt-0.5 text-base font-semibold tabular-nums">{usd(m.agent.total_cost_usd)}</dd></div>
                  <div className="col-span-2"><Link to="/app/evals" className="text-teal hover:underline">Tool and model breakdown</Link></div>
                </dl>
              </Panel>
            </div>
          </div>
        );
      }}
    </QueryView>
  );
}

function OverviewSkeleton() {
  return (
    <div className="space-y-4" role="status" aria-label="Loading">
      <Skeleton className="h-20 w-full" />
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]"><Skeleton className="h-72" /><Skeleton className="h-72" /></div>
    </div>
  );
}

function RequesterOverview() {
  const issues = useQuery({ queryKey: ["issues", { mine: true }], queryFn: () => api.get<{ items: Issue[] }>("/issues", { mine: true }) });
  const approvals = useQuery({ queryKey: ["approvals", "pending"], queryFn: () => api.get<{ items: Approval[] }>("/approvals", { status: "pending" }) });
  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_20rem]">
      <Panel>
        <PanelHeader title="Your requests" />
        <QueryView query={issues} what="your requests">
          {({ items }) =>
            items.length === 0 ? (
              <EmptyState
                title="You haven't raised anything yet"
                body="Describe what's going wrong or what you need, in your own words. The agent will ask for anything it's missing."
                action={<Button asChild variant="primary"><Link to="/app/new"><Plus /> Raise a request</Link></Button>}
              />
            ) : (
              <ul className="divide-y divide-line">
                {items.map((i) => (
                  <li key={i.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2.5">
                    <IssueKey id={i.id} issueKey={i.key} />
                    <Link to={`/app/issues/${i.id}`} className="min-w-0 flex-1 truncate text-[13px] hover:text-teal max-sm:basis-[calc(100%-4rem)]">{i.title}</Link>
                    <LabelBadge label={i.classification} />
                    <StatusBadge status={i.status} />
                    <span className="text-xs text-muted sm:w-24 sm:text-right">{relativeTime(i.updated_at)}</span>
                  </li>
                ))}
              </ul>
            )
          }
        </QueryView>
      </Panel>
      <Panel>
        <PanelHeader title="Waiting on someone" description="Approvals open on your requests" />
        <QueryView query={approvals} what="approvals">
          {({ items }) =>
            items.length === 0 ? <p className="px-4 py-6 text-center text-xs text-muted">Nothing is waiting for approval.</p> : (
              <ul className="divide-y divide-line">
                {items.map((a) => (
                  <li key={a.id} className="px-4 py-2.5 text-xs">
                    <p className="text-[13px]">{a.summary}</p>
                    <p className="mt-0.5 text-muted">{a.issue_key} needs a {a.required_roles.map(humanize).join(" or ").toLowerCase()}</p>
                  </li>
                ))}
              </ul>
            )
          }
        </QueryView>
      </Panel>
    </div>
  );
}

export default function Overview() {
  const { me, can } = useAuth();
  const staff = can("metrics:read");
  return (
    <>
      <PageHeader
        title={`Good to see you, ${me?.user.display_name.split(" ")[0] ?? ""}`}
        description={staff ? `What needs attention in ${me?.org.name}.` : "Track what you've raised and answer the agent's questions."}
        actions={<Button asChild variant="primary"><Link to="/app/new"><Plus /> New issue</Link></Button>}
      />
      {staff ? <StaffOverview /> : <RequesterOverview />}
    </>
  );
}
