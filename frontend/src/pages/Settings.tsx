import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { UserPlus } from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useAction } from "@/lib/queries";
import type { Member, Role } from "@/lib/types";
import { humanize, relativeTime } from "@/lib/utils";
import { Avatar, PageHeader, shortName } from "@/components/domain";
import { IntegrationsPanel } from "@/components/Integrations";
import { InlineError, QueryView } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Badge, Field, Input, Mono, Panel, PanelHeader, Select } from "@/components/ui/primitives";

interface Org { id: string; name: string; slug: string; issue_prefix: string; settings: { autonomous_patching: boolean; github_enabled: boolean } }

const ROLES: Role[] = ["requester", "engineer", "product_manager", "admin"];
const ROLE_TEXT: Record<Role, string> = {
  requester: "Raises issues, answers the agent, confirms fixes. Sees only their own issues.",
  engineer: "Works every issue, overrides classifications, approves pull requests, runs sandbox tests.",
  product_manager: "Works every issue, manages PRDs, resolves conflicts, signs off PRD versions.",
  admin: "Everything, plus members, roles, organisation settings and policy exceptions.",
};

const SETTINGS = [
  {
    key: "autonomous_patching" as const,
    title: "Let the agent write and test patches",
    body: "When off, the policy gate refuses patch and test tools and the agent escalates with its findings instead. Patch execution also needs an isolated runner in this environment.",
  },
  {
    key: "github_enabled" as const,
    title: "Allow pull requests on GitHub",
    body: "When on, an approved patch can be opened as a pull request on the configured repository. It still needs an engineer's approval each time, and is never merged automatically.",
  },
];

function OrgSettings({ org }: { org: Org }) {
  const { can } = useAuth();
  const manage = can("org:manage");
  const save = useAction((body: Partial<Org["settings"]>) => api.patch("/org/settings", body), [["org"]]);
  return (
    <Panel>
      <PanelHeader title="Agent capabilities" description={manage ? "Changes are audited and apply to the agent's next tool call." : "Only admins can change these."} />
      <ul className="divide-y divide-line">
        {SETTINGS.map((s) => (
          <li key={s.key} className="flex items-start justify-between gap-4 px-4 py-3">
            <div>
              <p className="text-[13px] font-medium">{s.title}</p>
              <p className="mt-0.5 max-w-xl text-xs text-muted">{s.body}</p>
            </div>
            <button
              type="button"
              role="switch"
              aria-checked={org.settings[s.key]}
              aria-label={s.title}
              disabled={!manage || save.isPending}
              onClick={() => save.mutate({ [s.key]: !org.settings[s.key] })}
              className="relative mt-0.5 h-5 w-9 shrink-0 rounded-full bg-line-strong transition-colors aria-checked:bg-teal disabled:opacity-50"
            >
              <span className="absolute left-0.5 top-0.5 size-4 rounded-full bg-surface shadow transition-transform [[aria-checked=true]>&]:translate-x-4" />
            </button>
          </li>
        ))}
      </ul>
      {save.error && <div className="px-4 pb-3"><InlineError error={save.error} /></div>}
    </Panel>
  );
}

function MemberRow({ m, manage, self }: { m: Member; manage: boolean; self: boolean }) {
  const change = useAction((role: Role) => api.patch(`/org/members/${m.id}`, { role }), [["members"], ["me"]]);
  return (
    <tr className="border-b border-line align-top last:border-0">
      <td className="py-2.5 pl-4">
        <span className="flex items-center gap-2">
          <Avatar name={m.display_name} />
          <span><span className="block text-[13px]">{shortName(m.display_name)}{self && <span className="text-muted"> (you)</span>}</span><span className="text-xs text-muted">{m.email}</span></span>
        </span>
      </td>
      <td className="py-2.5">
        {manage ? (
          <Select aria-label={`Role for ${m.display_name}`} className="h-7 w-40 text-xs" value={m.role} disabled={change.isPending} onChange={(e) => change.mutate(e.target.value as Role)}>
            {ROLES.map((r) => <option key={r} value={r}>{humanize(r)}</option>)}
          </Select>
        ) : <Badge>{humanize(m.role)}</Badge>}
        <InlineError error={change.error} />
      </td>
      <td className="py-2.5 pr-4 text-right text-xs text-muted">{m.joined_at ? relativeTime(m.joined_at) : ""}</td>
    </tr>
  );
}

