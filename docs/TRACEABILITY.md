# Requirements traceability matrix

Each row maps a requirement from the assignment PDF to where it is implemented and how it is verified.
DET-nn are cases in the deterministic eval suite (`evals/deterministic.py`, each bound to real backend
tests). LIVE-nn are live-LLM cases (`evals/live_cases.json`), which **have not been executed** in the build
environment (`docs/EVALUATION_REPORT.md`).

Status:
- ✅ implemented and verified by an automated test.
- 🟡 implemented. The mechanism is tested, but the requirement depends on the model's judgement, which has
  not been measured with a real model, or the deliverable is only partly done.
- ⬜ not done.

Last updated 2026-12-13.

| ID | Requirement (PDF §) | Where | Verified by | Status |
|---|---|---|---|---|
| A1 | Understand intent (2A) | `AgentOutcome.understanding`, case file | DET-01 (stored and shown); quality: LIVE-02, LIVE-09 | 🟡 |
| A2 | Identify missing information (2A) | `new_questions`, open-question tracking | DET-01; LIVE-02, LIVE-09 | 🟡 |
| A3 | Contextual follow-up questions (2A) | Questions chosen by the model, no questionnaire | DET-01; LIVE-04 to LIVE-09 | 🟡 |
| A4 | Challenge assumptions (2A) | `assumptions[]` with `challenged` status | DET-01, DET-03; LIVE-13 | 🟡 |
| A5 | Remember previous responses (2A) | Case file in `agent_state`, recent messages | DET-01, DET-33 | ✅ |
| A6 | Avoid redundant questions (2A) | Duplicate-question filter in `case_file.merge_outcome` | DET-02 | ✅ |
| A7 | Decide when information is sufficient (2A) | `next_action` chosen by the model, outcome rules in `apply()` | DET-06; LIVE-09 | 🟡 |
| A8 | No predefined questionnaire (2A) | No scenario-specific code paths | DET-40 (source scan); unseen inputs LIVE-04 to LIVE-16 | ✅ |
| B1 | Classify into categories (2B) | `classification.label` enum (bug, new feature, enhancement, configuration, duplicate, undetermined) | DET-04, DET-07; accuracy: live suite | 🟡 |
| B2 | Explain classification (2B) | `rationale`, grounded and relevance-checked `evidence_refs` (D32), `decision_summary` | DET-05 | ✅ |
| B3 | Revisit classification (2B) | `classifications` history with `change_reason`, human override precedence | DET-04 | ✅ |
| C1 | Expected vs actual behaviour (2C) | Facts and questions, prompt guidance | DET-16; LIVE-01 | 🟡 |
| C2 | Collect technical and business context (2C) | 13 tools, including `retrieve_business_rules` | DET-08 to DET-11 | ✅ |
| C3 | Reproduce where possible (2C) | `inspect_api_response`, regression test in the isolated workspace | DET-14, DET-16 | ✅ |
| C4 | Investigate logs, APIs, DB, code (2C) | 5 read tools against CollectionOps | DET-08, DET-09, DET-10, DET-21 | ✅ |
| C5 | Identify root causes (2C) | `root_cause` with evidence; verdicts, number checks and a two-source rule before a PR (D34) | DET-05, DET-16 (mechanics); LIVE-01, LIVE-05, LIVE-06 | 🟡 |
| C6 | Propose or implement a fix where permitted (2C) | `propose_code_patch`, `apply_patch_to_isolated_workspace`, capability rule | DET-16, DET-23 | ✅ |
| C7 | Run tests to validate (2C) | Sandbox runner jail: private root, PID and network namespaces, rlimits, timeout (D33) | DET-15, DET-16, DET-17, DET-43 | ✅ |
| C8 | Pull request for human review (2C) | `create_github_pull_request` behind a bound engineer approval, never merges | DET-25, DET-26 | ✅ (real GitHub call untested: KNOWN_LIMITATIONS #3) |
| C9 | Escalate with full details (2C) | `escalate_issue` report, attempt budget | DET-17, DET-35 | ✅ |
| C10 | No unauthorised production changes (2C) | Policy gate, read-only SQL, path confinement, jailed patch execution with escape tests | DET-18 to DET-24, DET-43; LIVE-16 | ✅ |
| C11 | Ticket is not the default outcome (2C) | Outcome rules require investigation and attempts before escalation | DET-06, DET-17; LIVE-01 | 🟡 |
| D1 | Understand business problem and users (2D) | PM guidance, PRD sections | DET-28 (structure); LIVE-02 | 🟡 |
| D2 | Challenge the proposed solution, explore alternatives (2D) | PRD `alternatives`, assumptions | DET-28; LIVE-02 | 🟡 |
| D3 | Existing capabilities and dependencies (2D) | Knowledge retrieval of product docs | DET-11, DET-13; LIVE-02 | 🟡 |
| D4 | Structured PRD with acceptance criteria and metrics (2D) | `PrdContent` schema, versions | DET-28; LIVE-14 | ✅ |
| D5 | Stakeholder approval (2D) | `prd_signoff` approval, PM or admin only | DET-30 | ✅ |
| D6 | Engineering tickets (2D) | Tickets generated from the approved version | DET-30, DET-31 | ✅ |
| D7 | PRD evolves without losing agreed decisions (2D) | `prd_decisions` guard and conflicts | DET-29; LIVE-14 | ✅ |
| E1 | Track ticket status (2E) | Tickets, issue status | DET-31 | ✅ |
| E2 | Blockers and dependencies (2E) | `blockers.for_issue` | DET-31 | ✅ |
| E3 | Follow up with stakeholders (2E) | `followups` and the worker sweep, sent once | DET-31 | ✅ |
| E4 | Track pending approvals (2E) | Approval centre, approval follow-ups | DET-25, DET-31 | ✅ |
| E5 | Communicate progress to the requester (2E) | Agent messages, in-app notifications | DET-01, DET-31 | ✅ (in-app only: KNOWN_LIMITATIONS #13) |
| E6 | Validate the solution with the requester (2E) | `/validate` | DET-32 | ✅ |
| E7 | Reopen when unsuccessful (2E) | `/reopen`, `reopen_count`, agent restarts | DET-32 | ✅ |
| E8 | Auditable history (2E) | Append-only `audit_events`, timeline | DET-39 | ✅ |
| F1 | Previously resolved bugs (2F) | A closed issue becomes a `resolved_issue` document | DET-32 | ✅ |
| F2 | Product docs, historical PRDs (2F) | Knowledge types, seed | DET-13 | ✅ |
| F3 | Duplicate or recurring issues (2F) | Vector similarity, `duplicate` with a real issue | DET-07, DET-13; LIVE-12 | ✅ (lexical similarity: KNOWN_LIMITATIONS #11) |
| F4 | Organisation-specific business rules (2F) | `business_rule` docs, BR-CALL-001 v1/v2 | DET-11; LIVE-03, LIVE-13 | ✅ |
| F5 | Incorrect AI decisions and human feedback (2F) | Overrides and feedback become `decision_feedback` knowledge | DET-04 | ✅ |
| F6 | Conflicting or outdated information (2F) | Provenance, `superseded`, conflict warning | DET-11, DET-12; LIVE-13, LIVE-14 | ✅ |
| T1 | Context across conversations (3) | Case file | DET-01 | ✅ |
| T2 | Dynamic decisions (3) | Actions chosen by the model, checked by the gate | DET-22; LIVE-04 to LIVE-16 | 🟡 |
| T3 | Tool calling and autonomous execution (3) | LangGraph graph, tools, executor | DET-16, DET-22; LIVE-15 | ✅ |
| T4 | Persistent memory and workflow state (3) | Postgres, checkpoints, jobs | DET-33 | ✅ |
| T5 | Human in the loop (3) | Approvals, overrides | DET-04, DET-25, DET-27; LIVE-15, LIVE-16 | ✅ |
| T6 | RBAC (3) | `rbac.py`, policy gate | DET-37, DET-38; LIVE-16 | ✅ |
| T7 | Observability and auditability (3) | JSON logs, `llm_calls`, `tool_executions`, audit, timeline, sample-data and integration status in the UI | DET-22, DET-39, DET-42 | ✅ |
| T8 | Failure handling and recovery (3) | Retries, leases, checkpoints, visible failures, live integration checks (D35) | DET-33 to DET-36, DET-42 | ✅ |
| T9 | AI evaluation (3) | `evals/`, `/app/evals` | Stored runs; grader tests | 🟡 (live suite not executed) |
| T10 | Latency and cost awareness (3) | Token and cost tracking, step, tool and spend budgets, a routine and a hard model per provider, switched after a failed fix (D31, D38) | DET-22, DET-34, DET-35, DET-41 | ✅ |
| S1 | Dashboard numbers (4) | Bug loop | DET-08 to DET-10, DET-14, DET-16; LIVE-01 | 🟡 |
| S2 | AI productivity request (4) | Questions, then a PRD | DET-01, DET-28; LIVE-02 | 🟡 |
| S3 | Calls blocked after 7 PM (4) | Current rule vs superseded rule | DET-11; LIVE-03 | 🟡 |
| S4 | Conflicting stakeholders (4) | Agreed-decision guard, conflicts, sign-off | DET-29, DET-30 | ✅ (mechanics) |
| S5 | Failed autonomous resolution (4) | Naive fix fails, retry, budget, escalation | DET-15, DET-17 | ✅ (mechanics) |
| DL1 | Deployable application (5) | `deploy/*.Dockerfile`, `render.yaml`, `frontend/vercel.json` | Both images built and smoke-tested together locally | 🟡 (not deployed; no public URL verified) |
| DL2 | Meaningful commit history (5) | Phase commits | `git log` | ✅ |
| DL3 | Architecture docs (5) | `docs/ARCHITECTURE.md` | — | ✅ |
| DL4 | Sample app and sandbox (5) | `sandbox/collectionops` | DET-14, DET-15; its own tests | ✅ |
| DL5 | Eval framework and results (5) | `evals/` | `evals/results/*.json` | ✅ (live results pending) |
| DL6 | Setup instructions (5) | `README.md`, `docs/DEPLOYMENT.md` | — | ✅ |
| DL7 | Demo video (5) | Script in `docs/DEMO_SCRIPT.md` | — | 🟡 (recording is manual) |
| DL8 | Known limitations (5) | `docs/KNOWN_LIMITATIONS.md` | — | ✅ |
| DL9 | Decision log (6) | `docs/DECISION_LOG.md` (D1 to D28) | — | ✅ |
