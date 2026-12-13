export type Role = "requester" | "engineer" | "product_manager" | "admin";
export type Label = "bug" | "new_feature" | "enhancement" | "configuration" | "duplicate" | "undetermined";
export type IssueStatus =
  | "open" | "needs_info" | "investigating" | "awaiting_approval" | "escalated"
  | "prd_in_review" | "planned" | "in_progress" | "resolved" | "closed";

export interface UserBrief { id: string; display_name?: string; email?: string }

export interface Me {
  user: { id: string; email: string; display_name: string };
  org: { id: string; name: string };
  role: Role;
  permissions: string[];
  organizations: { id: string; name: string; role: Role }[];
  workspace?: WorkspaceStatus;
}

/** What is real in this workspace: sample data and which integrations are actually connected. */
export interface WorkspaceStatus {
  sample_data: boolean;
  ai_provider: "groq" | "gemini" | "anthropic";
  ai_configured: boolean;
  routine_model: string;
  hard_model: string;
  github_configured: boolean;
  sandbox_mode: "local" | "remote" | "disabled";
}

export interface AuthConfig {
  mode: "dev" | "supabase";
  dev_users?: { email: string; display_name: string; role: Role }[];
}

export interface Issue {
  id: string; key: string; number: number; title: string; description: string;
  status: IssueStatus; classification: Label | null; priority: "low" | "medium" | "high" | "critical";
  requester: UserBrief | null; owner: UserBrief | null; duplicate_of_id: string | null;
  agent_status: "idle" | "queued" | "running" | "failed"; reopen_count: number;
  created_at: string; updated_at: string; resolved_at: string | null; closed_at: string | null;
}

export interface Message {
  id: string; author_type: "user" | "agent" | "system"; author: UserBrief | null; content: string;
  metadata: {
    run_id?: string; next_action?: string; applied_action?: string; decision_summary?: string;
    evidence_ids?: string[]; classification?: string; warnings?: string[]; event?: string; forced?: boolean;
    version?: number; prd_id?: string; change_summary?: string;
  };
  created_at: string;
}

export interface Classification {
  id: string; version: number; label: Label; rationale: string; evidence_refs: string[]; ungrounded_refs: string[];
  self_reported_confidence: "low" | "medium" | "high" | null; confidence_calibrated: false;
  source: "agent" | "human"; created_by: string | null; change_reason: string | null; run_id: string | null;
  created_at: string;
}

export interface Evidence {
  id: string; ref: string; kind: string; summary: string; tool_execution_id: string | null;
  knowledge_id: string | null; message_id: string | null; created_at: string;
}

export interface ToolExecution {
  id: string; run_id: string | null; tool_name: string; input: Record<string, unknown>; output: unknown;
  status: "succeeded" | "failed" | "denied" | "timeout"; denial_reason: string | null; error: string | null;
  actor_type: string; duration_ms: number; created_at: string;
}

export interface TestResult {
  passed: boolean; total: number; failed: number; errors?: number; duration_ms?: number; isolation?: string;
  failures?: { test: string; message: string }[]; interpretation?: string;
}

export interface Patch {
  id: string; attempt: number; purpose: "fix" | "reproduction"; evidence_refs: string[]; root_cause: string;
  edits: { path: string; find: string; replace: string }[]; diff: string; status: string;
  test_result: TestResult | null; pr_url: string | null; created_at: string; updated_at: string;
}

export interface Approval {
  id: string; issue_id: string | null; issue_key: string | null; kind: "create_pull_request" | "prd_signoff" | "policy_exception";
  subject_type: string; subject_id: string; summary: string; required_roles: Role[];
  status: "pending" | "approved" | "rejected" | "cancelled"; requested_by_type: string;
  requested_by: UserBrief | null; decided_by: UserBrief | null; decided_at: string | null;
  decision_note: string | null; created_at: string; can_decide?: boolean;
}

export interface Run {
  id: string; issue_id: string; trigger: string; status: "queued" | "running" | "completed" | "failed";
  steps: number; tool_calls: number; input_tokens: number; output_tokens: number; cost_usd: number;
  error: string | null; created_at: string; started_at: string | null; finished_at: string | null;
  duration_ms: number | null;
}

export interface Followup {
  id: string; kind: string; message: string; due_at: string; status: string; target_user_id: string | null;
  sent_at: string | null;
}

export interface CaseFile {
  understanding: string;
  facts: { id: string; statement: string; source: string; added_at: string }[];
  questions: { id: string; question: string; why: string; status: "open" | "answered" | "dropped"; asked_at: string }[];
  assumptions: { id: string; statement: string; status: string }[];
  root_cause: { hypothesis: string; evidence_ids: string[]; status: string } | null;
  warnings: string[];
  counters: Record<string, number>;
}

export interface Blocker { kind: string; severity: "low" | "medium" | "high"; message: string; since: string; subject_id: string | null }

export interface Ticket {
  id: string; key: string; issue_id: string; prd_id: string | null; prd_version: number | null; title: string;
  description: string; acceptance_criteria: { key: string; criterion: string }[]; requirement_keys: string[];
  status: "todo" | "in_progress" | "blocked" | "done"; assignee: UserBrief | null; depends_on: string[];
  created_at: string; updated_at: string;
}

