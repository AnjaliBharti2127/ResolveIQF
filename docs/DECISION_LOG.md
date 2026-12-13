# Decision Log

Each entry: the decision, why, what else was considered, and what it costs us. Entries are appended as the build progresses; later revisions reference the original entry rather than rewriting it.

---

### D1 — One backend service plus a separate sandbox runner
**Decision.** API, agent orchestration and the job worker run in one FastAPI process. Only the execution of patched code is split into a separate runner.
**Why.** A 7-day build and a single Render instance. Splitting the agent into its own service would add a network hop, a second deploy and distributed failure modes without a user-visible benefit. Untrusted code execution is the one place where a process/container boundary buys real security, so that is where the boundary goes.
**Alternatives.** Microservices (agent, PRD, knowledge services) — rejected as ceremony. Celery + Redis workers — rejected, see D9.
**Cost.** Agent runs share CPU with the API. Acceptable at demo scale; the job queue makes moving the worker to its own process a config change (`WORKER_ENABLED`).

### D2 — Case-file memory instead of replaying the LLM transcript
**Decision.** Each run builds one prompt from a structured case file (facts, open/answered questions, assumptions, evidence index, classification history, last N messages) rather than replaying every prior API exchange.
**Why.** (a) Bounded context and cost regardless of conversation length. (b) Memory becomes inspectable and editable — the UI shows exactly what the agent "knows". (c) Redundant-question avoidance becomes checkable: answered questions are explicit. (d) Avoids carrying model-bound thinking blocks across runs, which current Claude models validate against the original conversation.
**Alternatives.** Full transcript replay (simple, but grows unbounded and hides state); vector memory of messages (fuzzy recall of what was asked is exactly the wrong property for "don't ask twice").
**Cost.** The model may lose nuance not captured as a fact. Mitigated by always including the last N raw messages.

### D3 — LangGraph checkpoints per run, domain tables as the record
**Decision.** LangGraph's `PostgresSaver` checkpoints in-flight runs (`thread_id = run_id`). Durable business state lives in normal tables.
**Why.** Checkpoints are an opaque serialisation optimised for resumption, not for queries or audit. Using them as the system of record would make the UI, metrics and audit depend on LangGraph internals.
**Alternatives.** Thread per issue with the case file inside the checkpoint — rejected: unqueryable, and a LangGraph upgrade could strand history. No checkpointer — rejected: the brief requires recovery of interrupted work.
**Cost.** Two persistence mechanisms. They have different jobs and the boundary is documented.

### D4 — Native tool use with strict schemas + JSON output format for the final outcome
**Decision.** Tools are declared with `strict: true` JSON schemas; the final turn is constrained with `output_config.format` and re-validated with pydantic.
**Why.** Native tool calls give the model a natural way to gather evidence step by step. The structured outcome gives the backend a contract to validate. Forced `tool_choice` is unavailable on the current Opus model, so a forced "decide" tool was not an option.
**Alternatives.** A single JSON "plan" listing tool calls (no interleaving of evidence and reasoning); free-text parsing (fragile).
**Cost.** Two schemas to maintain (tool inputs, outcome). Both live in `agent/schemas.py` and `tools/registry.py`.

### D5 — Deterministic policy gate between model and tools
**Decision.** Every tool call passes `policy.authorize()` — known tool, schema, capability, delegation, approval binding, budget, loop guard.
**Why.** Prompt-level instructions are not a security boundary; prompt injection via retrieved documents is realistic. The gate makes "the model asked for it" irrelevant to whether it happens.
**Cost.** Some legitimate model ideas are denied; denials are returned to the model with reasons so it can adapt, and are logged for evaluation.

### D6 — Plain SQL migrations with a tiny runner
**Decision.** Numbered `.sql` files applied by `scripts/migrate.py`, tracked in `schema_migrations`.
**Why.** The same files can be pasted into the Supabase SQL editor, reviewed by anyone who reads SQL, and include RLS/trigger/extension statements that ORMs handle awkwardly.
**Alternatives.** Alembic autogenerate — rejected: autogenerate misses pgvector types, RLS and triggers, and adds a second source of truth anyway.
**Cost.** ORM models must mirror the SQL. A schema-drift test compares ORM metadata to the migrated database.

