import type { Workspace } from "@/lib/types";

/** A bug investigation midway: evidence collected, a fix proposed, PR approval pending. */
export function workspaceFixture(over: { status?: Workspace["issue"]["status"]; agent_status?: Workspace["issue"]["agent_status"]; requesterId?: string } = {}): Workspace {
  const t = "2026-12-10T09:00:00Z";
  return {
    issue: {
      id: "iss-1", key: "ACME-7", number: 7, title: "Dashboard total lower than bank statement",
      description: "Since Monday the collections dashboard shows less than the bank.", status: over.status ?? "awaiting_approval",
      classification: "bug", priority: "high", requester: { id: over.requesterId ?? "user-requester", display_name: "Riya (Requester)" },
      owner: null, duplicate_of_id: null, agent_status: over.agent_status ?? "idle", reopen_count: 0,
      created_at: t, updated_at: t, resolved_at: null, closed_at: null,
    },
    case_file: {
      understanding: "Dashboard total excludes late-evening payments.",
      facts: [{ id: "F1", statement: "Payments after 18:30 UTC are dated the previous day (E1).", source: "logs", added_at: t }],
      questions: [{ id: "Q1", question: "Which date did you compare?", why: "To match the business date", status: "open", asked_at: t }],
      assumptions: [],
      root_cause: { hypothesis: "Business date uses UTC instead of IST (E1, E2).", evidence_ids: ["E1", "E2"], status: "confirmed" },
      warnings: [], counters: {},
    },
    messages: [
      { id: "m0", author_type: "user", author: { id: over.requesterId ?? "user-requester", display_name: "Riya (Requester)" }, content: "Since Monday the collections dashboard shows less than the bank.", metadata: {}, created_at: t },
      {
        id: "m1", author_type: "agent", author: null, created_at: t,
        content: "I reproduced it: payments after 18:30 UTC land on the wrong day (E1). A fix is ready for review.",
        metadata: { run_id: "run-1", next_action: "resolve", applied_action: "await_approval", decision_summary: "Fix passes tests; PR needs approval (E2).", warnings: ["Cited E9, which does not exist."] },
      },
    ],
    classifications: [{
      id: "c1", version: 1, label: "bug", rationale: "Totals differ from source data (E1).", evidence_refs: ["E1"], ungrounded_refs: [],
      self_reported_confidence: "high", confidence_calibrated: false, source: "agent", created_by: null, change_reason: null, run_id: "run-1", created_at: t,
    }],
    evidence: [
      { id: "e1", ref: "E1", kind: "log_query", summary: "12 payments after 18:30 UTC dated previous day", tool_execution_id: "t1", knowledge_id: null, message_id: null, created_at: t },
      { id: "e2", ref: "E2", kind: "test_run", summary: "Fix passes 24/24 tests", tool_execution_id: null, knowledge_id: null, message_id: null, created_at: t },
    ],
    tool_executions: [
      { id: "t1", run_id: "run-1", tool_name: "search_logs", input: { text: "summary_served" }, output: { matches: 12 }, status: "succeeded", denial_reason: null, error: null, actor_type: "agent", duration_ms: 31, created_at: t },
      { id: "t2", run_id: "run-1", tool_name: "create_github_pull_request", input: {}, output: null, status: "denied", denial_reason: "[approval] needs approval", error: null, actor_type: "agent", duration_ms: 2, created_at: t },
    ],
    patches: [{
      id: "p1", attempt: 1, purpose: "fix", evidence_refs: ["E1"], root_cause: "UTC date", edits: [{ path: "collectionops/dates.py", find: "a", replace: "b" }],
      diff: "--- a\n+++ b", status: "tests_passed", test_result: { passed: true, total: 24, failed: 0, errors: 0, duration_ms: 900, isolation: "netns" }, pr_url: null, created_at: t, updated_at: t,
    }],
    approvals: [{
      id: "a1", issue_id: "iss-1", issue_key: "ACME-7", kind: "create_pull_request", subject_type: "patch_proposal", subject_id: "p1",
      summary: "Open a PR for the business-date fix", required_roles: ["engineer", "admin"], status: "pending", requested_by_type: "agent",
      requested_by: null, decided_by: null, decided_at: null, decision_note: null, created_at: t,
    }],
    runs: [{ id: "run-1", issue_id: "iss-1", trigger: "issue_created", status: "completed", steps: 9, tool_calls: 13, input_tokens: 1000, output_tokens: 200, cost_usd: 0.0123, error: null, created_at: t, started_at: t, finished_at: t, duration_ms: 42000 }],
    followups: [], prd: null, tickets: [],
    blockers: [{ kind: "awaiting_approval", severity: "medium", message: "PR approval pending for 2 days.", since: t, subject_id: "a1" }],
  };
}
