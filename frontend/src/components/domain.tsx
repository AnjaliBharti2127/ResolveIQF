import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { cn, humanize, splitEvidence } from "@/lib/utils";
import type { IssueStatus, Label } from "@/lib/types";
import { Badge } from "./ui/primitives";
import { Tooltip } from "./ui/overlays";

const statusTone: Record<IssueStatus, Parameters<typeof Badge>[0]["tone"]> = {
  open: "outline",
  needs_info: "amber",
  investigating: "blue",
  awaiting_approval: "violet",
  escalated: "rose",
  prd_in_review: "violet",
  planned: "blue",
  in_progress: "teal",
  resolved: "teal",
  closed: "neutral",
};

const statusText: Partial<Record<IssueStatus, string>> = {
  needs_info: "Waiting on requester",
  prd_in_review: "PRD in review",
  awaiting_approval: "Awaiting approval",
};

export function StatusBadge({ status }: { status: IssueStatus }) {
  return <Badge tone={statusTone[status]}>{statusText[status] ?? humanize(status)}</Badge>;
}

const labelTone: Record<Label, Parameters<typeof Badge>[0]["tone"]> = {
  bug: "rose",
  configuration: "amber",
  new_feature: "violet",
  enhancement: "blue",
  duplicate: "neutral",
  undetermined: "outline",
};

export function LabelBadge({ label }: { label: Label | null }) {
  if (!label) return <Badge tone="outline">Unclassified</Badge>;
  return <Badge tone={labelTone[label]}>{label === "new_feature" ? "New feature" : humanize(label)}</Badge>;
}

export function PriorityMark({ priority }: { priority: string }) {
  const bars = { low: 1, medium: 2, high: 3, critical: 4 }[priority] ?? 2;
  return (
    <span className="inline-flex items-end gap-px" aria-label={`Priority ${priority}`} title={`Priority: ${priority}`}>
      {[1, 2, 3, 4].map((b) => (
        <span
          key={b}
          className={cn("w-[3px] rounded-sm", b <= bars ? (priority === "critical" ? "bg-rose" : "bg-muted") : "bg-line")}
          style={{ height: 4 + b * 2 }}
        />
      ))}
    </span>
  );
}

export function IssueKey({ id, issueKey, className }: { id: string; issueKey: string; className?: string }) {
  return (
    <Link to={`/app/issues/${id}`} className={cn("font-mono text-[12px] text-muted hover:text-teal", className)}>
      {issueKey}
    </Link>
  );
}

/** Evidence ids rendered as interactive chips. `known` limits chips to ids that exist on the issue. */
export function EvidenceText({ text, known, onOpen }: { text: string; known?: Set<string>; onOpen?: (ref: string) => void }) {
  return (
    <>
      {splitEvidence(text).map((part, i) => {
        if (!part.ref) return <span key={i}>{part.text}</span>;
        const exists = !known || known.has(part.ref);
        if (!exists) {
          return (
            <Tooltip key={i} content="This id does not match any evidence collected for the issue.">
              <span className="rounded bg-rose-soft px-1 font-mono text-[12px] text-rose line-through decoration-rose/50">{part.text}</span>
            </Tooltip>
          );
        }
        return <EvidenceChip key={i} evidenceRef={part.ref} onOpen={onOpen} />;
      })}
    </>
  );
}

export function EvidenceChip({ evidenceRef, onOpen }: { evidenceRef: string; onOpen?: (ref: string) => void }) {
  return (
    <button
      type="button"
      onClick={() => onOpen?.(evidenceRef)}
      className="mx-px inline-flex h-[18px] items-center rounded bg-teal-soft px-1 align-baseline font-mono text-[11.5px] font-medium text-teal hover:ring-1 hover:ring-teal/50"
      aria-label={`Open evidence ${evidenceRef}`}
    >
      {evidenceRef}
    </button>
  );
}

export function PageHeader({ title, description, actions, children }: {
  title: ReactNode; description?: ReactNode; actions?: ReactNode; children?: ReactNode;
}) {
  return (
    <div className="mb-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h1 className="text-xl font-semibold tracking-[-0.01em]">{title}</h1>
          {description && <p className="mt-1 max-w-2xl text-[13px] text-muted">{description}</p>}
        </div>
        {actions && <div className="flex items-center gap-2">{actions}</div>}
      </div>
      {children}
    </div>
  );
}

export function Avatar({ name, className }: { name?: string | null; className?: string }) {
  const initials = (name ?? "?").replace(/\(.*\)/, "").trim().split(/\s+/).map((w) => w[0]).slice(0, 2).join("").toUpperCase();
  return (
    <span className={cn("inline-flex size-6 shrink-0 items-center justify-center rounded-full bg-raised text-2xs font-semibold text-muted", className)}>
      {initials || "?"}
    </span>
  );
}

export function shortName(name?: string | null): string {
  return (name ?? "Unknown").replace(/\s*\(.*\)/, "");
}
