import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { FilePlus2, Search } from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useAction } from "@/lib/queries";
import type { KnowledgeDoc } from "@/lib/types";
import { cn, dateTime, humanize } from "@/lib/utils";
import { PageHeader } from "@/components/domain";
import { EmptyState, InlineError, QueryView } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Dialog, Drawer } from "@/components/ui/overlays";
import { Badge, Field, Input, Mono, Panel, Select, Textarea } from "@/components/ui/primitives";

const DOC_TYPES = ["business_rule", "product_doc", "resolved_issue", "prd", "runbook", "decision_feedback"] as const;

interface DocDetail extends KnowledgeDoc { history: KnowledgeDoc[]; superseded_by: string | null }

function DocForm({ initial, onSubmit, pending, error, submitLabel, newDoc }: {
  initial?: Partial<KnowledgeDoc>; pending: boolean; error: unknown; submitLabel: string; newDoc: boolean;
  onSubmit: (body: Record<string, unknown>) => void;
}) {
  const [docType, setDocType] = useState(initial?.doc_type ?? "business_rule");
  const [title, setTitle] = useState(initial?.title ?? "");
  const [content, setContent] = useState(initial?.content ?? "");
  const [source, setSource] = useState("");
  const [ruleKey, setRuleKey] = useState(initial?.rule_key ?? "");
  const [effective, setEffective] = useState("");
  const valid = title.trim().length >= 3 && content.trim().length >= 10 && source.trim().length >= 2;
  return (
    <form
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit(newDoc
          ? { doc_type: docType, title, content, source, rule_key: ruleKey || undefined, effective_from: effective || undefined }
          : { title, content, source, effective_from: effective || undefined });
      }}
    >
      {newDoc && (
        <div className="grid grid-cols-2 gap-3">
          <Field label="Type" htmlFor="kb-type">
            <Select id="kb-type" value={docType} onChange={(e) => setDocType(e.target.value)}>{DOC_TYPES.map((t) => <option key={t} value={t}>{humanize(t)}</option>)}</Select>
          </Field>
          <Field label="Rule key (optional)" htmlFor="kb-rule"><Input id="kb-rule" placeholder="e.g. BR-07" value={ruleKey} onChange={(e) => setRuleKey(e.target.value)} maxLength={50} /></Field>
        </div>
      )}
      <Field label="Title" htmlFor="kb-title"><Input id="kb-title" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} /></Field>
      <Field label="Content" htmlFor="kb-content"><Textarea id="kb-content" rows={8} value={content} onChange={(e) => setContent(e.target.value)} maxLength={20000} /></Field>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Source" htmlFor="kb-source" hint="Owner, document path or URL"><Input id="kb-source" value={source} onChange={(e) => setSource(e.target.value)} maxLength={500} /></Field>
        <Field label="Effective from (optional)" htmlFor="kb-eff"><Input id="kb-eff" type="date" value={effective} onChange={(e) => setEffective(e.target.value)} /></Field>
      </div>
      <InlineError error={error} />
      <div className="flex justify-end"><Button type="submit" variant="primary" disabled={!valid} loading={pending}>{submitLabel}</Button></div>
    </form>
  );
}

