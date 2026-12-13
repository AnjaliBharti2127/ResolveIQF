import { useQuery } from "@tanstack/react-query";
import type { IntegrationReport, WorkspaceStatus as Status } from "@/lib/types";
import { cn } from "@/lib/utils";
import { integrationsQuery } from "./Integrations";

/** End a server detail with exactly one full stop. */
const sentence = (s: string) => s.replace(/\.+$/, "") + ".";

/** Notes for one line under the header: sample data, and integrations whose live check did not pass. */
export function statusNotes(status: Status | undefined, report: IntegrationReport | undefined) {
  const notes: { text: string; warn?: boolean }[] = [];
  if (status?.sample_data) notes.push({ text: "Sample workspace: the people, business rules and CollectionOps app are seeded test data." });
  const i = report?.integrations;
  if (i) {
    const ai = i.ai;
    const name = { groq: "Groq", gemini: "Gemini", anthropic: "Claude" }[status?.ai_provider ?? "groq"];
    const models = status && status.hard_model !== status.routine_model
      ? `${status.routine_model}; ${status.hard_model} after a failed fix or reopen` : status?.routine_model ?? "configured model";
    if (ai.state === "verified") notes.push({ text: `Agent replies come live from ${name} (${models}).` });
    else if (ai.state === "not_configured") notes.push({ text: `${name} is not connected, so agent runs stop with an error until an API key is set.`, warn: true });
    else notes.push({ text: `${name} is unavailable: ${sentence(ai.detail)}`, warn: true });
    if (i.github.state === "not_configured") notes.push({ text: "GitHub is not connected: approved fixes stay as reviewed diffs and no pull request is opened.", warn: true });
    else if (i.github.state === "unavailable") notes.push({ text: `GitHub is unavailable: ${sentence(i.github.detail)}`, warn: true });
    if (i.sandbox.state !== "verified") notes.push({ text: `Patch testing is unavailable: ${sentence(i.sandbox.detail)}`, warn: true });
  }
  return notes;
}

export function WorkspaceStatus({ status }: { status: Status | undefined }) {
  const report = useQuery({ ...integrationsQuery, enabled: !!status });
  const notes = statusNotes(status, report.data);
  if (!notes.length) return null;
  return (
    <div role="status" aria-label="Workspace status" className="border-b border-line bg-raised/60 px-4 py-1.5 sm:px-6 lg:px-8">
      <ul className="mx-auto flex max-w-[1400px] flex-wrap gap-x-5 gap-y-0.5 text-2xs leading-relaxed text-muted">
        {notes.map((n) => (
          <li key={n.text} className={cn(n.warn && "text-amber")}>{n.text}</li>
        ))}
      </ul>
    </div>
  );
}
