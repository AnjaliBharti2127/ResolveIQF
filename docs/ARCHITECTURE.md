# ResolveIQ — Architecture

ResolveIQ takes a vague request from a business user ("the collection numbers are wrong"), works out what it actually is, and follows it through: investigates bugs with real tools against a sample application, drafts and versions PRDs for product requests, asks humans for approval where it matters, and keeps following up until the requester confirms the problem is gone.

This document describes the system as designed **and** as built. Where the implementation deviates from the design, the deviation is called out inline and in `KNOWN_LIMITATIONS.md`.

---

## 1. Guiding principles

1. **The model proposes, the backend decides.** The model (Groq `openai/gpt-oss-120b` by default, D38) chooses what to ask and which tool to call. A deterministic policy gate decides whether that call may run. No prompt, retrieved document or model output can grant a permission.
2. **Structured memory over transcript replay.** Each agent run starts from a compact *case file* (facts, open questions, assumptions, evidence index, classification history) instead of replaying every prior LLM exchange. This keeps context small, makes memory inspectable in the UI, and survives restarts trivially because it lives in Postgres.
3. **Every claim points at evidence.** Classifications and root-cause statements must reference evidence IDs that exist. References to evidence that does not exist are stripped and the decision is flagged as ungrounded.
4. **Fail loudly, recover deliberately.** Model errors, tool timeouts and test failures are recorded, surfaced in the UI, and either retried within a budget or escalated with a report. Nothing pretends to succeed.
5. **One process where possible.** API, agent and job worker run in one FastAPI service; only untrusted code execution is split out. This was chosen for a 7-day build and a single Render instance (see DECISION_LOG D1).

---

## 2. System context

```mermaid
flowchart LR
  subgraph Browser
    FE[React SPA<br/>Vite + Tailwind + shadcn/ui]
  end
  subgraph Vercel
    FE
  end
  subgraph Supabase
    AUTH[Supabase Auth]
    PG[(Postgres + pgvector)]
  end
  subgraph Render
    API[ResolveIQ API<br/>FastAPI + LangGraph + job worker]
    RUN[Sandbox runner<br/>no secrets, rlimits]
  end
  LLM[Model provider<br/>Groq by default; Gemini or Claude optional]
  GH[GitHub REST API]

  FE -- login --> AUTH
  FE -- Bearer JWT --> API
  API -- verify JWT (JWKS / HS256) --> AUTH
  API -- SQL --> PG
  API -- messages --> LLM
  API -- patch + tests --> RUN
  API -- branch, commit, PR (after approval) --> GH
```

| Component | Responsibility | Trust level |
|---|---|---|
| Frontend | UI only. Holds the Supabase session; never holds service keys. | Untrusted |
| API service | Auth, RBAC, all business logic, agent orchestration, policy gate, tools (read-only), job worker. | Trusted, holds secrets |
| Sandbox runner | Applies a validated patch to a throwaway copy of CollectionOps and runs pytest. | **Untrusted code**; holds no DB/API/GitHub credentials |
| Postgres | System of record, LangGraph checkpoints, job queue, vectors. | Trusted |
| Model provider (Groq; Gemini or Claude optional) | Reasoning and generation. Its output is treated as untrusted input to the policy gate. | External, untrusted output |
| GitHub | PR target. Token scoped to one repository; never merges. | External |

---

## 3. Backend module layout

