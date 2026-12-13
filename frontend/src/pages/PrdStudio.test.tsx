import { describe, expect, it } from "vitest";
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { PrdContent, PrdDetail } from "@/lib/types";
import { makeMe, renderPage } from "@/test/render";
import PrdStudio from "./PrdStudio";

const content = (statement: string): PrdContent => ({
  executive_summary: "Let agents schedule callbacks.", problem_statement: "Callbacks are tracked on paper.",
  target_users: [{ segment: "Field agents", needs: "Reminders" }], business_objectives: ["Fewer missed callbacks"],
  existing_workflow: "Paper notes.", proposed_solution: { summary: "Callback scheduler", alternatives: [] },
  functional_requirements: [{ key: "FR-1", statement, priority: "must", rationale: "Core" }],
  non_functional_requirements: [], user_stories: [], acceptance_criteria: [], success_metrics: [],
  dependencies: [], risks_and_edge_cases: [], open_questions: [],
});

const version = (n: number, statement: string) => ({
  id: `v${n}`, version: n, content: content(statement), change_summary: n > 1 ? "Narrowed reminder window" : "First draft",
  based_on_version: n > 1 ? n - 1 : null, created_by_type: "agent" as const, created_by: null, approved_by: null, approved_at: null, created_at: "2026-12-10T09:00:00Z",
});

const detail = (openConflict: boolean): PrdDetail => ({
  prd: { id: "prd-1", issue_id: "iss-2", title: "Callback scheduling", status: "draft", current_version: 2, approved_version: null, created_at: "", updated_at: "", issue_key: "ACME-8", open_conflicts: openConflict ? 1 : 0 },
  version: version(2, "Remind 15 minutes before"),
  versions: [1, 2].map((n) => { const { content: _c, ...rest } = version(n, ""); return rest; }),
  decisions: [{ id: "d1", requirement_key: "FR-1", statement: "Remind 30 minutes before", status: "agreed", source: "conflict_resolution", source_version: 1, created_at: "" }],
  feedback: [],
  conflicts: openConflict ? [{ id: "cf1", prd_id: "prd-1", requirement_key: "FR-1", description: "Ops want 30, sales want 15", positions: [], status: "open", resolution: null, resolved_by: null, resolved_at: null, detected_by: "guard", created_at: "" }] : [],
  can_manage: true,
});

describe("PrdStudio", () => {
  it("blocks sign-off while a conflict is open and marks the disputed requirement", async () => {
    renderPage(<PrdStudio />, { me: makeMe("product_manager"), path: "/app/prds/:id", route: "/app/prds/prd-1", routes: { "GET /prds/prd-1": detail(true) } });
    expect(await screen.findByRole("button", { name: /submit for sign-off/i })).toBeDisabled();
    expect(screen.getByText(/1 open conflict must be resolved/i)).toBeInTheDocument();
    const req = document.getElementById("req-FR-1")!;
    expect(within(req).getByText("Agreed")).toBeInTheDocument();
    expect(within(req).getByText("Open conflict")).toBeInTheDocument();
  });

  it("compares two versions requirement by requirement", async () => {
    renderPage(<PrdStudio />, {
      me: makeMe("product_manager"), path: "/app/prds/:id", route: "/app/prds/prd-1",
      routes: {
        "GET /prds/prd-1": detail(false),
        "GET /prds/prd-1/compare": {
          from: version(1, "Remind 30 minutes before"), to: version(2, "Remind 15 minutes before"),
          diff: { text: {}, lists: {}, keyed: { functional_requirements: [{ key: "FR-1", change: "changed", before: { statement: "Remind 30 minutes before" }, after: { statement: "Remind 15 minutes before" } }] } },
        },
      },
    });
    expect(await screen.findByRole("button", { name: /submit for sign-off/i })).toBeEnabled();
    await userEvent.click(screen.getByRole("button", { name: /compare/i }));
    expect(await screen.findByText("Remind 30 minutes before", { selector: "p" })).toHaveClass("line-through");
    expect(screen.getByText(/what changed in v2/i)).toBeInTheDocument();
  });
});