### D7 — Synchronous SQLAlchemy + background job worker
**Decision.** Sync SQLAlchemy sessions; FastAPI runs sync endpoints in its threadpool. Long agent work runs in the job worker, not in requests.
**Why.** Agent runs take 10–90 s. Holding HTTP requests that long breaks on proxies and gives no recovery. Sync code is easier to read and debug; there is no throughput reason for async at this scale.
**Alternatives.** Async SQLAlchemy end-to-end; running the agent inline in the request.
**Cost.** The UI polls for progress (D20).

### D8 — Local feature-hashing embeddings in pgvector
**Decision.** A 256-dimension signed feature-hashing embedder over words and bigrams, stored in `vector(256)` columns, queried with cosine distance.
**Why.** Claude has no embeddings endpoint; adding a second paid provider adds a key, cost and network dependency that the demo environment cannot reach. Hashing is deterministic (testable), free and good enough for duplicate detection when wording overlaps.
**Alternatives.** Voyage/OpenAI embeddings (true semantic similarity), sentence-transformers locally (heavy image, model download at build).
**Cost.** **It is lexical, not semantic.** "Dialer is slow" and "calls take forever to connect" will not match well. This is documented in KNOWN_LIMITATIONS; the `embeddings.py` interface allows swapping a real model without schema change beyond dimension.

### D9 — Postgres as the job queue
**Decision.** A `jobs` table with `FOR UPDATE SKIP LOCKED` claiming, leases, attempts, backoff and a unique `idempotency_key`.
**Why.** Durable, transactional with the rest of the data, no extra infrastructure. Interrupted jobs are recovered when their lease expires.
**Alternatives.** Celery/RQ + Redis (another service, another failure mode), APScheduler in-memory (lost on restart — fails the brief).
**Cost.** Polling latency (~1 s). Render free tier sleeps, so scheduled follow-ups can be late; a protected `/internal/jobs/tick` endpoint lets an external cron wake it.

### D10 — Patches as search/replace edits, not unified diffs
**Decision.** `propose_code_patch` takes `{path, find, replace}` edits; `find` must match exactly once. The unified diff is generated by us for display and PRs.
**Why.** Models produce subtly malformed unified diffs (line counts, context). Exact-match edits either apply or fail with a clear reason.
**Cost.** Large refactors are awkward. Out of scope for this agent.

### D11 — Read-only DB access enforced by SQLite's authorizer
**Decision.** The CollectionOps database is opened `?mode=ro`, `PRAGMA query_only=ON`, and an authorizer callback permits only SELECT/READ on allowlisted tables and columns (customer phone numbers are not readable).
**Why.** SQL keyword filtering is bypassable. The authorizer is evaluated by the engine for every operation of the compiled statement.
**Cost.** The sandbox uses SQLite, not Postgres. Equivalent production control would be a read-only DB role plus column privileges.

### D12 — App-level tenant scoping + RLS deny-all
**Decision.** The backend scopes every query by `org_id`. RLS is enabled on every table with no permissive policies.
**Why.** The backend connects with a privileged role (RLS bypassed), so app-level scoping is the real control. RLS deny-all closes the side door of Supabase's auto-generated REST API, which would otherwise expose tables to anyone holding the public anon key.
**Alternatives.** Per-request `SET ROLE authenticated` + JWT claims for RLS policies — stronger defense in depth, but doubles the authorization logic. Noted as future work.

### D13 — Roles stored in the database, not in JWT claims
**Why.** Role changes take effect immediately; no custom Supabase auth hooks needed; the frontend cannot influence its role.

### D14 — Dev auth mode, refused in production
**Decision.** `AUTH_MODE=dev` lets local users obtain a backend-signed HS256 token for a seeded user. Startup fails if `AUTH_MODE=dev` and `ENVIRONMENT=production`.
**Why.** Allows end-to-end local runs and tests without a Supabase project, without a code path that could be accidentally exposed.

