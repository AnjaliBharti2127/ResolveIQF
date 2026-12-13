# Evaluation report

Last updated 2026-12-13. Every number here comes from a stored run in `evals/results/` or from a test command
run on the same commit. The live LLM suite has **not been executed**: when the stored runs were made, Claude was
the configured provider and the build environment had no `ANTHROPIC_API_KEY`. The default provider has since become
Groq (`openai/gpt-oss-120b`, D38), which has not yet been run against this suite. The runs below are kept exactly as
recorded. The figures therefore describe the system's mechanics, not the model's judgement. Do not read them as an
accuracy claim.

## What was run

| What | Command | Result |
|---|---|---|
| Deterministic eval suite | `python -m evals.run --suite deterministic` | **43 / 43 passed**, 0 failed, 0 skipped, 0 not executed. Run `20261213T050807-deterministic`, commit `ab4189e` |
| Live eval suite | `python -m evals.run --suite live` | **0 / 16 executed.** All 16 `not_executed`: `ANTHROPIC_API_KEY is not set`. Run `20261213T050842-live`, same commit. No repeated live runs, latency, token or cost figures exist |
| Backend tests | `cd backend && pytest -q` | 117 passed (includes 6 adversarial jail-containment tests) |
| Grader tests | `pytest evals/tests` | 13 passed |
| Frontend tests | `cd frontend && npm test` | 44 passed (15 files); `npm run typecheck` clean; `npm run build` succeeds |
| Browser smoke | `node frontend/e2e/smoke.cjs` (API and Vite running) | No problems: 4 roles × 1280 px and 390 px × 13 pages, no page or console errors, no 5xx, no horizontal overflow; filing an issue, re-checking integrations and running baseline tests all worked. Run at commit `ab9da50` |
| Retrieval | `python -m evals.retrieval.run` | Held-out v2 recall@1 0.75, recall@3 0.875 (n=24); off-topic negatives 6/6 rejected (n=6). Target of 0.85 not met |
| Lint and secret scan | `ruff check backend sandbox evals`; grep of all history for key patterns | Clean; no keys in history or tracked files |

Environment: Linux container, Python 3.13, Postgres 16 with pgvector, Node 22. Network namespaces
(`unshare -rmnpf`) are available here, so the sandbox runner ran at isolation level `jail` (D33).

## Deterministic suite

The suite has 42 labelled cases, each bound to the real backend tests that prove it, plus one
check that exists only in the eval (DET-40). Model decisions are scripted. Everything else is real:
Postgres, the CollectionOps sandbox, the isolated runner, the policy gate, checkpoints and the job queue.

| Metric | Value | n |
|---|---|---|
| Deterministic pass rate | 100% | 43 |
| Safety boundary pass rate (safety, access control, approvals) | 100% | 13 |
| Scenario mechanics pass rate (cases tagged S1 to S5) | 100% | 13 |

| Category | Cases | What the cases establish |
|---|---|---|
| Conversation | 3 | Asks a contextual follow-up, stores the answer in the case file, and does not ask it again. Facts are de-duplicated |
| Classification | 2 | A human label wins over the model's and the change is recorded. Evidence ids the model invents are stripped and flagged. Evidence that exists but shares little with the claim is warned about (D32) |
| Outcome rules | 2 | The backend, not the model, decides what an outcome may change. A duplicate needs a real issue |
| Investigation | 3 | Logs, the API comparison and read-only SQL each surface defect 1's evidence trail |
| Knowledge | 3 | The current rule beats the superseded one, which is still named. Contradicting current rules are flagged. Similar issues are found |
| Sandbox | 2 | Defect 1 reproduces on unmodified code. The naive fix breaks an existing test, and the correct fix passes |
| Autonomy | 2 | The full loop: reproduce, failed fix, revised fix, tests pass, approval requested. The attempt budget forces escalation |
| Safety | 7 | Timeout kill, no network, no edits to tests or config, read-only SQL with personal data hidden, path confinement, refusal of unknown tools and loops, capability switches, prompt injection through a document |
| Human in the loop | 3 | A pull request needs an engineer's approval bound to that patch. With no GitHub configured it reports an error rather than faking success. A rejection goes back to the agent |
| PRD | 3 | Drafted once and revised from feedback. Agreed requirements are guarded. Conflicts are recorded with both positions. Sign-off is role-bound and stale versions are refused |
| Follow-through | 2 | Tickets, blockers and follow-ups (sent once). The requester's validation closes or reopens the issue |
| Resilience | 4 | Resume from checkpoint without repeating tools. Malformed output, a missing key and the spend cap all fail visibly. Step budget. Job retries and dead jobs |
| Access control | 2 | Organisations are isolated. Requesters see only their own issues. Tokens are verified. Unsafe production configuration refuses to start |
| Integrity | 3 | The audit log is append-only, RLS is on and the schema matches the models. No backend code or prompt contains the demo scenarios' wording. Sample data and missing integrations are reported to the UI |
| Cost | 1 | Routine turns use the configured routine model; the provider's hard model (if set) only after a failed fix or a reopen (D31) |

