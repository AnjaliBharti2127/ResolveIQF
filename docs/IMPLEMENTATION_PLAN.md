# Implementation Plan

Companion to `ARCHITECTURE.md`. This file holds the requirement analysis, API and page plan, roadmap, risks and the live implementation checklist. The requirements traceability matrix with current status is in `TRACEABILITY.md`.

## 1. Requirement analysis

The brief (`AI Engg Assignment 2026-27`) has six capability areas (A–F), eleven technical expectations, five mandatory scenarios and eight deliverables. Reading between the lines, the evaluators will:

* feed **unseen** problem statements → nothing may key off scenario wording;
* inject **contradictions and failures** → recovery paths must be real and visible;
* ask for a **live change to a core workflow** → the agent loop must be small and readable (`agent/graph.py`, `agent/policy.py`, `agent/prompts.py`);
* ask **how we know the AI is right** → measured evaluation with labelled cases, not self-reported confidence.

What the scenarios actually test:

| Scenario | What must be true in the system |
|---|---|
| 1. "Collection dashboard is showing incorrect numbers" | Agent asks what "incorrect" means (which metric, which date, compared to what), then gathers evidence with real tools: API response vs read-only DB totals vs reconciliation warnings in logs vs source. Root cause cites evidence; fix proposed and tested in the sandbox; PR after approval. |
| 2. "We need AI to improve agent productivity" | Classified as feature/enhancement *without* inventing the solution; asks which productivity metric, which users, current baseline; challenges "AI" as the solution; retrieves existing productivity capability; PRD with measurable metrics; open questions recorded rather than guessed. |
| 3. "Can't call customers after 7 PM, please fix" | Initial read as bug is plausible; retrieval finds business rule BR-CALL-001 (current v2) and a superseded v1; logs show `CALL_WINDOW_RESTRICTED`; config file shows window; classification revised to configuration/compliance with `change_reason`; agent explains and offers a policy-change path (needs compliance approval) rather than "fixing" it. |
| 4. Conflicting stakeholders | Agreed requirement exists (approved PRD v1). Stakeholder B's feedback contradicts it or stakeholder A. Conflict row with both positions + sources; agreed text kept in v2; PM resolves; resolution audited. |
| 5. Failed autonomous fix | Patch applied, tests fail, failure output preserved, agent revisits hypothesis (the naive fix breaks `reversed_amount`), second attempt or escalation with full report after the attempt budget. |

## 2. API contract (v1)

All routes under `/api/v1`, JSON, Bearer JWT. Errors use one envelope:

```json
{"error": {"code": "forbidden", "message": "Role requester lacks permission approvals:decide", "request_id": "…", "details": {}}}
```

| Method & path | Permission | Purpose |
|---|---|---|
| GET `/health`, `/health/ready` | public | liveness / DB readiness |
| GET `/auth/config` | public | which auth mode the frontend should use |
| POST `/auth/dev-login` | dev mode only | token for a seeded user |
| GET `/me` | any member | user, org, role, permissions |
| GET/POST `/issues` | issues:read / issues:create | list (filters) / create (starts agent run) |
| GET/PATCH `/issues/{id}` | issues:read / issues:manage | detail / owner, priority, status |
| POST `/issues/{id}/messages` | requester-of-issue or issues:manage | reply; queues an agent run (202) |
| GET `/issues/{id}/workspace` | issues:read | case file, classifications, evidence, tools, patches, approvals, runs |
| GET `/issues/{id}/timeline` | issues:read | merged activity stream |
| POST `/issues/{id}/classification` | classification:override | human correction (recorded as feedback + knowledge) |
| POST `/issues/{id}/validate` | requester-of-issue | confirm fix or reopen |
| POST `/issues/{id}/reopen` | requester-of-issue or issues:manage | reopen with reason |
| POST `/issues/{id}/agent/retry` | issues:manage or requester | re-queue a failed run |
| POST `/issues/{id}/feedback` | issues:read | thumbs/correction on an AI decision |
| GET `/runs/{id}` | issues:read | run status, steps, tokens, cost |
| GET `/approvals`, POST `/approvals/{id}/decision` | approvals:read / role-specific | approval centre |
| GET `/prds`, `/prds/{id}`, `/prds/{id}/compare` | prds:read | PRD studio |
| POST `/prds/{id}/feedback` | prds:feedback | stakeholder comment |
| POST `/prds/{id}/revise` | prds:manage | queue agent revision incorporating feedback |
| POST `/prds/{id}/submit` | prds:manage | request sign-off approval |
| GET `/conflicts`, POST `/conflicts/{id}/resolve` | prds:read / conflicts:resolve | conflict resolution |
| GET `/tickets`, PATCH `/tickets/{id}` | tickets:read / tickets:update | engineering tickets |
| GET/POST `/knowledge`, POST `/knowledge/{id}/versions`, GET `/knowledge/search` | knowledge:read / knowledge:manage | knowledge base |
| GET `/notifications`, POST `/notifications/{id}/read` | self | inbox |
| GET `/audit` | audit:read | audit log |
| GET `/org`, PATCH `/org/settings`, GET `/org/members`, POST `/org/members`, PATCH `/org/members/{user_id}` | org:read / org:manage | settings and roles |
| GET `/sandbox/tree`, `/sandbox/file`, `/sandbox/logs`; POST `/sandbox/tests` | sandbox:read / sandbox:run | sandbox explorer |
| GET `/metrics/overview`, `/metrics/agent` | metrics:read | dashboards from real rows |
| GET `/evals/latest` | metrics:read | stored evaluation results |
| POST `/internal/jobs/tick` | `X-Cron-Secret` | wake the worker from an external cron |

