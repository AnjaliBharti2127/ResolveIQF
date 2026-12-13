import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "@/lib/api";
import { useAction } from "@/lib/queries";
import type { Issue } from "@/lib/types";
import { PageHeader } from "@/components/domain";
import { InlineError } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Field, Input, Panel, Textarea } from "@/components/ui/primitives";

const MAX = 8000;

export default function NewIssue() {
  const navigate = useNavigate();
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const create = useAction(
    (body: { title?: string; description: string }) => api.post<Issue>("/issues", body),
    [["issues"], ["metrics"]],
  );

  const submit = (e: FormEvent) => {
    e.preventDefault();
    create.mutate(
      { title: title.trim() || undefined, description: description.trim() },
      { onSuccess: (issue) => navigate(`/app/issues/${issue.id}`) },
    );
  };

  const tooShort = description.trim().length < 3;

  return (
    <div className="mx-auto max-w-3xl">
      <PageHeader
        title="Raise an issue"
        description="Write it the way you'd tell a colleague. You don't need to know whether it's a bug, a missing feature or a setting; working that out is the agent's job."
      />
      <div className="grid gap-4 md:grid-cols-[1fr_15rem]">
        <Panel className="p-5">
          <form onSubmit={submit} className="space-y-4">
            <Field label="What's happening, or what do you need?" htmlFor="description" hint={`${description.length.toLocaleString()} / ${MAX.toLocaleString()} characters`}>
              <Textarea
                id="description"
                rows={9}
                required
                maxLength={MAX}
                autoFocus
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="e.g. Since Monday the collections dashboard shows a lower total than the bank statement for the same day."
              />
            </Field>
            <Field label="Short title (optional)" htmlFor="title" hint="Leave blank and one is taken from your first line.">
              <Input id="title" maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} />
            </Field>
            <InlineError error={create.error} />
            <div className="flex justify-end gap-2">
              <Button type="button" variant="ghost" onClick={() => navigate(-1)}>Cancel</Button>
              <Button type="submit" variant="primary" loading={create.isPending} disabled={tooShort}>Raise issue</Button>
            </div>
          </form>
        </Panel>
        <aside className="space-y-4 text-xs leading-relaxed text-muted">
          <div>
            <p className="font-medium text-ink">Helpful to include</p>
            <ul className="mt-1.5 list-disc space-y-1 pl-4">
              <li>Which screen, report or job</li>
              <li>When it started, and whether it still happens</li>
              <li>What you expected compared with what you saw</li>
              <li>Who is affected and how badly</li>
            </ul>
          </div>
          <div>
            <p className="font-medium text-ink">What happens next</p>
            <p className="mt-1.5">
              The agent reads your request, checks the knowledge base, logs and code, and either asks you up to three
              questions or tells you what it found. Anything consequential, like a code change or a signed-off PRD, waits
              for a person to approve it.
            </p>
          </div>
        </aside>
      </div>
    </div>
  );
}