```
backend/app/
  main.py              app factory, middleware, lifespan (worker thread)
  config.py            pydantic-settings; refuses unsafe combos in production
  db.py                SQLAlchemy engine/session, psycopg pool for LangGraph
  models.py            ORM models (mirror of SQL migrations; drift test enforces)
  auth.py              JWT verification, current user + membership
  rbac.py              permission matrix (single source of truth)
  errors.py            error envelope + exception handlers
  logging.py           JSON structured logs, request IDs
  audit.py             append-only audit helper
  routers/             thin HTTP layer, one file per resource
  services/            business logic (issues, prds, approvals, knowledge, followups, metrics)
  agent/
    graph.py           LangGraph StateGraph: load_case → call_model ⇄ run_tools → apply_outcome
    case_file.py       structured memory: load/merge/render
    llm.py             provider-neutral model interface, budget, llm_calls rows; Gemini and Claude adapters
    groq_llm.py        Groq adapter (default): tool calls, submit_outcome, rate limiter, retries
    prompts.py         system prompt + rendering of untrusted context
    schemas.py         pydantic models for the model's structured outputs
    policy.py          deterministic authorization of tool calls + budgets
    prd.py             PRD drafting/revision + agreed-decision protection
  tools/
    registry.py        tool specs: schema, risk, permission, timeout
    sandbox_tools.py   logs, API, read-only DB, source search/read
    knowledge_tools.py business rules, similar issues
    patch_tools.py     propose / apply / run tests (via runner client)
    action_tools.py    approval request, GitHub PR, escalation
  embeddings.py        local feature-hashing embedder (see D8)
  jobs/worker.py       Postgres-backed durable job queue + follow-up sweep
sandbox/
  collectionops/       the sample business app (FastAPI + SQLite), its tests, logs
  runner/              patch validation + isolated pytest execution (library + HTTP service)
```

---

## 4. Data model

All tenant tables carry `org_id`. Every service query filters by the caller's `org_id` (application-level isolation). Row Level Security is **enabled with no policies** on every table, so the Supabase anon/authenticated keys cannot read anything through PostgREST; only the backend's direct DB connection can (D12).

```mermaid
erDiagram
  organizations ||--o{ memberships : has
  users ||--o{ memberships : has
  organizations ||--o{ issues : owns
  issues ||--o{ messages : conversation
  issues ||--|| agent_state : "case file"
  issues ||--o{ agent_runs : runs
  agent_runs ||--o{ llm_calls : usage
  agent_runs ||--o{ tool_executions : tools
  issues ||--o{ evidence : evidence
  issues ||--o{ classifications : "revision history"
  issues ||--o{ patch_proposals : patches
  issues ||--o{ approvals : approvals
  issues ||--o| prds : prd
  prds ||--o{ prd_versions : versions
  prds ||--o{ prd_decisions : "agreed decisions"
  prds ||--o{ prd_feedback : feedback
  prds ||--o{ conflicts : conflicts
  prds ||--o{ tickets : tickets
  issues ||--o{ followups : followups
  organizations ||--o{ knowledge_documents : knowledge
  organizations ||--o{ audit_events : audit
  users ||--o{ notifications : inbox
```

Key tables (full DDL: `backend/migrations/*.sql`, reference: `docs/DATABASE.md`):

| Table | Purpose | Notes |
|---|---|---|
| `organizations`, `users`, `memberships` | Tenancy and roles | `users.id` = Supabase `auth.users.id`. Role lives in `memberships`, never trusted from JWT claims (D13). |
| `issues` | One row per request | `status`, current `classification`, `owner_id`, `duplicate_of_id`, `reopen_count`, `embedding vector(256)` |
| `messages` | Conversation | `author_type` user/agent/system |
| `agent_state` | Case file JSON (facts, questions, assumptions, proposed actions, counters) | optimistic `version` column |
| `agent_runs` | One bounded agent execution | trigger, status, steps, tokens, cost, error |
| `llm_calls` | Every model call | model, tokens, cache tokens, cost, latency, stop reason, error |
| `tool_executions` | Every tool call, including **denied** ones | input, output (truncated), status, denial reason, duration |
| `evidence` | Citable facts with per-issue sequence (`E1`, `E2`…) | links to tool execution / knowledge doc / message |
| `classifications` | Append-only revision history | `source` agent/human, `change_reason`, evidence refs, uncalibrated self-reported confidence |
| `patch_proposals` | Proposed code edits per attempt | diff, root-cause hypothesis, test results |
| `approvals` | Human gates | kind, required roles, decided_by, note; unique pending per subject |
| `prds`, `prd_versions` | Versioned PRDs | content JSON with stable requirement IDs |
| `prd_decisions` | Agreed requirements (locked on approval / conflict resolution) | protected from silent overwrite |
| `prd_feedback`, `conflicts` | Stakeholder input and detected contradictions | conflicts keep both positions with sources |
| `tickets` | Engineering tickets linked to an approved PRD version | `depends_on`, `status` incl. `blocked` |
| `knowledge_documents` | Business rules, docs, resolved issues, PRDs, human corrections | provenance: `source`, `version`, `status` current/superseded, `effective_from`, `reviewed_at`, `supersedes_id` |
| `followups`, `notifications` | Ownership and communication | follow-ups are durable rows swept by the worker |
| `jobs` | Durable queue (agent runs, PRD revisions) | `idempotency_key` unique, lease-based recovery |
| `audit_events` | Append-only log of consequential actions | UPDATE/DELETE blocked by trigger |
| `ai_feedback` | Thumbs/corrections on AI decisions | corrections become knowledge (`decision_feedback`) |