## 3. Roles and permissions (summary — `backend/app/rbac.py` is authoritative)

| Permission | requester | engineer | product_manager | admin |
|---|---|---|---|---|
| create issues, converse on own issues | ✓ | ✓ | ✓ | ✓ |
| read all org issues | own only | ✓ | ✓ | ✓ |
| manage issues (owner, status) | | ✓ | ✓ | ✓ |
| override classification | | ✓ | ✓ | ✓ |
| decide `create_pull_request` approvals | | ✓ | | ✓ |
| decide `prd_signoff` approvals, resolve conflicts, manage PRDs | | | ✓ | ✓ |
| PRD feedback | ✓ | ✓ | ✓ | ✓ |
| manage knowledge | | ✓ | ✓ | ✓ |
| run sandbox tests manually | | ✓ | | ✓ |
| audit log, metrics | | ✓ | ✓ | ✓ |
| org settings, roles | | | | ✓ |

## 4. Frontend pages

| # | Page | Route | Main APIs |
|---|---|---|---|
| 1 | Landing | `/` | — |
| 2 | Login | `/login` | Supabase Auth or `/auth/dev-login` |
| 3 | Overview | `/app` | `/metrics/overview`, `/notifications` |
| 4 | New issue | `/app/issues/new` | POST `/issues` |
| 5 | AI investigation workspace | `/app/issues/:id` | `/issues/:id/workspace`, messages, runs |
| 6 | Issue board | `/app/issues` | GET `/issues` |
| 7 | Issue detail & timeline | `/app/issues/:id/activity` | `/issues/:id/timeline` |
| 8 | PRD studio + compare | `/app/prds/:id` | `/prds/*` |
| 9 | Conflict resolution | `/app/conflicts` | `/conflicts` |
| 10 | Approval centre | `/app/approvals` | `/approvals` |
| 11 | Knowledge base | `/app/knowledge` | `/knowledge` |
| 12 | Sandbox explorer | `/app/sandbox` | `/sandbox/*` |
| 13 | AI evaluation | `/app/evaluation` | `/evals/latest`, `/metrics/agent` |
| 14 | Audit log | `/app/audit` | `/audit` |
| 15 | Settings & roles | `/app/settings` | `/org/*` |

## 5. Roadmap

Each phase ends with tests run, the checklist updated and a commit.

