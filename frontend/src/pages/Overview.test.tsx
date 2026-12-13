import { describe, expect, it } from "vitest";
import { screen } from "@testing-library/react";
import { makeMe, renderPage } from "@/test/render";
import Overview from "./Overview";

const metrics = {
  by_status: [{ status: "investigating", count: 2 }, { status: "resolved", count: 1 }],
  by_classification: [{ classification: "bug", count: 2 }, { classification: "new_feature", count: 1 }],
  issues_per_day: [], pending_approvals: 3, open_conflicts: 1, blocked_tickets: 0,
  tickets_by_status: [], prds_by_status: [], followups_sent: 4, reopened: 1,
  agent: { runs: 7, failed_runs: 1, avg_run_seconds: 38.5, total_cost_usd: 1.25, total_tokens: 52000 },
  spend_today_usd: 0.42,
};

describe("Overview", () => {
  it("shows staff the measured figures from the API", async () => {
    renderPage(<Overview />, { me: makeMe("engineer"), routes: { "GET /metrics/overview": metrics } });
    expect(await screen.findByText("Waiting for approval")).toBeInTheDocument();
    expect(screen.getByText("3")).toBeInTheDocument();
    expect(screen.getByText("1 failed")).toBeInTheDocument();
    expect(screen.getByText("$0.4200")).toBeInTheDocument();
    expect(screen.getByText("New feature")).toBeInTheDocument();
  });

  it("shows requesters their own requests instead of org metrics", async () => {
    const { calls } = renderPage(<Overview />, {
      me: makeMe("requester"),
      routes: { "GET /issues": { items: [] }, "GET /approvals": { items: [] } },
    });
    expect(await screen.findByText(/you haven't raised anything yet/i)).toBeInTheDocument();
    expect(calls.some((c) => c.path === "/metrics/overview")).toBe(false);
    expect(calls.find((c) => c.path === "/issues")?.params.get("mine")).toBe("true");
  });
});
