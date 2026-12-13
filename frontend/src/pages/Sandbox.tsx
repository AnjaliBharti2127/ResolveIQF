import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { FileCode2, FlaskConical, Play } from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useAction } from "@/lib/queries";
import { cn, duration } from "@/lib/utils";
import { PageHeader } from "@/components/domain";
import { EmptyState, InlineError, QueryView, Unauthorized } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/overlays";
import { Badge, Input, Mono, Panel, PanelHeader, Select, Textarea } from "@/components/ui/primitives";
import { JsonBlock } from "@/components/workspace/CasePanel";

interface LogRecord { ts: string; level: string; service: string; event: string; [k: string]: unknown }
interface SqlResult { columns: string[]; rows: unknown[][]; row_count: number; truncated: boolean }
interface TestRun {
  passed: boolean; total: number; failed: number; errors: number; skipped?: number; duration_ms: number; isolation: string;
  exit_code: number; timed_out: boolean; output_tail: string; failures: { test: string; kind: string; message: string }[];
}

const SCHEMA = [
  "agents(id, name, team, active)",
  "customers(id, name, timezone, days_past_due, outstanding_paise, whatsapp_opt_out); phone is not readable",
  "transactions(id, customer_id, agent_id, amount_paise, status, received_at, business_date, channel)",
  "calls(id, agent_id, customer_id, started_at, business_date, disposition, handle_seconds, setup_ms)",
  "message_deliveries(id, customer_id, template, sent_at, business_date, status)",
];

function Files() {
  const tree = useQuery({ queryKey: ["sandbox", "tree"], queryFn: () => api.get<{ files: string[]; docs: string[]; note: string }>("/sandbox/tree") });
  const [path, setPath] = useState<string | null>(null);
  const file = useQuery({ queryKey: ["sandbox", "file", path], queryFn: () => api.get<{ path: string; content: string }>("/sandbox/file", { path }), enabled: !!path });
  return (
    <QueryView query={tree} what="the sandbox files">
      {(t) => (
        <div className="grid gap-4 md:grid-cols-[16rem_minmax(0,1fr)]">
          <Panel className="max-h-[70vh] overflow-y-auto py-2 scrollbar-thin">
            {[{ title: "Documents", items: t.docs }, { title: "Source and tests", items: t.files }].map((g) => (
              <div key={g.title} className="mb-2">
                <p className="px-3 py-1 text-2xs font-medium text-faint">{g.title}</p>
                {g.items.map((f) => (
                  <button key={f} type="button" onClick={() => setPath(f)}
                    className={cn("flex w-full items-center gap-1.5 px-3 py-1 text-left font-mono text-[11.5px] hover:bg-raised", path === f ? "bg-raised text-ink" : "text-muted")}>
                    <FileCode2 className="size-3.5 shrink-0" aria-hidden /><span className="truncate" title={f}>{f}</span>
                  </button>
                ))}
              </div>
            ))}
          </Panel>
          <Panel className="min-w-0">
            <PanelHeader title={path ? <Mono>{path}</Mono> : "Pick a file"} description={path === "DEFECTS.md" ? t.note : undefined} />
            {!path ? <EmptyState title="Nothing open" body="These are the files the agent's read_source_file tool can see, plus two documents for staff." /> : (
              <QueryView query={file} what="the file">
                {(f) => <pre className="max-h-[64vh] overflow-auto p-4 font-mono text-[11.5px] leading-relaxed scrollbar-thin">{f.content}</pre>}
              </QueryView>
            )}
          </Panel>
        </div>
      )}
    </QueryView>
  );
}