1. **Foundation** — monorepo, config, DB + migrations + seed, auth (Supabase JWT + dev mode), RBAC, org isolation, core CRUD for every entity, errors, logging, health, tests.
2. **Sandbox + tools** — CollectionOps app, seeded data, real logs, documented defects + compliance rule, the 13 tools, runner with isolation, tests proving defects and fixes.
3. **Agent core** — LLM wrapper, schemas, prompts, policy gate, LangGraph graph with Postgres checkpoints, job worker, retrieval, classification revisions, scripted-model tests.
4. **Product management + ownership** — PRD drafting/versioning, agreed-decision guard, feedback, conflicts, sign-off, tickets, follow-ups, validation/reopen.
5. **Frontend** — 15 pages against real APIs, states, theme, tests, build.
6. **Hardening** — evidence linking, feedback/corrections, metrics, budgets, restart test, injection test, cleanup.
7. **Evaluation** — 30+ cases, deterministic + live, JSON + report, dashboard.
8. **Deployment** — Dockerfiles, render.yaml, vercel.json, DEPLOYMENT.md, smoke tests.
9. **Final review** — README, diagrams, compliance table, demo script, viva prep.

## 6. Risks and limitations (known up front)

| Risk | Impact | Mitigation |
|---|---|---|
| No Claude API access from the build environment | Live behaviour unmeasured during build | Scripted-model tests for all mechanics; live suite ready to run; results marked `not_executed` until run |
| No Supabase access from the build environment | Supabase-specific auth path untested live | JWKS + HS256 verification unit-tested with generated keys; dev mode for E2E; DEPLOYMENT.md smoke checklist |
| Render has no nested containers / user namespaces may be blocked | Weaker sandbox in hosted mode | Separate runner service without secrets; refuse-by-default without netns; documented |
| Render free tier sleeps | Follow-ups late, first request slow | External cron to `/internal/jobs/tick`; documented |
| LLM non-determinism | Scenario demos vary run to run | Evaluate over labelled cases; demo script describes acceptable variations |
| Lexical embeddings | Weak duplicate detection on paraphrases | Agent also sees candidates and judges; limitation documented |
| Scope (15 pages, 13 tools, PM flow) in one week | Shallow features | Prioritise end-to-end flows; mark anything partial explicitly |

## 7. Implementation checklist

Status legend: ✅ done and tested · 🟡 partial · ⬜ not started. Updated at the end of each phase.

| Phase | Item | Status |
|---|---|---|
| 0 | Planning docs (CLAUDE.md, ARCHITECTURE, IMPLEMENTATION_PLAN, DECISION_LOG, TRACEABILITY) | ✅ |
| 1 | Foundation: schema (21 tables, RLS, append-only audit), migrations, seed, Supabase/dev JWT auth, RBAC, org isolation, issues/conversation/classification/approvals/knowledge/notifications/follow-ups/jobs/audit/metrics APIs, error envelope, JSON logs, health — 36 tests. PRD/ticket/sandbox HTTP endpoints are placeholders until phases 2 and 4. | ✅ |
| 2 | Sandbox + tools | ✅ CollectionOps app with 2 documented defects + compliance rule, netns/rlimit runner, 13 tools, policy gate, executor, sandbox explorer API |
| 3 | Agent core | ✅ LangGraph graph with Postgres checkpoints, Claude wrapper (strict tools, JSON output, fallback, spend cap), outcome rules, approval effects, crash-resume with idempotent tool replay; 19 scripted-model tests. Live-model runs not executed here (no network route to the Claude API) |
| 4 | PM + ownership | ✅ PRD draft/revise jobs (idempotent), agreed-decision guard, feedback, model- and guard-detected conflicts with PM-only resolution, sign-off with stale-version check, deterministic tickets, dependencies, blockers, progress notifications; 10 tests |
| 5 | Frontend | ✅ 15 pages (workspace, PRD studio, approvals, conflicts, knowledge, sandbox, evaluation, audit, settings); 41 Vitest tests; checked in the browser in light, dark and mobile layouts |
| 6 | Hardening | ✅ Security review (`docs/SECURITY_REVIEW.md`). Fixed: Supabase sign-in as a seeded user returned 500 (D28); refused sign-ins were silent; no dependency manifest |
| 7 | Evaluation | 🟡 Deterministic suite 40/40 passed; live suite (11 cases) built and its plumbing tested, not executed (no API key or network route here) |
| 8 | Deployment config | 🟡 API and runner images built and smoke-tested together locally; Render and Vercel config written; **not deployed** |
| 9 | Final review | ✅ README, traceability, demo script, viva Q&A, limitations |