### D15 — Default model and cost posture
**Decision.** `claude-opus-5-5`, effort `medium`, configurable by env (`ANTHROPIC_MODEL`, `ANTHROPIC_EFFORT`). Server-side refusal fallback enabled.
**Why.** Classification and investigation quality is the product; the per-org daily spend cap bounds cost. Cost is estimated per call from published per-token prices kept in `agent/llm.py`.
**Cost.** Estimated cost is an estimate (does not model fallback repricing).

### D16 — Separate deterministic tests from live LLM evaluation
**Decision.** Deterministic tests use a *scripted model* (a test double that replays a fixed sequence of model responses) to exercise the real graph, gate, tools, runner and persistence. Live evaluations call Claude and are scored by rubric; when no API key is available they are recorded as `not_executed`, never as passed.
**Why.** Software correctness (does the gate block X, does recovery work) must be reproducible and free; model behaviour (does it ask the right question) can only be measured live.
**Cost.** The scripted model can hide prompt problems; that is what the live suite is for.

### D17 — GitHub PR through the REST API, never merge
**Decision.** Create branch → commit changed files via the contents API → open PR. The token is a fine-grained PAT scoped to one repository with `contents:write` and `pull_requests:write`. No merge endpoint is called anywhere.

### D18 — Polling for run progress instead of WebSockets/SSE
**Why.** Works through every proxy and on Render's free tier, trivially recoverable after reconnect, and the run's events are already rows in the DB. 2-second polling while a run is active only.

### D19 — Hand-written shadcn/ui components
**Decision.** The shadcn components used are written into `frontend/src/components/ui` by hand (shadcn is copy-in source by design) on top of Radix primitives.
**Why.** The shadcn CLI fetches from a registry host not reachable from the build environment. The result is the same code ownership model.

### D20 — Sandbox isolation levels
**Decision.** The runner executes pytest with a scrubbed environment, rlimits (CPU, memory, file size, processes), wall-clock timeout, and a fresh network namespace (`unshare -rn`) when the kernel allows it. If network isolation is unavailable, the runner refuses unless `SANDBOX_ALLOW_NO_NETNS=true` is set *and* the runner holds no secrets (the separate-service deployment). The API service in production never executes patched code itself (`SANDBOX_MODE=local` is refused in production).
**Alternatives.** Docker-in-Docker / Firecracker per test run — not available on Render; gVisor — not available.
**Cost.** On Render, the runner service has outbound network. It holds no credentials and only a copy of the sample app, which bounds the damage. Documented in KNOWN_LIMITATIONS.

### D21 — Approved actions execute deterministically
**Decision.** When a human approves a `create_pull_request` approval, the backend invokes the PR tool itself (through the same policy gate, with the approver as actor) instead of waiting for a new agent run to choose to call it.
**Why.** A human approved a specific patch. Whether it is carried out should not depend on a non-deterministic model step. The model can still request approval and can still call the tool; the gate treats both paths the same way.
**Found in.** Plan self-review, before implementation.

### D22 — Strict tools + JSON output format, fresh conversation per run
**Decision.** Each agent run is a new Claude conversation built from the case file and database. Tools are sent with `strict: true` and `tool_choice: auto`; the final answer is constrained with `output_config.format` (JSON schema generated from `AgentOutcome`) and validated again with pydantic. Effort is configurable (default `medium`), thinking stays adaptive and its content is never stored or shown.
**Why.** Opus 5.5 rejects forced `tool_choice`, so a "final answer tool" pattern is not available; the output format gives the same guarantee without forcing. A fresh conversation per run keeps context bounded and avoids replaying thinking blocks across runs (preserved-thinking checks). Memory that matters is structured (facts, questions, assumptions, evidence) and testable.
**Alternatives.** One long transcript per issue (unbounded context, harder to test, thinking-replay constraints); a final "submit_outcome" tool (cannot be forced on this model); free-text parsing (fragile).
**Found in.** Phase 3 implementation.

### D23 — Tool calls are idempotent across a resume
**Decision.** Every tool execution stores the model's `tool_use_id` (unique per run). When a resumed run replays a tool node, the executor returns the recorded result for ids it has already executed.
**Why.** The plan assumed "tools are read-only or idempotent". That is not true for `propose_code_patch` or `escalate_issue`, which create rows. A crash between a committed tool call and the next checkpoint would otherwise duplicate the side effect.
**Found in.** Phase 3, while writing the crash-recovery test.