function Members() {
  const { me, can } = useAuth();
  const manage = can("org:manage");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role>("requester");
  const members = useQuery({ queryKey: ["members"], queryFn: () => api.get<{ items: Member[] }>("/org/members") });
  const add = useAction(() => api.post("/org/members", { email, role }), [["members"]]);
  return (
    <Panel>
      <PanelHeader title="Members" description="Role changes are audited. An organisation always keeps at least one admin." />
      {manage && (
        <form className="flex flex-wrap items-end gap-2 border-b border-line px-4 py-3" onSubmit={(e) => { e.preventDefault(); add.mutate(undefined, { onSuccess: () => setEmail("") }); }}>
          <div className="w-64"><Field label="Email" htmlFor="m-email"><Input id="m-email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></Field></div>
          <div className="w-40"><Field label="Role" htmlFor="m-role"><Select id="m-role" value={role} onChange={(e) => setRole(e.target.value as Role)}>{ROLES.map((r) => <option key={r} value={r}>{humanize(r)}</option>)}</Select></Field></div>
          <Button type="submit" loading={add.isPending}><UserPlus /> Add member</Button>
          <p className="w-full text-2xs text-faint">The person must have signed in once before they can be added.</p>
          {add.error && <div className="w-full"><InlineError error={add.error} /></div>}
        </form>
      )}
      <QueryView query={members} what="members">
        {({ items }) => (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[520px]">
              <thead><tr className="border-b border-line text-left text-xs text-muted"><th className="py-2 pl-4 font-medium">Person</th><th className="font-medium">Role</th><th className="pr-4 text-right font-medium">Joined</th></tr></thead>
              <tbody>{items.map((m) => <MemberRow key={m.id} m={m} manage={manage} self={m.id === me?.user.id} />)}</tbody>
            </table>
          </div>
        )}
      </QueryView>
    </Panel>
  );
}

export default function Settings() {
  const { me } = useAuth();
  const org = useQuery({ queryKey: ["org"], queryFn: () => api.get<Org>("/org") });
  return (
    <>
      <PageHeader title="Settings" description="Organisation, roles and what the agent is allowed to do." />
      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <div className="space-y-4">
          <QueryView query={org} what="organisation settings">{(o) => <OrgSettings org={o} />}</QueryView>
          <Members />
        </div>
        <div className="space-y-4">
          <IntegrationsPanel />
          <QueryView query={org} what="the organisation">
            {(o) => (
              <Panel>
                <PanelHeader title={o.name} />
                <dl className="grid grid-cols-2 gap-3 px-4 py-3 text-xs">
                  <div><dt className="text-muted">Slug</dt><dd className="mt-0.5"><Mono>{o.slug}</Mono></dd></div>
                  <div><dt className="text-muted">Issue prefix</dt><dd className="mt-0.5"><Mono>{o.issue_prefix}</Mono></dd></div>
                </dl>
              </Panel>
            )}
          </QueryView>
          {me && (
            <Panel>
              <PanelHeader title="Your access" description={`${humanize(me.role)}. ${ROLE_TEXT[me.role]}`} />
              <ul className="flex flex-wrap gap-1.5 px-4 py-3">{me.permissions.map((p) => <li key={p}><Mono className="rounded bg-raised px-1.5 py-0.5 text-[11px] text-muted">{p}</Mono></li>)}</ul>
            </Panel>
          )}
          <Panel>
            <PanelHeader title="Roles" />
            <dl className="space-y-2.5 px-4 py-3 text-xs">
              {ROLES.map((r) => <div key={r}><dt className="font-medium">{humanize(r)}</dt><dd className="mt-0.5 text-muted">{ROLE_TEXT[r]}</dd></div>)}
            </dl>
          </Panel>
        </div>
      </div>
    </>
  );
}
