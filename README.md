# ResolveIQ

ResolveIQ is an AI-assisted issue resolution and product requirement management platform built for the Autonomous AI Product & Engineering Agent assignment. It takes business requests written in natural language and helps turn them into investigated bugs, actionable product requirements or operational decisions.

The project uses CollectionOps, a sample collections application, to demonstrate investigation against actual logs, API responses, database records and source code. The default AI provider is Groq, using `openai/gpt-oss-120b`.

## Problem statement

Business teams often report problems without enough information for engineers to act. A report such as “The collection dashboard is showing incorrect numbers” does not identify the affected records, expected behaviour or underlying cause. Similarly, a request for improved agent productivity may not define the users, business objectives or acceptance criteria.

These gaps lead to repeated conversations, premature ticket creation and unnecessary engineering work. Tracking the issue after a ticket is created is another challenge.

## Proposed solution

ResolveIQ maintains a persistent case for each request. The agent gathers missing information, classifies the issue and chooses appropriate investigation or requirement-gathering tools. It attempts to resolve bugs in a controlled sample environment and prepares versioned product requirements for feature requests.

The main design decision is to separate model judgement from execution authority. The model proposes actions, but backend rules determine which actions are permitted and how issue state changes. Human approval is required for consequential steps such as opening a pull request or signing off a PRD.

## Key features

- Contextual clarification and classification into bugs, features, enhancements, operational/configuration issues or duplicates, with rationale and human correction.
- Investigation through log search, API inspection, read-only SQL, source inspection and knowledge retrieval.
- Patch proposals, regression testing in temporary workspaces, bounded retries and escalation when a fix fails.
- Versioned product requirement documents (PRDs), acceptance criteria, stakeholder feedback, conflict tracking and engineering tickets after approval.
- Issue tracking, blockers, scheduled in-app follow-ups, requester validation and reopening.
- Knowledge retrieval from business rules, historical PRDs, resolved issues and human feedback, with document version and status tracking.
- Role-based access for requesters, engineers, product managers and administrators, with audit history and integration status.

These workflows are implemented; their behaviour with a live Groq model has not yet been established by the recorded evaluation suite.

## Application screenshots

These screenshots show the local ResolveIQ demonstration using seeded CollectionOps data. The workspace banner reports live Groq configuration, a disconnected GitHub integration and unavailable local patch testing on Windows. The landing-page investigation is illustrative, not a recorded evaluation result.

### Landing page

Introduces the platform and illustrates an evidence-based investigation of a collection dashboard discrepancy.

![ResolveIQ landing page](screenshots/landing-page.webp)

### Requester dashboard

Displays submitted requests, classifications, current workflow states and pending approvals.

![ResolveIQ requester dashboard](screenshots/dashboard.webp)

### Issue management

Shows the searchable issue list, status and classification filters, and list and board view controls.

![ResolveIQ issue management](screenshots/issues.webp)

### Agent workflow and security guardrails

Explains the five stages of issue resolution and the restrictions on database access, code changes and stakeholder decisions.

![ResolveIQ agent workflow and guardrails](screenshots/workflow.webp)

## Technology stack

| Technology | Purpose |
| --- | --- |
| React, TypeScript, Vite, Tailwind CSS | Frontend and workspace interface |
| React Router, TanStack Query, Recharts | Navigation, API state and charts |
| Python 3.13, FastAPI, Uvicorn, Pydantic | Backend API, validation and configuration |
| LangGraph | Agent orchestration and persistent checkpoints |
| Groq Python SDK, GPT-OSS 120B | Model inference and function calling |
| PostgreSQL 16, pgvector, SQLAlchemy, psycopg | Application data, job queue, checkpoints and vector retrieval |
| SQLite | CollectionOps sample application database |
| pytest, Vitest | Backend, sandbox and frontend testing |
| Supabase, Docker, Render, Vercel | Supported authentication and deployment configuration |

## System architecture

```mermaid
flowchart TD
    UI[React frontend] --> API[FastAPI API and job worker]
    API <--> DB[(PostgreSQL and pgvector)]
    API --> Agent[LangGraph agent]
    Agent <--> Groq[Groq model]
    Agent --> Gate[Backend policy gate]
    Gate --> Tools[Investigation and knowledge tools]
    Tools --> Sample[CollectionOps logs, API, SQLite and source]
    Tools --> DB
    Gate --> Runner[Isolated sandbox runner]
    Runner --> Tests[Temporary workspace and pytest]
    Gate --> Approval[Human approval workflow]
    Approval --> GitHub[GitHub PR integration]
```

The frontend communicates with the API and polls for agent progress. The API handles authentication, permissions and business logic. Its background worker claims jobs from PostgreSQL, which also stores issue history, structured memory, evidence, approvals and graph checkpoints.