export interface PrdSummary {
  id: string; issue_id: string; title: string; status: "draft" | "in_review" | "approved";
  current_version: number; approved_version: number | null; created_at: string; updated_at: string;
  issue_key?: string; issue_title?: string; open_conflicts?: number;
}

export interface Workspace {
  issue: Issue; case_file: CaseFile | null; messages: Message[]; classifications: Classification[];
  evidence: Evidence[]; tool_executions: ToolExecution[]; patches: Patch[]; approvals: Approval[]; runs: Run[];
  followups: Followup[]; prd: PrdSummary | null; tickets: Ticket[]; blockers: Blocker[];
}

export interface Requirement { key: string; statement: string; priority: "must" | "should" | "could"; rationale: string }
export interface AcceptanceCriterion { key: string; requirement_keys: string[]; criterion: string }

export interface PrdContent {
  executive_summary: string; problem_statement: string;
  target_users: { segment: string; needs: string }[];
  business_objectives: string[]; existing_workflow: string;
  proposed_solution: { summary: string; alternatives: { option: string; pros: string; cons: string; why_not_chosen: string }[] };
  functional_requirements: Requirement[]; non_functional_requirements: Requirement[];
  user_stories: { key: string; as_a: string; i_want: string; so_that: string }[];
  acceptance_criteria: AcceptanceCriterion[];
  success_metrics: { metric: string; baseline: string; target: string; measurement: string }[];
  dependencies: string[]; risks_and_edge_cases: { description: string; mitigation: string }[];
  open_questions: { question: string; owner: string }[];
}

export interface PrdVersion {
  id: string; version: number; content: PrdContent; change_summary: string; based_on_version: number | null;
  created_by_type: "agent" | "user"; created_by: string | null; approved_by: string | null;
  approved_at: string | null; created_at: string;
}

export interface Conflict {
  id: string; prd_id: string; requirement_key: string | null; description: string;
  positions: { source: string; stakeholder: string | null; position: string }[];
  status: "open" | "resolved"; resolution: string | null; resolved_by: UserBrief | null; resolved_at: string | null;
  detected_by: "guard" | "agent"; created_at: string; prd_title?: string; issue_id?: string;
}

export interface PrdDetail {
  prd: PrdSummary; version: PrdVersion; versions: Omit<PrdVersion, "content">[];
  decisions: { id: string; requirement_key: string; statement: string; status: string; source: string; source_version: number | null; created_at: string }[];
  feedback: { id: string; version: number; author: UserBrief | null; requirement_key: string | null; body: string; status: string; created_at: string }[];
  conflicts: Conflict[]; can_manage: boolean;
}

export interface KeyedChange { key: string; change: "added" | "removed" | "changed"; before?: Record<string, unknown>; after?: Record<string, unknown> }
export interface PrdDiff {
  text: Record<string, { before: unknown; after: unknown }>;
  keyed: Record<string, KeyedChange[]>;
  lists: Record<string, { added: unknown[]; removed: unknown[] }>;
}

export interface KnowledgeDoc {
  id: string; doc_type: string; title: string; rule_key: string | null; source: string; version: number;
  status: "current" | "superseded" | "draft"; supersedes_id: string | null; effective_from: string | null;
  reviewed_at: string | null; issue_id: string | null; metadata: Record<string, unknown>; created_at: string;
  content?: string; score?: number;
}

export interface Notification { id: string; issue_id: string | null; kind: string; title: string; body: string; read_at: string | null; created_at: string }

export interface AuditEvent {
  id: number; actor_type: string; actor_id: string | null; actor_name: string | null; action: string;
  entity_type: string; entity_id: string | null; issue_id: string | null; details: Record<string, unknown>; created_at: string;
}

export interface Member { id: string; email: string; display_name: string; role: Role; joined_at?: string }

export interface EvalCase {
  id: string; category: string; title: string; status: "passed" | "failed" | "skipped" | "not_executed";
  reason?: string | null; duration_ms?: number | null; checks?: { name: string; passed: boolean; detail?: string }[];
}
export interface EvalRunSummary {
  run_id: string; suite: string; started_at: string; finished_at: string; git_commit: string | null; model: string;
  summary: { total: number; passed: number; failed: number; skipped: number; not_executed: number;
    by_category: Record<string, { passed: number; failed: number; skipped: number; not_executed: number }> };
  metrics: Record<string, { value: number | null; n: number; unit?: "ratio" | "ms" | "count" | "usd"; note?: string } | null>;
}
export interface EvalRun extends EvalRunSummary { cases: EvalCase[] }

export type IntegrationState = "not_configured" | "configured" | "verified" | "unavailable";
export interface IntegrationCheck { state: IntegrationState; detail: string; isolation?: string }
export interface IntegrationReport {
  checked_at: string;
  integrations: Record<"database" | "ai" | "github" | "sandbox" | "auth", IntegrationCheck>;
}