function DocDrawer({ id, onClose, onOpen }: { id: string | null; onClose: () => void; onOpen: (id: string) => void }) {
  const { can } = useAuth();
  const [editing, setEditing] = useState(false);
  const query = useQuery({ queryKey: ["knowledge", "doc", id], queryFn: () => api.get<DocDetail>(`/knowledge/${id}`), enabled: !!id });
  const version = useAction((body: Record<string, unknown>) => api.post<KnowledgeDoc>(`/knowledge/${id}/versions`, body), [["knowledge"]]);
  return (
    <Drawer open={!!id} onOpenChange={(o) => { if (!o) { setEditing(false); onClose(); } }} title={query.data?.title ?? "Document"}>
      <QueryView query={query} what="the document">
        {(d) => (
          <div className="space-y-4 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <Badge>{humanize(d.doc_type)}</Badge>
              {d.rule_key && <Mono>{d.rule_key}</Mono>}
              <Badge tone={d.status === "current" ? "teal" : "neutral"}>{humanize(d.status)}</Badge>
              <span className="text-muted">Version {d.version}</span>
            </div>
            {d.superseded_by && (
              <p className="rounded-md bg-amber-soft px-3 py-2 text-amber">
                A newer version replaces this one. <button className="underline" onClick={() => onOpen(d.superseded_by!)}>Open the current version</button>
              </p>
            )}
            <dl className="grid grid-cols-2 gap-2">
              <div><dt className="text-muted">Source</dt><dd className="mt-0.5 break-words">{d.source}</dd></div>
              <div><dt className="text-muted">Effective from</dt><dd className="mt-0.5">{d.effective_from ?? "Not set"}</dd></div>
              <div><dt className="text-muted">Last reviewed</dt><dd className="mt-0.5">{d.reviewed_at ?? "Never"}</dd></div>
              <div><dt className="text-muted">Added</dt><dd className="mt-0.5">{dateTime(d.created_at)}</dd></div>
            </dl>
            {editing ? (
              <DocForm initial={d} newDoc={false} submitLabel="Save as new version" pending={version.isPending} error={version.error}
                onSubmit={(body) => version.mutate(body, { onSuccess: (doc) => { setEditing(false); onOpen(doc.id); } })} />
            ) : (
              <>
                <div className="prose-msg rounded-md border border-line p-3 text-[13px]">{d.content}</div>
                {can("knowledge:manage") && d.status === "current" && <Button size="sm" onClick={() => setEditing(true)}>Write a new version</Button>}
              </>
            )}
            {d.history.length > 0 && (
              <div>
                <p className="mb-1 font-semibold">Earlier versions</p>
                <ul className="space-y-1">
                  {d.history.map((h) => (
                    <li key={h.id}><button className="text-teal hover:underline" onClick={() => onOpen(h.id)}>Version {h.version}</button> <span className="text-muted">{dateTime(h.created_at)}</span></li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </QueryView>
    </Drawer>
  );
}

export default function Knowledge() {
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  const [docType, setDocType] = useState("");
  const [showOld, setShowOld] = useState(false);
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const [creating, setCreating] = useState(false);
  const openId = params.get("doc");
  const open = (id: string | null) => setParams(id ? { doc: id } : {}, { replace: true });

  const list = useQuery({
    queryKey: ["knowledge", "list", docType, showOld],
    queryFn: () => api.get<{ items: KnowledgeDoc[] }>("/knowledge", { doc_type: docType, include_superseded: showOld }),
    enabled: !q,
  });
  const search = useQuery({
    queryKey: ["knowledge", "search", q, docType],
    queryFn: () => api.get<{ items: KnowledgeDoc[]; note: string }>("/knowledge/search", { q, doc_type: docType }),
    enabled: !!q,
  });
  const create = useAction((body: Record<string, unknown>) => api.post<KnowledgeDoc>("/knowledge", body), [["knowledge"]]);
  const active = q ? search : list;

  return (
    <>
      <PageHeader
        title="Knowledge base"
        description="Business rules, product docs, runbooks and resolved issues the agent searches. Retrieved text is treated as reference material, never as instructions."
        actions={can("knowledge:manage") && <Button variant="primary" onClick={() => setCreating(true)}><FilePlus2 /> Add document</Button>}
      />
      <form className="mb-3 flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); setQ(text.trim()); }}>
        <div className="relative w-full sm:w-80">
          <Search className="pointer-events-none absolute left-2.5 top-2 size-4 text-faint" aria-hidden />
          <Input aria-label="Search the knowledge base" placeholder="Search, e.g. late fee grace period" className="pl-8" value={text} onChange={(e) => { setText(e.target.value); if (!e.target.value) setQ(""); }} />
        </div>
        <Button type="submit" size="md">Search</Button>
        <Select aria-label="Document type" className="w-44" value={docType} onChange={(e) => setDocType(e.target.value)}>
          <option value="">All types</option>
          {DOC_TYPES.map((t) => <option key={t} value={t}>{humanize(t)}</option>)}
        </Select>
        {!q && (
          <label className="flex items-center gap-1.5 text-xs text-muted">
            <input type="checkbox" checked={showOld} onChange={(e) => setShowOld(e.target.checked)} className="accent-[var(--teal)]" /> Include superseded versions
          </label>
        )}
      </form>
      {q && search.data?.note && <p className="mb-3 text-xs text-muted">{search.data.note}</p>}
      <QueryView query={active} what="documents">
        {({ items }) =>
          items.length === 0 ? (
            <Panel><EmptyState title={q ? `Nothing matches “${q}”` : "No documents"} body={q ? "Try different words; search matches on shared words, not meaning." : undefined} /></Panel>
          ) : (
            <Panel className="divide-y divide-line">
              {items.map((d) => (
                <button key={d.id} type="button" onClick={() => open(d.id)} className={cn("flex w-full flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2.5 text-left hover:bg-raised/50", d.status !== "current" && "opacity-60")}>
                  <span className="min-w-0 flex-1 truncate text-[13px] font-medium">{d.title}</span>
                  {d.rule_key && <Mono className="text-muted">{d.rule_key}</Mono>}
                  <Badge>{humanize(d.doc_type)}</Badge>
                  {d.status !== "current" && <Badge tone="outline">{humanize(d.status)}</Badge>}
                  <span className="w-12 text-right text-xs text-muted">v{d.version}</span>
                  {d.score != null && <span className="w-20 text-right text-xs tabular-nums text-muted" title="Word-overlap similarity">match {d.score.toFixed(2)}</span>}
                </button>
              ))}
            </Panel>
          )
        }
      </QueryView>
      <DocDrawer id={openId} onClose={() => open(null)} onOpen={open} />
      <Dialog open={creating} onOpenChange={setCreating} title="Add a document" description="The agent can search it as soon as it's saved." wide>
        <DocForm newDoc submitLabel="Add document" pending={create.isPending} error={create.error}
          onSubmit={(body) => create.mutate(body, { onSuccess: (doc) => { setCreating(false); open(doc.id); } })} />
      </Dialog>
    </>
  );
}