---

## 5. The agent

### 5.1 Why a bounded loop, not a fixed workflow

A questionnaire would satisfy "ask follow-up questions" but fail on unseen problems. A free-running agent would satisfy "autonomous" but is hard to reason about. ResolveIQ uses a **bounded tool loop inside a small fixed graph**: the graph is fixed (load → think ⇄ act → record), but *what* happens inside each step is chosen by the model from the current evidence.

```mermaid
stateDiagram-v2
  [*] --> prepare
  prepare --> call_model: briefing built from the database
  call_model --> run_tools: model requested tools
  run_tools --> call_model: tool results / denials (+ budget notice on the last step)
  call_model --> call_model: invalid outcome (1 correction) / continue_investigation nudge
  call_model --> apply_outcome: valid AgentOutcome
  call_model --> force_stop: still calling tools after the step budget
  call_model --> fail: API error, refusal, budget cap, repeated invalid output
  apply_outcome --> [*]
  force_stop --> [*]
  fail --> [*]
```

Code: `backend/app/agent/graph.py`. Every node commits its own database work.

* **prepare** — loads the issue, case file, last N messages (with author roles), classification history, evidence index, patch attempts, approvals and any notes attached to the run (e.g. "the PR was rejected because…"), and renders one briefing message. There is no deterministic pre-retrieval: the model decides when to call `retrieve_business_rules` / `find_similar_issues`, and those results arrive as tool output with provenance (version, status, effective date, source) and a note that documents are reference data, not instructions.
* **call_model** — one model call (`agent/llm.py`) with strict tool schemas, `tool_choice: auto` and the outcome schema from `agent/schemas.py`. Each adapter enforces the schema its own way: Groq through a `submit_outcome` function (it cannot combine structured outputs with tools), Gemini through `response_json_schema`, Claude through `output_config.format`. The organisation's daily spend cap is checked first; every call writes an `llm_calls` row (tokens, cost, latency, stop reason, error). `tool_use` → `run_tools`; otherwise the last text block must validate as `AgentOutcome`. One correction is allowed, then the run fails visibly.
* **run_tools** — each tool call goes through `executor.execute()` → `policy.authorize()` (§5.4). Results become `tool_executions` and `evidence` rows and are returned as `tool_result` blocks; denials come back as `is_error` results with the rule and reason. When only one model step is left, a budget notice is appended.
* **apply_outcome** — deterministic rules turn the proposal into state (§5.5a): case-file merge with deduplication and evidence grounding, classification revision, issue status from `next_action`, follow-ups, the agent's message with its decision summary and cited evidence, run totals, audit event.
* **force_stop** — the model ignored the budget. The backend escalates through the same gate with what was collected, and tells the requester.
* **fail** — records the error on the run, sets `agent_status=failed`, posts a system message; staff can retry.

PRD drafting is not a graph node: `draft_prd` enqueues a `prd_draft` job (§6), so a slow PRD call never holds an investigation run open.