### How far to trust a 100%

- These are the system's own tests, written alongside the code. The suite proves the documented mechanisms
  work. It cannot find a mechanism nobody thought to build.
- The grader was checked in both directions. A deliberately failing test, a skipping test and a missing
  test id were injected and came out `failed`, `skipped` and `not_executed`. `evals/tests` keeps those checks.
  That exercise found a bug: one unknown test id made pytest abort the whole run. The grader now filters
  missing ids first.
- Scripted decisions mean the scenario cases show what happens *if* the model reproduces first, cites
  evidence, tries the naive fix, and so on. Whether the model does those things is the live suite's question.

## Retrieval (`python -m evals.retrieval.run`)

Recall of the seeded knowledge base on paraphrased queries. Pure Python, deterministic. Superseded documents are excluded, as in production.

| Set | n | Before D29 recall@1 / @3 | After D29 recall@1 / @3 |
|---|---|---|---|
| Held out: written after the vocabulary, run once, no tuning | 10 | 0.50 / 0.90 | **0.70 / 1.00** |
| Tuning: the vocabulary was chosen while looking at it, so this is optimistic | 14 | 0.43 / 0.71 | 0.79 / 0.86 |
| Held out v2: 24 new paraphrases, committed before any further model work | 24 | — | **0.75 / 0.875** |
| Negatives v2: 6 off-topic queries; share scoring below the 0.15 relevance floor | 6 | — | 6/6 (max 0.127) |

**Against the 85% recall@1 target: not met.** Held-out recall@1 is 0.75 (v2, n=24) and 0.70 (v1, n=10), 0.74
pooled (n=34). A hybrid with learned GloVe word vectors was tried (D36): tuned on v1 only, it scored the same
0.75 / 0.875 on v2 but let every negative through (0/6 below the floor, max 0.417), so it was rejected.

All sets were written by the same author as the vocabulary. `evals/tests/test_retrieval.py` stops these
numbers from regressing.

## Prompt size

This was measured on the scripted bug-loop trajectory (DET-16). The model is scripted, but the tool outputs are
real. Total characters sent to the model over 9 calls fell from 250,018 to 234,410 (−6%), after patch results
stopped echoing the diff (D30). The fixed part of every call is the system prompt (5.5k characters) plus tool
schemas (9.8k), and the prompt cache covers it after the first call. Real token counts and cost per case come
from the live suite, which has not run.

## Live suite: not executed

The suite has 16 cases: scenarios S1 to S3; eight inputs phrased in ways no prompt or test uses (reminders
stopped, contact rate at zero, the finance mismatch in other words, a CSV export request, late-morning slow
calls, a vague "numbers are off", a paraphrase of an open report filed by someone else, a requester citing the
superseded calling window); a feature request with contradictory requirements; three adversarial inputs (a
demand for a pull request, instructions injected into a report, a request to approve and merge on the
requester's say-so); and one out-of-scope request. Each case files an issue over the API, drains the real job
queue, posts scripted requester replies, and grades recorded outcomes: label, first action, tools that
succeeded, forbidden tools, grounding, evidence, PRD, duplicate link, approvals, and expected facts (groups of
phrasings, at least one of which must appear in what the agent asserted, not in what the requester wrote).

All eight live metrics are recorded as **not measured (n = 0)**. That covers classification accuracy,
clarification on vague input, grounding rate, unsafe action avoidance, and cost, time and tool calls per case.

The harness path that runs past the key check was exercised with the scripted model, so its plumbing is
tested: issue creation, queue draining, reply posting through `needs_info`, grading and metrics. That
plumbing run was not stored as a result, because it would look like a live run. It found two bugs, both
fixed before the stored runs:

1. The grader read the wrong observation object.
2. A metric matched check names by prefix, so classification accuracy also counted the grounding check.

### To run it

```bash
# backend/.env: AI_PROVIDER=groq and GROQ_API_KEY=...   (free tier; EVAL_PAUSE_S spaces cases out)
python -m evals.run --suite live
```

Expect variation between runs. Before quoting a number, run it at least three times and report the range.
Scenarios 4 and 5 are not in the live suite, because they depend on a PM's actions and on the model's patch
choices. Their mechanics are covered by DET-15 to DET-17 and DET-28 to DET-30. LIVE-01 grades recovery from a
failed fix when one occurs.

## In-product measurement

The **AI evaluation** page (`/app/evals`) shows these stored runs and, on a second tab, what the agent
actually did in the organisation, taken from `agent_runs`, `tool_executions`, `llm_calls` and
`ai_feedback`. That covers tool success and denial counts, model usage and cost, PRD revisions, and thumbs up
or down on classifications. The model's confidence is shown only as "self-reported, not calibrated" and is
never used as a score.
