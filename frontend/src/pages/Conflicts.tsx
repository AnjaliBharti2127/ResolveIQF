import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { useAction } from "@/lib/queries";
import type { Conflict } from "@/lib/types";
import { cn, humanize, relativeTime } from "@/lib/utils";
import { PageHeader, shortName } from "@/components/domain";
import { EmptyState, InlineError, QueryView } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Dialog, Tabs, TabsList, TabsTrigger } from "@/components/ui/overlays";
import { Badge, Field, Mono, Panel, Textarea } from "@/components/ui/primitives";

function ResolveDialog({ c, onClose }: { c: Conflict; onClose: () => void }) {
  const [chosen, setChosen] = useState("");
  const [resolution, setResolution] = useState("");
  const resolve = useAction(
    () => api.post(`/conflicts/${c.id}/resolve`, { resolution, chosen_statement: chosen || undefined }),
    [["conflicts"], ["prd", c.prd_id], ["metrics"]],
  );
  return (
    <Dialog
      open
      wide
      onOpenChange={(o) => !o && onClose()}
      title={`Resolve conflict${c.requirement_key ? ` on ${c.requirement_key}` : ""}`}
      description="Your decision becomes an agreed requirement. A new PRD version is written with it, and the agent will not override it in later revisions."
      footer={<>
        <Button variant="ghost" onClick={onClose}>Cancel</Button>
        <Button variant="primary" disabled={resolution.trim().length < 3} loading={resolve.isPending} onClick={() => resolve.mutate(undefined, { onSuccess: onClose })}>Record decision</Button>
      </>}
    >
      <div className="space-y-4">
        <p className="text-[13px]">{c.description}</p>
        <div>
          <p className="mb-1.5 text-xs font-medium">Pick a position to start from (optional)</p>
          <div className="space-y-2">
            {c.positions.map((p, i) => (
              <button key={i} type="button" onClick={() => setChosen(p.position)}
                className={cn("block w-full rounded-md border px-3 py-2 text-left text-xs", chosen === p.position ? "border-teal bg-teal-soft" : "border-line hover:border-line-strong")}>
                <span className="text-muted">{p.stakeholder ?? humanize(p.source)}</span>
                <span className="mt-0.5 block text-[13px] text-ink">{p.position}</span>
              </button>
            ))}
          </div>
        </div>
        <Field label="Agreed requirement text" htmlFor="cf-chosen" hint="What the requirement will say from now on. Leave empty if the decision doesn't change its wording.">
          <Textarea id="cf-chosen" rows={3} value={chosen} onChange={(e) => setChosen(e.target.value)} maxLength={2000} />
        </Field>
        <Field label="Decision and reason" htmlFor="cf-res" hint="Recorded in the PRD's decision log and the audit trail.">
          <Textarea id="cf-res" rows={3} value={resolution} onChange={(e) => setResolution(e.target.value)} maxLength={2000} />
        </Field>
        <InlineError error={resolve.error} />
      </div>
    </Dialog>
  );
}

export default function Conflicts() {
  const [status, setStatus] = useState("open");
  const [resolving, setResolving] = useState<Conflict | null>(null);
  const query = useQuery({
    queryKey: ["conflicts", status],
    queryFn: () => api.get<{ items: Conflict[]; can_resolve: boolean }>("/conflicts", { status }),
  });
  return (
    <>
      <PageHeader
        title="Requirement conflicts"
        description="Raised when stakeholders want incompatible things, or when a revision would contradict something already agreed. A PRD can't be signed off while it has open conflicts."
      />
      <Tabs value={status} onValueChange={setStatus}>
        <TabsList className="mb-4">
          <TabsTrigger value="open">Open</TabsTrigger>
          <TabsTrigger value="resolved">Resolved</TabsTrigger>
        </TabsList>
      </Tabs>
      <QueryView query={query} what="conflicts">
        {({ items, can_resolve }) =>
          items.length === 0 ? (
            <Panel><EmptyState title={status === "open" ? "No open conflicts" : "No resolved conflicts yet"} body={status === "open" ? "Nothing is blocking a sign-off." : undefined} /></Panel>
          ) : (
            <ul className="space-y-3">
              {items.map((c) => (
                <li key={c.id}>
                  <Panel className="px-4 py-3.5">
                    <div className="flex flex-wrap items-center gap-2 text-xs">
                      {c.requirement_key && <Mono className="font-medium">{c.requirement_key}</Mono>}
                      <Link to={`/app/prds/${c.prd_id}`} className="text-muted hover:text-teal">{c.prd_title ?? "PRD"}</Link>
                      <Badge tone={c.detected_by === "guard" ? "violet" : "neutral"}>{c.detected_by === "guard" ? "Contradicts an agreed decision" : "Raised by the agent"}</Badge>
                      <span className="ml-auto text-faint">{relativeTime(c.created_at)}</span>
                    </div>
                    <p className="mt-2 text-[13px]">{c.description}</p>
                    <div className="mt-3 grid gap-2 md:grid-cols-2">
                      {c.positions.map((p, i) => (
                        <div key={i} className="rounded-md bg-raised/70 px-3 py-2 text-xs">
                          <p className="text-muted">{p.stakeholder ?? humanize(p.source)}</p>
                          <p className="mt-0.5 text-[13px] text-ink">{p.position}</p>
                        </div>
                      ))}
                    </div>
                    {c.status === "resolved" ? (
                      <p className="mt-3 text-xs text-muted">
                        Resolved by {shortName(c.resolved_by?.display_name)} {relativeTime(c.resolved_at)}: <span className="text-ink">{c.resolution}</span>
                      </p>
                    ) : can_resolve ? (
                      <div className="mt-3 flex justify-end"><Button size="sm" variant="primary" onClick={() => setResolving(c)}>Resolve</Button></div>
                    ) : (
                      <p className="mt-3 text-xs text-muted">A product manager resolves this.</p>
                    )}
                  </Panel>
                </li>
              ))}
            </ul>
          )
        }
      </QueryView>
      {resolving && <ResolveDialog c={resolving} onClose={() => setResolving(null)} />}
    </>
  );
}