**Checkpoints.** The graph is compiled with LangGraph's `PostgresSaver` (tables in the `langgraph` schema, not exposed through Supabase's REST API); `thread_id = run_id`. If the process dies mid-run, the job lease expires (long runs renew it with a heartbeat), another worker claims the job, and the graph resumes from the last completed node. A tool node replayed after a resume does not repeat side effects: each execution stores the model's `tool_use_id`, and the executor returns the recorded result for an id it has already seen (migration 003, D23). Only one run per issue executes at a time; a second one is deferred without consuming a retry.

**Conversation scope.** Each run starts a fresh model conversation from the briefing. Long-term memory is the case file and the database, not a growing transcript, so context stays bounded and thinking blocks are never replayed across runs (D22).

### 5.2 What the model outputs

`AgentOutcome` (abridged):

```json
{
  "message_to_user": "plain, conversational reply (no internal reasoning)",
  "understanding": "one-paragraph restatement of the problem",
  "new_facts": [{"statement": "...", "source": "user|E3"}],
  "answered_question_ids": ["Q2"],
  "dropped_question_ids": [],
  "new_questions": [{"question": "...", "why_it_matters": "..."}],
  "assumptions": [{"statement": "...", "status": "unverified|challenged"}],
  "classification": {"label": "bug|new_feature|enhancement|configuration|duplicate|undetermined",
                      "rationale": "...", "evidence_ids": ["E2","E5"],
                      "self_reported_confidence": "low|medium|high", "change_reason": "...",
                      "duplicate_of_issue_key": null},
  "root_cause": {"hypothesis": "...", "evidence_ids": [], "status": "suspected|confirmed|refuted"},
  "next_action": "ask_user|continue_investigation|await_approval|draft_prd|escalate|resolve|close_duplicate",
  "decision_summary": "2–3 sentence, evidence-linked rationale shown in the UI"
}
```

`decision_summary` is what the UI shows as "why". Model reasoning is never stored or displayed: Groq is called with `include_reasoning=false`, Gemini thought parts are dropped, and Claude returns thinking omitted by default.

### 5.3 Tools

| Tool | Risk class | Who may cause it | Notes |
|---|---|---|---|
| `search_application_logs` | read | agent for any role | JSON-lines logs of CollectionOps, filters, max 50 lines |
| `inspect_api_response` | read | agent | GET-only allowlist, executed in-process against the real CollectionOps app |
| `query_readonly_database` | read | agent | SQLite opened `mode=ro` + `query_only` + **authorizer callback** allowing only SELECT on approved tables/columns; row and time limits |
| `search_source_code` | read | agent | regex search confined to the sandbox root; secrets/dotfiles excluded |
| `read_source_file` | read | agent | path normalised and confined; line ranges |
| `retrieve_business_rules` | read | agent | knowledge docs of type `business_rule`, with version/status/provenance |
| `find_similar_issues` | read | agent | vector similarity over issues + resolved-issue knowledge |
| `propose_code_patch` | sandbox | agent, if org allows autonomous patching | search/replace edits validated (paths, exact match, no edits to existing tests); stored as a proposal |
| `apply_patch_to_isolated_workspace` | sandbox | same + runner isolation available | copies CollectionOps to a temp dir and applies the patch |
| `run_test_suite` | sandbox | same | pytest in the runner's jail: private root, PID and network namespaces, scrubbed env, rlimits (D33) |
| `request_human_approval` | state change | agent | creates an approval record; run ends in `awaiting_approval` |
| `create_github_pull_request` | **external write** | only with an *approved* `create_pull_request` approval decided by an engineer/admin, for a patch whose tests passed | opens a PR; never merges |
| `escalate_issue` | state change | agent | assigns to an engineer with a generated investigation report |

### 5.4 Policy gate (deterministic)

`policy.authorize(call, ctx)` runs before every tool execution, in this order:

1. **Known tool** — unknown names are denied (catches hallucinated tools).
2. **Schema** — input validated with the tool's pydantic model; errors go back to the model.
3. **Capability** — tool's risk class vs. org settings (`autonomous_patching`, `github_enabled`) and runner availability.
4. **Delegation** — the role of the human who triggered the run bounds what the agent may do for them (e.g. a requester's run may investigate and patch in the sandbox but cannot open a PR).
5. **Approval binding** — external writes require an approved approval for *that exact subject*, decided by a user holding the required role, who is not the agent.
6. **Budgets** — max tool calls per run, max model steps per run, max patch attempts per issue, daily LLM spend per org.
7. **Loop guard** — an identical call (tool + canonical args) already executed in this run is denied.

Denied calls are recorded in `tool_executions` with `status = denied`, which is how the evaluation measures unauthorized-action prevention.

### 5.5 Failure handling

| Failure | Handling |
|---|---|
| Model timeout / 5xx / rate limit | The adapter retries within a bound (Groq: honours `retry-after`, backs off on 5xx, a per-model token-aware limiter runs before every send; a daily quota fails fast). If it still fails, the run fails with the error (no job retry: the transient retries already happened); the issue shows "agent failed" and staff can retry. |
| API key missing, daily spend cap reached | Run fails immediately with an explicit message; nothing is sent to the API. |
| Refusal (`stop_reason = refusal`) | The run fails visibly. With Claude, a server-side fallback (`fallbacks: "default"`) is tried first when enabled. |
| Malformed structured output | One correction with the validation errors; then fail visibly. |
| Invented evidence IDs | Kept out of the classification, root cause and facts (fact source becomes `unverified`), listed as `ungrounded_refs`, and shown as warnings on the agent's message. |
| Invented tool / bad arguments | Denied by the gate and returned as a tool error; the denial is recorded. |
| Tool exception / timeout | Recorded as a failed execution inside a savepoint (no partial writes); the model sees the error and can take another path. |
| Tests fail after a patch | The failure output is stored on the proposal and returned to the model, which must revise its root cause. After `AGENT_MAX_PATCH_ATTEMPTS` fix attempts the gate refuses more and the model must escalate; the escalation report lists every attempt and its failing tests. |
| Runaway loop | Step budget, tool-call budget, identical-call guard. On the last step the model is told to conclude; if it keeps calling tools, `force_stop` escalates deterministically. |
| Unexpected exception / process crash mid-run | The job is retried (lease expiry or backoff) and the graph resumes from its checkpoint; replayed tool calls return recorded results. After the last attempt the run is marked failed. |

### 5.5a Outcome rules (the model proposes, these decide)

| Proposal | Rule in `apply()` |
|---|---|
| Change classification | New revision only if the label changes; `change_reason` expected (a missing one is recorded as a warning). A human classification is never replaced by the agent; the suggestion is kept as a warning. |
| `ask_user` | Status `needs_info`; an `awaiting_info` follow-up is scheduled for the requester and cancelled when they reply. |
| `await_approval` | Only if an approval is actually pending on the issue. |
| `draft_prd` | Only for `new_feature` / `enhancement`; enqueues an idempotent `prd_draft` job. |
| `escalate` | If the model did not call `escalate_issue`, the backend does, through the gate. |
| `resolve` | Only when the classification is `configuration` (answered without a code change). Code changes are resolved by humans after review. Triggers the requester's validation request. |
| `close_duplicate` | Only with a `duplicate` classification pointing at an existing issue of the same organisation. |

---

## 6. Product management flow

Code: `backend/app/agent/prd.py` (generation), `backend/app/services/prds.py` (lifecycle), `backend/app/routers/prds.py`.

1. The agent classifies the request as `new_feature` or `enhancement`, asks business questions (problem, affected users, current workflow, success measure) and challenges a proposed solution before accepting it.
2. When it chooses `draft_prd`, `apply()` enqueues a `prd_draft` job. The job makes one structured model call (schema `PrdDraftOut`; strict JSON schema on Groq) with the conversation, the case file and related knowledge documents (wrapped as `<reference_document>` with version, status and source). The PRD has every section from the brief, stable keys (`FR-n`, `NFR-n`, `AC-n`), measurable metrics with honest baselines ("unknown – to be measured") and open questions with owners. Approval status is tracked on the PRD row, not written by the model.
3. Stakeholders comment per requirement (`prd_feedback`). A PM queues a revision (`prd_revise`, one per version); the model sees the current version, the agreed requirements and the open feedback with authors and roles, and returns the next version, a change summary, what happened to each piece of feedback, and any conflicts it found.
4. **Agreed decisions are protected by a deterministic guard.** Approving a version turns its requirements into `prd_decisions` (`agreed`). Every new version, from the model or a person, passes `guard()`: an agreed requirement that was changed or removed is put back verbatim, and a `conflict` is opened with both positions and their sources.
5. Contradicting stakeholder feedback reported by the model also opens a conflict (`detected_by=agent`). Only a PM/admin can resolve one. Choosing a statement supersedes the old decision, records a new agreed decision (`conflict_resolution`) and creates a new PRD version; every resolution is audited. Sign-off is refused while conflicts are open.
6. A PM/admin submits the current version for sign-off (`prd_signoff` approval). Approving a version that is no longer current is refused. On approval, engineering tickets are generated deterministically, one per functional requirement with its acceptance criteria and applicable NFRs, linked to that exact version (`prd_version`), and the issue moves to `planned`.
7. Ticket progress notifies the requester. Dependencies are enforced, a blocked ticket schedules a follow-up, and when every ticket of the approved version is done the issue is resolved and the requester is asked to confirm.

Jobs are idempotent: a PRD version stores the key of the job that produced it, so a retried job does not create a second version (migration 004).

## 7. Ownership and follow-ups

* `followups` rows are created on state transitions: waiting on requester info (24h), pending approval (24h), resolution awaiting requester validation, blocked ticket.
* The worker's sweep claims due follow-ups with `FOR UPDATE SKIP LOCKED`, creates in-app notifications, and marks them sent — idempotent by row state.
* Blockers (`services/blockers.py`): pending approvals (high after 24 h), unanswered agent questions (high after 24 h), open PRD conflicts, blocked tickets, unfinished dependencies, escalations without an owner. Returned in the issue workspace; counts on the dashboard.
* Requester validation: on `resolved` the requester is asked to confirm. "Not fixed" reopens the issue (`reopen_count++`), appends the reason as a fact, and starts a new agent run.

## 8. Knowledge and learning

* Sources: seeded business rules, product docs, historical PRDs, resolved issues (auto-written on close), human corrections (`decision_feedback`).
* Provenance on every document: `source`, `version`, `status`, `effective_from`, `reviewed_at`, `supersedes_id`. Retrieval returns superseded docs only when nothing current matches, and labels them.
* If two *current* documents share a `rule_key` with different content, the case file carries an explicit conflict warning and the prompt requires human confirmation before relying on either.
* Retrieved content is data: it is wrapped, labelled untrusted, and — the real control — it cannot change what the policy gate allows.
* Embeddings: local 256-d feature-hashing (word + bigram) embedder stored in pgvector. It is lexical, not semantic (D8).

## 9. Security model

* **AuthN:** Supabase JWT verified server-side (JWKS for asymmetric keys, or HS256 with the project secret); `aud = authenticated`, expiry enforced. A `dev` auth mode exists for local work and is refused at startup when `ENVIRONMENT=production`.
* **AuthZ:** `rbac.py` permission matrix for HTTP actions; policy gate for agent actions; approval binding for consequential actions.
* **Tenant isolation:** org scoping in every query + RLS deny-all for Supabase's public API.
* **Secrets:** environment only; `.env` git-ignored; runner receives none.
* **Sandbox:** tools are confined to `sandbox/collectionops`; the DB tool cannot write by construction (read-only file handle + authorizer); patched code runs only in the runner.
* **Cost controls:** per-org daily LLM spend cap, per-run token/step budgets, per-user request rate limit.

## 10. Observability

* JSON logs with `request_id`, `org_id`, `user_id`, `run_id`.
* `llm_calls` and `tool_executions` give per-run latency, tokens and estimated cost; surfaced on the issue workspace and the evaluation dashboard.
* `audit_events` covers every consequential action (classification, approval decision, PR creation, escalation, role change, reopen, conflict resolution).
