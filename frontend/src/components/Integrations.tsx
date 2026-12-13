import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { IntegrationReport, IntegrationState } from "@/lib/types";
import { relativeTime } from "@/lib/utils";
import { QueryView } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Badge, Panel, PanelHeader } from "@/components/ui/primitives";

export const integrationsQuery = { queryKey: ["integrations"], queryFn: () => api.get<IntegrationReport>("/integrations"), staleTime: 60_000 };

const LABEL: Record<keyof IntegrationReport["integrations"], string> = {
  ai: "AI model", github: "GitHub pull requests", sandbox: "Patch test runner", auth: "Sign-in", database: "Database",
};
const STATE: Record<IntegrationState, { text: string; tone: "teal" | "amber" | "rose" | "outline" }> = {
  verified: { text: "Verified", tone: "teal" },
  configured: { text: "Configured, not checked", tone: "outline" },
  not_configured: { text: "Not configured", tone: "amber" },
  unavailable: { text: "Unavailable", tone: "rose" },
};

/** Live checks run by the server: a real call to each provider, not just whether settings exist. */
export function IntegrationsPanel() {
  const { can } = useAuth();
  const qc = useQueryClient();
  const report = useQuery(integrationsQuery);
  const [checking, setChecking] = useState(false);
  const recheck = async () => {
    setChecking(true);
    try {
      qc.setQueryData(["integrations"], await api.get<IntegrationReport>("/integrations?refresh=true"));
    } finally {
      setChecking(false);
    }
  };
  return (
    <Panel>
      <PanelHeader
        title="Integrations"
        description={report.data ? `Checked ${relativeTime(report.data.checked_at)} by calling each service.` : "Checked by calling each service."}
        actions={can("org:manage") ? <Button size="sm" variant="secondary" onClick={recheck} disabled={checking}>{checking ? "Checking…" : "Check again"}</Button> : undefined}
      />
      <QueryView query={report} what="integration status">
        {(r) => (
          <ul className="divide-y divide-line">
            {(Object.keys(LABEL) as (keyof typeof LABEL)[]).map((k) => {
              const c = r.integrations[k];
              return (
                <li key={k} className="px-4 py-2.5 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium">{LABEL[k]}</span>
                    <Badge tone={STATE[c.state].tone}>{STATE[c.state].text}</Badge>
                  </div>
                  <p className="mt-0.5 text-muted">{c.detail}</p>
                </li>
              );
            })}
          </ul>
        )}
      </QueryView>
    </Panel>
  );
}
