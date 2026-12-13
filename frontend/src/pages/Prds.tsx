import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { PrdSummary } from "@/lib/types";
import { relativeTime } from "@/lib/utils";
import { PageHeader } from "@/components/domain";
import { EmptyState, QueryView } from "@/components/states";
import { Badge, Mono, Panel } from "@/components/ui/primitives";

const statusTone = { draft: "outline", in_review: "violet", approved: "teal" } as const;
const statusText = { draft: "Draft", in_review: "In review", approved: "Approved" } as const;

export default function Prds() {
  const query = useQuery({ queryKey: ["prds"], queryFn: () => api.get<{ items: PrdSummary[] }>("/prds") });
  return (
    <>
      <PageHeader
        title="Product requirements"
        description="The agent drafts a PRD when an issue turns out to be a new feature or an enhancement. Each revision is a new version; signing one off cuts the tickets."
      />
      <QueryView query={query} what="PRDs">
        {({ items }) =>
          items.length === 0 ? (
            <Panel><EmptyState title="No PRDs yet" body="When the agent classifies an issue as a new feature or enhancement, its draft PRD appears here for review." /></Panel>
          ) : (
            <Panel className="overflow-x-auto">
              <table className="w-full min-w-[680px] text-[13px]">
                <thead>
                  <tr className="border-b border-line text-left text-xs text-muted">
                    <th className="py-2 pl-4 font-medium">PRD</th>
                    <th className="w-24 font-medium">Issue</th>
                    <th className="w-28 font-medium">Status</th>
                    <th className="w-24 font-medium">Version</th>
                    <th className="w-32 font-medium">Conflicts</th>
                    <th className="w-28 pr-4 text-right font-medium">Updated</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((p) => (
                    <tr key={p.id} className="border-b border-line last:border-0 hover:bg-raised/50">
                      <td className="max-w-0 py-2.5 pl-4 pr-3"><Link to={`/app/prds/${p.id}`} className="block truncate font-medium hover:text-teal">{p.title}</Link></td>
                      <td><Link to={`/app/issues/${p.issue_id}`}><Mono className="text-muted hover:text-teal">{p.issue_key}</Mono></Link></td>
                      <td><Badge tone={statusTone[p.status]}>{statusText[p.status]}</Badge></td>
                      <td className="text-xs text-muted">v{p.current_version}{p.approved_version ? `, v${p.approved_version} signed off` : ""}</td>
                      <td className="text-xs">{p.open_conflicts ? <span className="text-amber">{p.open_conflicts} open</span> : <span className="text-muted">None open</span>}</td>
                      <td className="pr-4 text-right text-xs text-muted">{relativeTime(p.updated_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Panel>
          )
        }
      </QueryView>
    </>
  );
}