Keeping the API, agent and worker in one service avoids introducing a separate message broker. Untrusted patch execution is separated into a runner, which can operate remotely without receiving the application's database, model or GitHub credentials.

See [architecture documentation](docs/ARCHITECTURE.md) and the [decision log](docs/DECISION_LOG.md) for the design trade-offs.

## Agent workflow

1. A requester submits an issue. The API stores the initial message and queues an agent run.
2. The agent loads the case file and recent conversation, identifies missing context and asks follow-up questions when needed.
3. It proposes a classification with rationale and evidence references. New information can change the classification; a human override takes precedence.
4. For bugs, the agent can investigate CollectionOps, reproduce the problem, propose a patch and run regression tests. Failed attempts are recorded. The default patch-attempt budget is two, after which unresolved work is escalated.
5. For product requests, the agent drafts or revises a PRD covering the business problem, requirements and acceptance criteria. Conflicting stakeholder inputs are recorded rather than silently replacing agreed decisions. PM approval precedes ticket creation.
6. Operational issues can be investigated against current business rules; duplicate requests must reference an existing issue.
7. The system tracks approvals, tickets and blockers, sends in-app follow-ups and asks the requester to validate the outcome. An unsuccessful resolution can reopen the issue.

## AI integration

The Groq adapter is implemented in `backend/app/agent/groq_llm.py`, with provider selection and usage accounting in `backend/app/agent/llm.py`.

The LangGraph workflow prepares context, calls the model, checks proposed tool calls, executes permitted tools and applies the final structured outcome. The model receives 13 application tools with defined input schemas. Groq uses an additional `submit_outcome` function to return the final outcome for schema validation, rather than combining tool calling with a separate structured-output response format.

Context is maintained in a structured case file containing facts, questions, assumptions, hypotheses, evidence and previous attempts. This is combined with recent messages instead of replaying the entire conversation. Question deduplication and case-file merging are handled in code. PostgreSQL checkpoints and recorded tool executions support recovery without repeating completed tool calls.

Knowledge retrieval uses local feature-hashing vectors with a domain vocabulary layer and pgvector similarity search. It is not a learned sentence-embedding model, and it does not retrain the LLM.

The default reasoning effort is `medium`. An optional harder model can be selected after a failed fix or reopening; otherwise the same model is used. Rate limits, retries, token limits and spend budgets are configurable. The interface exposes decision summaries, evidence and tool activity, not private model reasoning. Other provider adapters remain available, but there is no automatic cross-provider fallback.

## Project structure

```text
resolveiq/
├── backend/
│   ├── app/
│   │   ├── agent/          # Graph, model adapters, memory and policy
│   │   ├── tools/          # Investigation and action tools
│   │   ├── routers/        # HTTP endpoints
│   │   └── services/       # Issue, approval, PRD and job logic
│   ├── migrations/        # PostgreSQL schema
│   ├── scripts/           # Migration, seed and AI smoke checks
│   ├── tests/
│   └── .env.example
├── frontend/
│   ├── src/               # Pages, components and API client
│   ├── e2e/
│   ├── .env.example
│   └── vercel.json
├── sandbox/
│   ├── collectionops/     # Sample application, tests and knowledge
│   └── sandbox_runner/    # Patch execution and isolation
├── evals/                 # Evaluation suites, graders and results
├── deploy/                # API and runner Dockerfiles
├── docs/                  # Design, evaluation and deployment notes
├── PROGRESS.md
└── render.yaml
```

## Local setup (Windows PowerShell)

Prerequisites: Python 3.13, Node.js 22, npm and PostgreSQL 16 with the `pgvector` extension available. The PostgreSQL command-line tools must be on PATH for the database creation commands below. Run commands from the extracted repository root.

### 1. Prepare the backend

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend/requirements-dev.txt
Copy-Item backend/.env.example backend/.env
```

Create the development and separate test databases if they do not already exist:

```powershell
createdb -h localhost -U postgres resolveiq
createdb -h localhost -U postgres resolveiq_test
```

Edit `backend/.env` with your PostgreSQL credentials, a local JWT secret and a Groq API key from [Groq Console](https://console.groq.com/keys). Keep the default development authentication mode.

```powershell
Set-Location backend
python -m scripts.migrate
python -m scripts.seed
python -m scripts.ai_smoke
uvicorn app.main:app --port 8000
```

Seeding also generates the CollectionOps SQLite database if it is missing. The AI smoke command checks the configured provider, model and tool/structured-output round trip. A missing key or provider error is reported rather than replaced with a simulated response.

### 2. Start the frontend

Open a second PowerShell terminal at the repository root:

```powershell
Set-Location frontend
Copy-Item .env.example .env
npm install
npm run dev
```

Open `http://localhost:5173`. The Vite development server proxies `/api` to `http://localhost:8000`. Select a seeded demo account: Riya or Dana (requester), Arjun (engineer), Meera (PM), or Sam (admin).

