import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Check, X } from "lucide-react";
import { api } from "@/lib/api";
import { useAction } from "@/lib/queries";
import type { Approval } from "@/lib/types";
import { humanize, relativeTime } from "@/lib/utils";
import { PageHeader, shortName } from "@/components/domain";
import { EmptyState, InlineError, QueryView } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Dialog, Tabs, TabsList, TabsTrigger } from "@/components/ui/overlays";
import { Badge, Field, Mono, Panel, Textarea } from "@/components/ui/primitives";

const KIND: Record<Approval["kind"], { title: string; effect: string }> = {
  create_pull_request: {
    title: "Open a pull request",
    effect: "Approving opens a pull request on the configured GitHub repository. Nothing is merged automatically.",
  },
  prd_signoff: {
    title: "Sign off a PRD",
    effect: "Approving records this version as agreed and cuts implementation tickets from it. A newer version since submission makes the approval fail.",
  },
  policy_exception: {
    title: "Policy exception",
    effect: "Approving re-runs the agent with your decision and note. It does not loosen the policy gate: actions the gate refuses stay refused.",
  },
};

function subjectLink(a: Approval) {
  if (a.kind === "prd_signoff") return `/app/prds/${a.subject_id}`;
  return a.issue_id ? `/app/issues/${a.issue_id}` : null;
}

function DecideDialog({ a, approve, onClose }: { a: Approval; approve: boolean; onClose: () => void }) {
  const [note, setNote] = useState("");
  const decide = useAction(
    () => api.post(`/approvals/${a.id}/decision`, { approve, note: note || undefined }),
    [["approvals"], ["metrics"], ["workspace"], ["prd"], ["notifications"]],
  );
  return (
    <Dialog
      open
      onOpenChange={(o) => !o && onClose()}
      title={approve ? "Approve" : "Reject"}
      description={approve ? KIND[a.kind].effect : "The agent is told it was rejected, with your note, and works out what to do next."}
      footer={<>
        <Button variant="ghost" onClick={onClose}>Cancel</Button>
        <Button variant={approve ? "primary" : "danger"} loading={decide.isPending} disabled={!approve && note.trim().length < 3}
          onClick={() => decide.mutate(undefined, { onSuccess: onClose })}>
          {approve ? "Approve" : "Reject"}
        </Button>
      </>}
    >
      <p className="mb-3 text-[13px]">{a.summary}</p>
      <Field label={approve ? "Note (optional)" : "Why are you rejecting it?"} htmlFor="ap-note">
        <Textarea id="ap-note" rows={3} value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000} />
      </Field>
      <div className="mt-3"><InlineError error={decide.error} /></div>
    </Dialog>
  );
}

export default function Approvals() {
  const [tab, setTab] = useState("pending");
  const [deciding, setDeciding] = useState<{ a: Approval; approve: boolean } | null>(null);
  const query = useQuery({
    queryKey: ["approvals", tab],
    queryFn: () => api.get<{ items: Approval[] }>("/approvals", { status: tab === "pending" ? "pending" : "approved,rejected,cancelled" }),
    refetchInterval: 20_000,
  });
  return (
    <>
      <PageHeader
        title="Approvals"
        description="Consequential actions the agent or a colleague asked for. Each kind can only be decided by the roles shown; the backend enforces it, not the button."
      />
      <Tabs value={tab} onValueChange={setTab}>
        <TabsList className="mb-4">
          <TabsTrigger value="pending">Waiting</TabsTrigger>
          <TabsTrigger value="decided">Decided</TabsTrigger>
        </TabsList>
      </Tabs>
      <QueryView query={query} what="approvals">
        {({ items }) =>
          items.length === 0 ? (
            <Panel><EmptyState title={tab === "pending" ? "Nothing is waiting for approval" : "No decisions yet"} /></Panel>
          ) : (
            <ul className="space-y-3">
              {items.map((a) => {
                const link = subjectLink(a);
                return (
                  <li key={a.id}>
                    <Panel className="px-4 py-3.5">
                      <div className="flex flex-wrap items-center gap-2 text-xs">
                        <span className="font-medium">{KIND[a.kind].title}</span>
                        {a.issue_key && a.issue_id && <Link to={`/app/issues/${a.issue_id}`}><Mono className="text-muted hover:text-teal">{a.issue_key}</Mono></Link>}
                        {a.status !== "pending" && <Badge tone={a.status === "approved" ? "teal" : "neutral"}>{humanize(a.status)}</Badge>}
                        <span className="ml-auto text-faint">{relativeTime(a.created_at)}</span>
                      </div>
                      <p className="mt-1.5 text-[13px]">{a.summary}</p>
                      <p className="mt-1 text-xs text-muted">
                        Requested by {a.requested_by_type === "agent" ? "the agent" : shortName(a.requested_by?.display_name)}.
                        {" "}Decided by: {a.required_roles.map(humanize).join(" or ")}.
                      </p>
                      {a.status === "pending" ? (
                        <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
                          {link ? <Link to={link} className="text-xs text-teal hover:underline">Review the details first</Link> : <span />}
                          {a.can_decide ? (
                            <div className="flex gap-2">
                              <Button size="sm" variant="danger" onClick={() => setDeciding({ a, approve: false })}><X /> Reject</Button>
                              <Button size="sm" variant="primary" onClick={() => setDeciding({ a, approve: true })}><Check /> Approve</Button>
                            </div>
                          ) : <span className="text-xs text-muted">Your role can't decide this one.</span>}
                        </div>
                      ) : (
                        <p className="mt-2 text-xs text-muted">
                          {humanize(a.status)} by {shortName(a.decided_by?.display_name)} {relativeTime(a.decided_at)}
                          {a.decision_note && <>: <span className="text-ink">“{a.decision_note}”</span></>}
                        </p>
                      )}
                    </Panel>
                  </li>
                );
              })}
            </ul>
          )
        }
      </QueryView>
      {deciding && <DecideDialog a={deciding.a} approve={deciding.approve} onClose={() => setDeciding(null)} />}
    </>
  );
}
