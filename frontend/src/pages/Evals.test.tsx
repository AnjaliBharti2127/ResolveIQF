import { describe, expect, it } from "vitest";
import { screen } from "@testing-library/react";
import { makeMe, renderPage } from "@/test/render";
import Evals from "./Evals";

const summary = {
  run_id: "r1", suite: "deterministic", started_at: "2026-12-11T10:00:00Z", finished_at: "2026-12-11T10:01:00Z", git_commit: "abcdef123", model: "scripted",
  summary: { total: 4, passed: 2, failed: 1, skipped: 0, not_executed: 1, by_category: { classification: { passed: 2, failed: 1, skipped: 0, not_executed: 1 } } },
  metrics: { classification_accuracy: { value: 0.6667, n: 3, unit: "ratio" as const }, avg_tool_latency: { value: null, n: 0, note: "No live runs" } },
};

describe("Evals", () => {
  it("keeps failed and not-run cases distinct and shows n for each metric", async () => {
    renderPage(<Evals />, {
      me: makeMe("engineer"),
      routes: {
        "GET /evals": { items: [summary] },
        "GET /evals/r1": { ...summary, cases: [
          { id: "CLS-01", category: "classification", title: "Reversal bug", status: "passed", checks: [] },
          { id: "CLS-02", category: "classification", title: "Late fee config", status: "failed", reason: "Labelled bug" },
          { id: "LIVE-01", category: "classification", title: "Live triage", status: "not_executed", reason: "GROQ_API_KEY is not set; the live agent was not run" },
        ] },
      },
    });
    expect(await screen.findByText("66.7%")).toBeInTheDocument();
    expect(screen.getByText("n=3")).toBeInTheDocument();
    expect(screen.getByText("Not measured")).toBeInTheDocument();
    expect(screen.getAllByText("Not run").length).toBeGreaterThan(0);
    expect(screen.getByText("GROQ_API_KEY is not set; the live agent was not run")).toBeInTheDocument();
  });

  it("explains how to produce results when none exist", async () => {
    renderPage(<Evals />, { me: makeMe("engineer"), routes: { "GET /evals": { items: [] } } });
    expect(await screen.findByText(/no evaluation results yet/i)).toBeInTheDocument();
  });
});
