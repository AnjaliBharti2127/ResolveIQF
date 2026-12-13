# ResolveIQ

**Development disclosure:** This project was developed with substantial AI coding assistance, including Claude Code. This source export omits the original Git history; it is not a record of independent authorship.

ResolveIQ is an AI agent that takes vague business requests and follows them through to a resolution. Given
"the dashboard numbers are wrong", it asks what it needs to know. It then investigates a real application's logs,
APIs, database and code, reproduces the defect with a failing test, tries a fix in an isolated workspace, and asks
an engineer before opening a pull request. Given "we need AI to improve productivity", it asks questions, then
drafts a versioned PRD that a PM signs off. In both cases it keeps following up until the requester confirms the
problem is solved.

The model proposes; the backend decides. Every tool call passes a deterministic policy gate (permissions, risk
class, budgets, approvals) before it runs. The outcome rules that change an issue's state live in code, not in the
prompt.

**Status, honestly:**
- Built and tested: the backend (163 tests), frontend (46 tests) and a deterministic evaluation (43/43 cases passed).
- Model provider: Groq with `openai/gpt-oss-120b` by default (D38); Gemini and Claude are optional.
- Not yet measured: the agent's judgement on a real model across the live suite. The stored live runs predate the
  Groq default and are recorded as *not executed* (no Claude key then). Real Gemini runs were made but ended on the
  free tier's 20-requests-a-day quota (`docs/KNOWN_LIMITATIONS.md`, 1a). Groq has not yet been called from the
  build environment; `python -m scripts.ai_smoke` verifies it.
- Not yet deployed. The deployment config has only been built and smoke-tested locally.

See `docs/EVALUATION_REPORT.md` and `docs/KNOWN_LIMITATIONS.md`.

## What's in the repo

| Path | What it is |
|---|---|
| `backend/` | FastAPI app. `app/agent/` is the agent: a LangGraph graph, the policy gate, prompts and schemas. `app/tools/` has the 13 tools. Also SQL migrations, seed data and tests |
| `sandbox/collectionops/` | CollectionOps, the sample collections app the agent investigates. It has two documented defects and one intentional compliance rule |
| `sandbox/sandbox_runner/` | Applies patches to throwaway copies of CollectionOps and runs pytest under isolation |
| `frontend/` | React, TypeScript, Vite and Tailwind. 15 pages |
| `evals/` | Deterministic and live evaluation suites, runner and stored results |
| `deploy/`, `render.yaml`, `frontend/vercel.json` | Container images and hosting config |
| `docs/` | Architecture, decisions (D1 to D38), traceability, evaluation report, limitations, security review, demo script, viva Q&A |

## Run it locally

You need Python 3.13, Node 22, and Postgres 16 with the `pgvector` extension.

```bash
python3.13 -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements-dev.txt
cp backend/.env.example backend/.env          # set GROQ_API_KEY (console.groq.com)
createdb resolveiq && createdb resolveiq_test
```

```bash
cd backend && python -m scripts.migrate && python -m scripts.seed   # seed also builds the sandbox database if missing
```

```bash
uvicorn app.main:app --reload --port 8000       # API, agent and job worker in one process
```

In a second terminal:

```bash
cd frontend && cp .env.example .env && npm install && npm run dev
```

### Windows (PowerShell)

Run from the folder that contains `backend` and `frontend`. Postgres 16 with `pgvector` must be running.

```powershell
# backend, first terminal (first time only: py -3.13 -m venv .venv)
.\.venv\Scripts\Activate.ps1
cd backend
pip install -r requirements.txt
python -m scripts.migrate
python -m scripts.seed
uvicorn app.main:app --port 8000
```

```powershell
# frontend, second terminal
cd frontend
npm install
npm run dev
```

Put `GROQ_API_KEY=...` in `backend\.env` (copied from `backend\.env.example`). Patch testing needs Linux
namespaces, so on Windows the agent reports "Local patch testing needs Linux" for `run_test_suite` unless the
backend runs under WSL2 or `SANDBOX_MODE=remote` points at a Linux runner. Everything else works on Windows.

Open http://localhost:5173 and pick a demo account. Each role sees different things:

- Riya and Dana are requesters.
- Arjun is an engineer.
- Meera is a PM.
- Sam is an admin.

The agent runs on Groq by default (`AI_PROVIDER=groq`, `GROQ_MODEL=openai/gpt-oss-120b`, D38). Gemini
(`AI_PROVIDER=gemini`, D37) and Claude (`AI_PROVIDER=anthropic`) are optional. There is no automatic fallback
between providers. Check the key, the models and your real rate limits with one command (4 small requests):
`cd backend && python -m scripts.ai_smoke`, and add `--issue NW-1` to retry an issue through the running backend. Without the selected provider's key everything except the agent works. Filing an issue then shows an explicit
"not configured" message from the agent instead of a made-up reply.

## Tests and evaluation

```bash
cd backend && pytest -q                               # 104 tests, against a real Postgres (resolveiq_test)
```

```bash
cd frontend && npm run typecheck && npm test && npm run build
```

```bash
python -m evals.run --suite deterministic             # 43 cases; no API key needed
node frontend/e2e/smoke.cjs                           # browser smoke: 4 roles x 2 widths x every page (API + Vite running)
```

```bash
python -m evals.run --suite live                      # 16 cases; needs the provider key; EVAL_PAUSE_S spaces cases out
```

Results go to `evals/results/`. The **AI evaluation** page in the app shows them. In the results, passed,
failed, skipped and not-executed cases are always counted separately.

## Deploying

The API and the sandbox runner go to Render (`render.yaml`), the frontend to Vercel, and the database and auth to
Supabase. Step by step, including how to link demo accounts to Supabase users: `docs/DEPLOYMENT.md`.

## Documentation

- `docs/ARCHITECTURE.md`: components, data model, agent graph, failure handling
- `docs/DECISION_LOG.md`: 28 decisions with alternatives and costs
- `docs/TRACEABILITY.md`: every requirement and what verifies it
- `docs/EVALUATION_REPORT.md`, `docs/KNOWN_LIMITATIONS.md`, `docs/SECURITY_REVIEW.md`
- `docs/DEMO_SCRIPT.md`: walkthrough of the five scenarios
- `docs/VIVA_QA.md`: likely questions and straight answers