function Logs() {
  const [level, setLevel] = useState("");
  const [service, setService] = useState("");
  const [text, setText] = useState("");
  const [applied, setApplied] = useState({ level: "", service: "", text: "" });
  const logs = useQuery({ queryKey: ["sandbox", "logs", applied], queryFn: () => api.get<{ total: number; items: LogRecord[] }>("/sandbox/logs", { ...applied, limit: 300 }) });
  const services = useMemo(() => [...new Set((logs.data?.items ?? []).map((l) => l.service))].sort(), [logs.data]);
  return (
    <Panel>
      <form className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-3" onSubmit={(e) => { e.preventDefault(); setApplied({ level, service, text }); }}>
        <Select aria-label="Level" className="w-32" value={level} onChange={(e) => setLevel(e.target.value)}>
          <option value="">Any level</option>{["DEBUG", "INFO", "WARNING", "ERROR"].map((l) => <option key={l}>{l}</option>)}
        </Select>
        <Select aria-label="Service" className="w-40" value={service} onChange={(e) => setService(e.target.value)}>
          <option value="">Any service</option>{services.map((s) => <option key={s}>{s}</option>)}
        </Select>
        <Input aria-label="Contains text" placeholder="Contains text" className="w-56" value={text} onChange={(e) => setText(e.target.value)} />
        <Button type="submit">Filter</Button>
        {logs.data && <span className="ml-auto text-xs text-muted">Showing the last {logs.data.items.length} of {logs.data.total} matching lines</span>}
      </form>
      <QueryView query={logs} what="logs">
        {({ items }) => items.length === 0 ? <EmptyState title="No log lines match" /> : (
          <div className="max-h-[62vh] overflow-auto scrollbar-thin">
            <table className="w-full min-w-[720px] font-mono text-[11.5px]">
              <tbody>
                {[...items].reverse().map((l, i) => {
                  const { ts, level: lv, service: sv, event, ...rest } = l;
                  return (
                    <tr key={i} className="border-b border-line align-top last:border-0">
                      <td className="whitespace-nowrap py-1.5 pl-4 pr-3 text-faint">{ts.replace("T", " ").slice(0, 19)}</td>
                      <td className={cn("pr-3", lv === "ERROR" ? "text-rose" : lv === "WARNING" ? "text-amber" : "text-muted")}>{lv}</td>
                      <td className="pr-3 text-muted">{sv}</td>
                      <td className="pr-4"><span className="text-ink">{event}</span> <span className="text-muted">{Object.entries(rest).map(([k, v]) => `${k}=${typeof v === "object" ? JSON.stringify(v) : v}`).join(" ")}</span></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </QueryView>
    </Panel>
  );
}

function Database() {
  const [sql, setSql] = useState("SELECT status, count(*) AS n, sum(amount_paise) / 100.0 AS rupees\nFROM transactions\nGROUP BY status");
  const run = useAction((q: string) => api.post<SqlResult>("/sandbox/query", { sql: q }));
  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_18rem]">
      <div className="space-y-3">
        <Panel className="p-3">
          <label htmlFor="sql" className="sr-only">SQL query</label>
          <Textarea id="sql" rows={6} className="font-mono text-[12px]" value={sql} onChange={(e) => setSql(e.target.value)} maxLength={2000}
            onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) run.mutate(sql); }} />
          <div className="mt-2 flex items-center justify-between">
            <span className="text-2xs text-faint">One SELECT statement, 100 rows, 2 second limit</span>
            <Button variant="primary" size="sm" loading={run.isPending} onClick={() => run.mutate(sql)} disabled={!sql.trim()}><Play /> Run query</Button>
          </div>
        </Panel>
        <InlineError error={run.error} />
        {run.data && (
          <Panel className="overflow-x-auto">
            <PanelHeader title={`${run.data.row_count} row${run.data.row_count === 1 ? "" : "s"}`} description={run.data.truncated ? "More rows matched; only the first 100 are shown." : undefined} />
            <table className="w-full font-mono text-[11.5px]">
              <thead><tr className="border-b border-line text-left text-muted">{run.data.columns.map((c) => <th key={c} className="px-3 py-1.5 font-medium">{c}</th>)}</tr></thead>
              <tbody>
                {run.data.rows.map((r, i) => (
                  <tr key={i} className="border-b border-line last:border-0">{r.map((v, j) => <td key={j} className="px-3 py-1.5">{v === null ? <span className="text-faint">NULL</span> : String(v)}</td>)}</tr>
                ))}
              </tbody>
            </table>
          </Panel>
        )}
      </div>
      <aside className="space-y-3 text-xs text-muted">
        <p>The same read-only connection the agent's <Mono>query_readonly_database</Mono> tool uses: SQLite opened read-only, with an authorizer that allows SELECT on approved tables and columns only.</p>
        <div>
          <p className="mb-1 font-medium text-ink">Readable tables</p>
          <ul className="space-y-1 font-mono text-[11px]">{SCHEMA.map((s) => <li key={s}>{s}</li>)}</ul>
        </div>
      </aside>
    </div>
  );
}

function Tests() {
  const { can } = useAuth();
  const run = useAction(() => api.post<TestRun>("/sandbox/tests"), [["audit"]]);
  if (!can("sandbox:run")) return <Unauthorized what="running the test suite" />;
  const r = run.data;
  return (
    <div className="space-y-3">
      <Panel className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
        <p className="max-w-xl text-xs text-muted">
          Runs CollectionOps' pytest suite, unpatched, in a fresh workspace through the sandbox runner. Some tests fail on purpose: they cover the documented defects.
        </p>
        <Button variant="primary" loading={run.isPending} onClick={() => run.mutate(undefined)}><FlaskConical /> Run baseline tests</Button>
      </Panel>
      <InlineError error={run.error} />
      {r && (
        <Panel>
          <PanelHeader
            title={<span className="flex items-center gap-2">{r.passed ? <Badge tone="teal">All passed</Badge> : <Badge tone="rose">{r.failed + r.errors} failing</Badge>} {r.total} tests in {duration(r.duration_ms)}</span>}
            description={`Isolation: ${r.isolation}. Exit code ${r.exit_code}${r.timed_out ? ", timed out" : ""}.`}
          />
          <div className="space-y-3 px-4 py-3 text-xs">
            {r.failures.length > 0 && (
              <ul className="space-y-1.5">
                {r.failures.map((f) => <li key={f.test}><Mono className="text-rose">{f.test}</Mono> <span className="text-muted">{f.message}</span></li>)}
              </ul>
            )}
            <details><summary className="cursor-pointer text-muted">Output</summary><JsonBlock value={r.output_tail} className="mt-1.5" /></details>
          </div>
        </Panel>
      )}
    </div>
  );
}

export default function Sandbox() {
  const { can } = useAuth();
  if (!can("sandbox:read")) return <Unauthorized what="the sandbox" />;
  return (
    <>
      <PageHeader
        title="CollectionOps sandbox"
        description="The sample collections app the agent investigates. What you see here is what its tools see: the same files, logs, database and test runner."
      />
      <Tabs defaultValue="files">
        <TabsList className="mb-4">
          <TabsTrigger value="files">Files</TabsTrigger>
          <TabsTrigger value="logs">Logs</TabsTrigger>
          <TabsTrigger value="db">Database</TabsTrigger>
          <TabsTrigger value="tests">Tests</TabsTrigger>
        </TabsList>
        <TabsContent value="files"><Files /></TabsContent>
        <TabsContent value="logs"><Logs /></TabsContent>
        <TabsContent value="db"><Database /></TabsContent>
        <TabsContent value="tests"><Tests /></TabsContent>
      </Tabs>
    </>
  );
}