**Windows limitation:** the full patch execution jail requires Linux namespaces. For patch testing, use a compatible Linux environment (such as WSL2 with the required namespace support) or a remote Linux runner. Native Windows does not provide this isolation. Do not disable isolation to make patch execution succeed.

These commands are based on the repository's setup scripts and configuration; they have not been independently rerun on Windows for this README.

## Environment variables

The backend reads `backend/.env`. A minimal local configuration is:

```dotenv
ENVIRONMENT=development
DATABASE_URL=postgresql+psycopg://postgres:YOUR_PASSWORD@localhost:5432/resolveiq
AUTH_MODE=dev
DEV_JWT_SECRET=YOUR_LONG_RANDOM_LOCAL_SECRET
CORS_ORIGINS=["http://localhost:5173"]
AI_PROVIDER=groq
GROQ_API_KEY=YOUR_GROQ_API_KEY
GROQ_MODEL=openai/gpt-oss-120b
GROQ_REASONING_EFFORT=medium
SANDBOX_MODE=local
SANDBOX_ALLOW_NO_NETNS=false
WORKER_ENABLED=true
```

Additional settings in `backend/.env.example`:

| Variable | Purpose |
| --- | --- |
| `GROQ_MODEL_HARD`, `GROQ_FALLBACK_MODEL` | Optional harder model and same-provider fallback |
| `GROQ_RPM`, `GROQ_TPM`, `GROQ_MAX_OUTPUT_TOKENS` | Client-side rate and output limits |
| `GROQ_FREE_TIER`, `ORG_DAILY_LLM_BUDGET_USD` | Usage accounting and organisation spend cap |
| `SANDBOX_RUNNER_URL`, `SANDBOX_RUNNER_TOKEN` | Remote runner connection; token must match runner's `RUNNER_TOKEN` |
| `SUPABASE_URL`, `SUPABASE_JWT_SECRET` | Production authentication; shared secret only for legacy signing |
| `RESOLVEIQ_GITHUB_TOKEN`, `GITHUB_REPO` | Optional PR integration, scoped to a test repository |
| `GITHUB_BASE_BRANCH`, `GITHUB_SANDBOX_PATH` | PR target branch and sample application path |
| `CRON_SECRET` | Authentication for external job tick requests |

In `frontend/.env`, leave `VITE_API_URL` empty for local development. Set it to the deployed API base URL for hosting. `VITE_SUPABASE_URL` and `VITE_SUPABASE_ANON_KEY` are needed for Supabase authentication.

Never commit actual `.env` files or expose backend credentials through frontend variables.

## Testing and evaluation

With the virtual environment active, run from the repository root:

```powershell
Push-Location backend
python -m pytest -q
Pop-Location
python -m pytest evals/tests -q
python -m evals.run --suite deterministic
python -m evals.retrieval.run
```

Backend tests use a separate `resolveiq_test` database and reset its schema. Set `TEST_DATABASE_URL` if its credentials differ from the defaults. Full containment tests require a compatible Linux host.

```powershell
Push-Location frontend
npm run typecheck
npm test
npm run build
Pop-Location
```

For live evaluation, configure the Groq key and run from the root:

```powershell
python -m evals.run --suite live
```

The live suite uses a separate `resolveiq_eval` database (configurable with `EVAL_DATABASE_URL`) and resets its data. Do not point either test database setting at a development or production database.

### Recorded results

The dated [evaluation report](docs/EVALUATION_REPORT.md) and [progress log](PROGRESS.md) record the following checks. These are historical results, not new runs performed for this README.

| Check | Recorded result |
| --- | --- |
| Backend tests | 117 passed |
| Frontend tests | 44 passed; typecheck and build succeeded |
| Evaluation grader tests | 13 passed |
| Deterministic evaluation | 43/43 passed |
| Safety-boundary cases | 13/13 passed |
| Assignment scenario mechanics | 13/13 passed |
| Live evaluation | 16/16 not executed; no live pass rate measured |
| Held-out retrieval (24 queries) | Recall@1: 0.75; recall@3: 0.875 |

The latest stored [deterministic run](evals/results/20261213T050807-deterministic.md) and [live run](evals/results/20261213T050842-live.md) are dated 13 December 2026. Deterministic evaluations use scripted model decisions with real backend mechanisms. They do not measure the model's independent judgement. The live run predates the Groq default and was not executed because the then-selected provider key was missing. Earlier Gemini experiments encountered service and quota errors; they do not establish successful end-to-end resolution.