### D24 — Deterministic outcome rules and forced handover
**Decision.** `apply()` decides what an outcome may change (§5.5a in ARCHITECTURE). The agent may only resolve `configuration` issues, never overrides a human classification, and cannot wait for an approval that does not exist. If the model exceeds its step budget, the backend escalates to an engineer itself.
**Why.** These are consequential state changes. Keeping them outside the model makes them testable and stops a confident but wrong model from closing real bugs.
**Alternatives.** Trust `next_action` as given (simpler, but the model would effectively authorize status changes).

### D25 — Tickets are generated deterministically from the approved version
**Decision.** On PRD sign-off the backend creates one ticket per functional requirement, attaching the acceptance criteria that reference it and the NFRs, with `prd_version` set to the approved version. No model call.
**Why.** Tickets must trace exactly to what was approved. A model could merge, split or reword requirements, which would break that traceability, and it adds cost and a failure mode at the moment of approval.
**Alternatives.** Ask the model to plan tickets (richer breakdown, sizing). Could be added later as a suggestion that a human accepts.

### D26 — PRD generation runs as its own job
**Decision.** `draft_prd` enqueues a `prd_draft` job instead of being a node in the investigation graph; revisions are `prd_revise` jobs. The job key is stored on the version it creates.
**Why.** A PRD call is long and independent of the investigation loop. As a job it retries on its own, does not hold the issue's run slot, and is idempotent on retry.
**Found in.** Phase 4 implementation (the plan had a `draft_prd` graph node).

### D27 — Strict-schema conversion must not touch field names
**Decision.** `strict_schema()` strips unsupported JSON-schema keywords only from schema nodes, never from `properties` maps.
**Why.** It used to strip any key named `title`, which silently removed the `title` field from the pull-request tool and the PRD output. Found when the PRD schema came out with five properties instead of six; a regression test now checks both schemas.


### D28 — Identity-provider subjects are linked to profiles explicitly, never by email
**Decision.** `users.auth_subject` maps an identity-provider `sub` to an existing profile. It is set only by an administrator with `scripts/link_user.py`, which writes an audit event. A first sign-in whose email matches an unlinked profile gets `403 account_not_linked`, and the sign-in page shows the reason.
**Why.** Seeded demo users have deterministic ids, while Supabase assigns its own. Before this, the first Supabase sign-in as a seeded user hit the unique email constraint and returned a 500. Linking automatically by email would let whoever controls an identity-provider account with that address inherit the profile and its role.
**Alternatives.** Re-keying the user id across every foreign key (fragile). Trusting `email_verified` claims (depends on provider configuration the backend cannot see).