### Assignment demonstration coverage

| Scenario | Current evidence |
| --- | --- |
| Incorrect dashboard numbers | Investigation, reproduction and patch mechanics tested deterministically |
| AI for agent productivity | Clarification and PRD mechanics tested deterministically |
| Calls blocked after 7 PM | Current versus superseded policy retrieval tested deterministically |
| Conflicting stakeholder requirements | Conflict recording and agreed-decision protection tested deterministically |
| Failed autonomous fix | Failed patch, retry and escalation mechanics tested deterministically |

Live demonstrations and repeated Groq evaluations remain to be verified. Results are written to `evals/results/` and displayed in the application's evaluation page.

## Security and guardrails

- Tool calls pass a deterministic policy gate that checks role permissions, capability switches, budgets and required approvals. The model cannot grant itself permissions.
- Investigation tools restrict file paths, API endpoints and database access. SQL is read-only and blocks the known sensitive customer phone column.
- Patch validation restricts edits to permitted source paths and prevents changing existing tests or configuration. A proposed fix must include a regression test that fails on the original code.
- On supported Linux hosts, patched code runs in a temporary workspace with user, mount, PID and network namespaces, a private filesystem root, a scrubbed environment and resource/time limits. The runner refuses execution when the required isolation is unavailable under the default configuration.
- Evidence references are checked against the issue's recorded evidence. Grounding checks flag irrelevant or outdated sources and unsupported numeric claims. Consequential PR approval requires sufficient evidence from multiple source families. These are heuristic checks, not proof of semantic correctness.
- PR approval is bound to a specific patch and requires an authorised engineer. The GitHub integration does not merge PRs or modify production directly. PRD sign-off is role- and version-bound.
- Audit events, tool executions and model usage are recorded. Retrieved text is treated as untrusted input; policy enforcement limits the effects of prompt injection but cannot guarantee unaffected model-generated text.

See [security review](docs/SECURITY_REVIEW.md) for the threat model and remaining risks.

## Deployment

The repository includes Dockerfiles in `deploy/`, a Render blueprint in `render.yaml` and Vercel configuration in `frontend/vercel.json`.

1. Create a Supabase project for PostgreSQL with pgvector and authentication.
2. Deploy the API using `deploy/api.Dockerfile` and configure the database URL, Groq key, Supabase URL, allowed frontend origin and remote runner credentials.
3. Host the runner on a Linux environment that supports the required namespaces. Confirm its `/health` response reports `jail: true` before enabling patch execution.
4. Deploy `frontend/` to Vercel and configure the API URL and Supabase public authentication settings. Link seeded users to their Supabase identities using `scripts.link_user` as described in the deployment guide.

Production configuration rejects development authentication, local sandbox mode and wildcard CORS. Render is not expected to support the full namespace jail, so the runner may need a separate compatible Linux VM. Keep weaker isolation disabled. An external authenticated job tick can help with follow-ups if the API host sleeps.

The deployment documentation records local container smoke tests, but no verified public deployment, real Supabase sign-in or real GitHub PR. Follow [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for the complete setup and verification checklist.

## Known limitations and future improvements

- Live Groq judgement is unmeasured. Run the 16-case suite repeatedly and verify all five assignment scenarios through the interface, including unseen inputs and failure recovery.
- Retrieval recall is below the documented 85% target. A learned sentence encoder and independently authored evaluation cases would help assess generalisation.
- Grounding relies partly on similarity and numeric checks; deeper contradiction and entailment verification is needed.
- Investigation adapters are specific to CollectionOps. Supporting other applications requires additional authorised integrations and broader sensitive-data controls.
- Full sandbox isolation depends on the host kernel. Stronger per-run container or VM isolation would reduce reliance on shared-kernel boundaries.
- Notifications are in-app only, the UI uses polling, and scheduled follow-ups depend on a running worker. Rate limiting is per process and cost figures are estimates.
- Production authentication, GitHub PR creation and hosted execution still need integration testing with real credentials.

More detail is available in [known limitations](docs/KNOWN_LIMITATIONS.md), [assignment traceability](docs/TRACEABILITY.md) and the [demo script](docs/DEMO_SCRIPT.md).

## AI-assistance disclosure

ResolveIQ was developed with substantial AI coding assistance, including Claude Code, as documented in the original source export. AI assistance was also used to prepare this README from the repository and assignment materials. The source export does not include the original Git history and should not be treated as evidence of independent authorship. Implementation decisions, test evidence and remaining limitations are documented separately for review.