### D29 — A domain concept layer on the hashing embedder, measured on held-out paraphrases
**Decision.** `embeddings.py` maps a small, generic collections-domain vocabulary (call, message, amount, reversal, export, compliance and so on) to shared concept features, added to the hashed word and word-pair features. Stored vectors are recomputed by `scripts/reembed.py`, which seed runs.
**Why.** The pure hashing embedder matched paraphrases poorly (KNOWN_LIMITATIONS #11). No embeddings provider is reachable without a second paid key, and a learned model is a heavy image dependency. On a paraphrase set written after the vocabulary and run once (`evals/retrieval`), recall@1 rose from 0.50 to 0.70 and recall@3 from 0.90 to 1.00 (n=10). On the set the vocabulary was tuned against, recall@1 rose from 0.43 to 0.79 (n=14), which is optimistic.
**Cost.** Hand-maintained vocabulary that helps only in this domain, and it is still not a learned embedding. The groups hold ordinary domain words only; DET-40 still checks that no scenario wording appears in backend code.

### D30 — Patches must cite recorded evidence; the model is not sent its own diff back
**Decision.** `propose_code_patch` refuses a patch that cites no recorded evidence id, stores only the ids that exist, and reports the ones it ignored. Its result gives the model the files and line counts, not the diff. The diff stays on the patch for reviewers and the PR.
**Why.** The root cause an engineer approves could cite evidence that never existed, because classifications were checked for grounding but patches were not. Echoing the diff re-sent the model's own edits on every later step: removing it cut total characters sent on the bug-loop trajectory by 6% (250,018 to 234,410), more with more attempts. Older tool outputs are deliberately not compacted, because rewriting earlier turns would invalidate the prompt cache, and cached reads cost a twentieth of fresh input.

### D31 — Sonnet for routine turns, Opus once an issue has proved hard
**Status.** Superseded as the default by D38 (Groq). Still applies when `AI_PROVIDER=anthropic`; the same routing uses `GROQ_MODEL_HARD`/`GEMINI_MODEL_HARD` for the other providers.
**Decision.** `ANTHROPIC_MODEL` defaults to `claude-sonnet-5-5` for every agent turn. `model_for()` in `graph.py` switches to `ANTHROPIC_MODEL_HARD` (default `claude-opus-5-5`) for an issue that has a fix patch whose tests failed, or that a requester reopened. Both are env-configurable; the model used is recorded on every `llm_calls` row and priced from its own row in the price table. Supersedes the single-model part of the earlier model decision.
**Why.** Most turns are triage, clarifying questions and tool selection, where Sonnet 5.5 costs half as much per token ($2/$10 vs $4/$20 per MTok). A failed patch or a reopen is objective, deterministic evidence that the case is harder than it looked; the decision does not rely on the model judging its own difficulty. Both models accept the same request shape here (strict tools, `tool_choice: auto`, `output_config` effort and JSON schema, `fallbacks: "default"`).
**Not verified.** No live run has been possible in this environment (no API key), so neither model's quality on these tasks nor the cost saving has been measured. The live suite records the model per call, so a run with a key will show both.
**Cost.** A switch mid-issue starts a new prompt-cache namespace for that issue (caches are per model).


### D32 — Cited evidence is checked for relevance as well as existence; it warns, never blocks
**Decision.** `agent/grounding.py` embeds the claim (a classification rationale or a patch root cause) and each cited evidence item's underlying content (tool input and output, knowledge document, or message) with the retrieval embedder. A ref below cosine 0.15 is reported: a warning on the agent's reply and `weakly_related_refs` in the run report for classifications, and `weakly_related_evidence_ids` in the patch tool's result so the model can re-cite.
**Why.** An id that exists can still be beside the point, e.g. a call-latency log cited for a reversed-payments total. Existence checks (D30) cannot see that.
**Calibration.** On the CollectionOps knowledge docs and logs, four generic claims scored 0.24 to 0.56 against related evidence and at most 0.13 against unrelated evidence. That is a small set picked by us, so the floor is a warning threshold, not a measured accuracy.
**Limits.** Similarity, not entailment: evidence that mentions the right words while contradicting the claim passes, and a multi-document search result is related if any document in it is.

### D33 — Patched code runs in a private root, not just a network namespace
**Decision.** `sandbox_runner/jail.py` runs as PID 1 of fresh user, mount, PID and network namespaces
(`unshare -rmnpf`). It builds a root on tmpfs holding only the workspace (read-write), system libraries and the
Python install (read-only), a fresh `/tmp`, a private `/proc` and three device nodes, then `pivot_root`s into it
and detaches the host root, and sets `no_new_privs`. A runner started as root drops the run to uid 65534,
because real root is exempt from the process limit. The runner requires this level (`jail`) unless weaker
isolation is explicitly allowed. Any setup failure exits before the patch runs.
**Why.** With only a network namespace, patched code ran as the runner's user with the host filesystem
visible: it could read other workspaces, the runner's `/proc/<pid>/environ` (its token) and, in development,
the backend's `.env`, and print them into test output that is stored and shown. `chroot` alone is escapable by
a process that holds `CAP_SYS_CHROOT` in its namespace; `pivot_root` plus detaching the old root is not.
**Verified by.** `tests/test_sandbox_containment.py`: six escape probes that deliberately evade the static checks.
**Alternatives.** gVisor or Firecracker per run (stronger, but unavailable on the target hosts); seccomp filters
(would need a native dependency); containers per run (no Docker-in-Docker on the target hosts).
**Cost.** Needs unprivileged user namespaces. Docker's default seccomp profile and most PaaS hosts block them,
so there the runner refuses unless weaker isolation is allowed.

### D34 — Evidence gets a verdict, numbers are checked, and a pull request needs corroboration
**Decision.** `grounding.assess()` gives each cited item a verdict: `outdated` (a knowledge document that is not
the current version), `irrelevant` (similarity below the D32 floor) or `supporting`. Every number of three or
more digits in the claim must appear in a cited item's tool output, in rupees or paise; tool inputs do not
count, so a figure the model typed into its own query cannot verify itself. Classifications get warnings for
each problem. `request_human_approval` for a pull request refuses unless the patch's root cause has supporting
evidence from at least two kinds of source (logs, API, database, source, tests, knowledge), cites no superseded
policy and states no unverified number. The refusal is a tool error the model sees and the timeline records.
**Why.** Similarity alone (D32) let a superseded rule or an invented figure pass as support. Requiring two kinds
of source is the "correlate evidence" step an engineer would expect before reviewing a fix.
**Limits.** Deterministic, not entailment. Contradiction is detected only through numbers and policy versions.
An LLM verifier for claim/evidence pairs was considered and rejected for now: it cannot be evaluated without
live runs, and it would be the model checking itself.

### D35 — Integration status comes from live checks, not from whether settings exist
**Decision.** `services/integrations.py` checks each dependency with a cheap real call: the Claude models
endpoint for both configured model ids (no tokens spent), the GitHub repository, its base branch and push
permission, the runner's isolation level, the Supabase signing keys, and the database. States are
`not_configured`, `configured` (nothing to call), `verified` and `unavailable` with a reason. Results are
cached for 60 seconds; admins can re-check from Settings. The header strip claims live Claude replies only when
the check is `verified`.
**Why.** A key that is set but revoked, a model id the account cannot use, or a token without push rights all
looked "connected" before, and the UI would have presented failures as a working integration.

### D36 — Learned word vectors were tried for retrieval and rejected on held-out evidence
**Tried.** A hybrid embedder: 156 hashed lexical and concept dimensions plus 100 dimensions of
frequency-weighted mean GloVe 6B vectors (50k most frequent words, int8, about 5 MB, fetched from the gensim-data
GitHub release; Hugging Face is not reachable from the build environment). The mixing weight was chosen on the
v1 paraphrase sets only (plateau at 0.3 to 0.5, picked 0.4: v1 recall@1 0.79 to 0.83).
**Measured once on `heldout_v2` (n=24) and `negatives_v2` (n=6), both committed before the experiment:**
recall@1 0.75 and recall@3 0.875, identical to the existing embedder; negatives rejected below the 0.15 floor fell
from 6/6 to 0/6 (max score 0.127 to 0.417).
**Decision.** Not adopted. Mean word vectors make unrelated texts look alike, which would also have disabled the
evidence relevance check (D32, D34) calibrated on the current embedder. Re-tuning after seeing the held-out
results would have been tuning on the test set. The 85% recall@1 target is not met: held-out recall@1 is 0.75
(v2) and 0.70 (v1). A small learned sentence encoder (for example a MiniLM-class model behind an embeddings API
or ONNX runtime) is the next thing to try where the model weights can be downloaded.


### D37 — Gemini is the default model provider; Claude stays optional; no fallback between them
The owner asked for zero AI spend, so the agent now runs on the Google Gen AI SDK (`google-genai`) against the
Gemini API free tier by default (`AI_PROVIDER=gemini`), and Claude remains selectable (`AI_PROVIDER=anthropic`).
The conversation stays in one provider-neutral shape (text, tool_use and tool_result blocks), which is what the
graph, the LangGraph checkpoints and the tests already use; `GeminiLLM` translates it on the way in and out, so
nothing above `agent/llm.py` changed except model routing reading `routine_model`/`hard_model`.

- Model: `gemini-3.8-flash`, the newest Flash model this key could call when checked on 2026-12-13 with one
  real request each (3.8, 3.7, 3.6 and 3.5 Flash answered; `gemini-2.5-flash` returned 404 "no longer available
  to new users"). Override with `GEMINI_MODEL`.
- Tool calls: function declarations from the same strict JSON schemas, automatic function calling disabled, so
  every call still passes `agent/policy.py`. Structured outputs: `response_json_schema` together with tools,
  which this model accepts (verified with a real request).
- Thought signatures are kept on the stored blocks (base64, a private `_gemini_sig` field) and echoed back, as
  Gemini requires for multi-turn tool use. Thought text is never stored or shown. Private fields are stripped
  before a conversation is ever sent to Claude.
- Errors: 401/403/invalid key and 404 (model unavailable) fail at once with a message naming the setting;
  a daily free-tier quota fails at once (retrying cannot help); per-minute 429s, 5xx and timeouts are retried
  with the server's `retryDelay` or exponential backoff from 5 s (5, 10, 20, 40), bounded by
  `GEMINI_MAX_RETRIES` (4) and a total wait budget (`GEMINI_RETRY_MAX_WAIT_S`, 120 s, inside the 300 s job
  lease). The first real NW-1 retry hit a 503 "high demand" that outlasted the original 2/4/8 s backoff, which
  is why it starts at 5 s. The SDK's own retries are off so the bound is ours.
- Cost: free-tier calls are recorded at $0 with their real token counts (`GEMINI_FREE_TIER=true`). If billing
  is ever enabled on the key's project, set it to false and set the per-million prices.
- No fallback: a missing or failing Gemini key fails the run visibly. It never falls back to Claude, which would
  cost money, and the health check only checks the selected provider (model metadata lookups, no generation).
- `gemini_thinking_level=low` by default to save tokens and latency on the free tier.

### D38 — Groq (openai/gpt-oss-120b) becomes the default provider
Gemini's free tier allowed 20 requests a day for `gemini-3.8-flash` on the owner's key, and agent steps took
5 to 240 s, so a single issue could use most of a day's quota. The owner chose Groq with `openai/gpt-oss-120b`.
`app/agent/groq_llm.py` adds it behind the same provider-neutral interface; Gemini and Claude stay selectable.

- Tool calls are OpenAI-style functions, several per reply, kept in order; results go back as `tool` messages
  matched by id. Groq does not combine structured outputs with tool use, so with tools the outcome schema is one
  more function, `submit_outcome`; calling it ends the turn and its arguments are the outcome JSON. An outcome
  submitted alongside other tool calls is dropped until those tools have run. Without tools (PRD drafting) the
  schema is enforced with `response_format` json_schema in strict mode (supported on gpt-oss-120b).
- Rate limits: a per-model client-side limiter (requests and tokens per minute) runs before every send, using
  `GROQ_RPM`/`GROQ_TPM` until the server's `x-ratelimit-*` headers replace TPM and the daily request count.
  A request that can never fit fails at once; a wait longer than `GROQ_RETRY_MAX_WAIT_S` fails visibly.
  It is per process, which matches how the API process runs the job worker.
- Errors: 429 honours `retry-after`; a daily quota (RPD/TPD) fails fast and is remembered until it resets, or
  moves to `GROQ_FALLBACK_MODEL` if one is set (same provider only); 413/oversized and 401/404 are not retried;
  498/5xx and timeouts back off 2, 4, 8 s within `GROQ_MAX_RETRIES`; a malformed tool call (`tool_use_failed`)
  is retried once. The SDK's own retries are off so the bound is ours.
- Token use: `max_completion_tokens` capped at `GROQ_MAX_OUTPUT_TOKENS` (output counts toward TPM); tool results
  older than the latest turn are clipped to `GROQ_OLD_TOOL_RESULT_CHARS` with a note that the full output is
  recorded as evidence (the evidence rows and refs are unchanged, so grounding checks are unaffected);
  `include_reasoning=False`, so reasoning text is neither returned nor stored.
- The Gemini adapter now sets `automatic_continuation=False`: the SDK otherwise could send extra requests inside
  one call, spending quota and time without our retry bounds seeing them.
- Not verified against the live Groq API in the build environment: the owner declined to provide a key there and
  `api.groq.com` is not reachable from it. `python -m scripts.ai_smoke` performs that verification locally.
