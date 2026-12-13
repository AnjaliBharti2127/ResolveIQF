# Progress and session recovery

Last updated 2026-12-13. Read this first when resuming work. Decisions are in `docs/DECISION_LOG.md`.
What is and is not proven is in `docs/EVALUATION_REPORT.md` and `docs/KNOWN_LIMITATIONS.md`.

## Verified state (last full run)

| Check | Command | Result |
|---|---|---|
| Backend tests | `cd backend && pytest -q` | 117 passed |
| Grader tests | `pytest evals/tests` (repo root) | 13 passed |
| Frontend | `cd frontend && npm test && npm run typecheck && npm run build` | 44 passed (15 files), typecheck clean, build succeeds |
| Browser smoke | `node frontend/e2e/smoke.cjs` | 4 roles × desktop/mobile × 13 pages, no problems |
| Deterministic eval | `python -m evals.run --suite deterministic` | 43/43 passed (run `20261213T050807`) |
| Live eval | `python -m evals.run --suite live` | 16/16 **not executed** in the stored run (it predates the Groq default; no `ANTHROPIC_API_KEY` then) |
| Retrieval eval | `python -m evals.retrieval.run` | held-out v2 recall@1 0.75, recall@3 0.875 (n=24); negatives 6/6 rejected. Target 0.85 **not met** |
| Sandbox jail | `pytest tests/test_sandbox_containment.py` | 6 adversarial probes contained (fs, pid, env, ro paths, memory, fork bomb) |
| Lint / secrets | `ruff check backend sandbox evals`; history grep | clean |

## Done in the refinement rounds

- Retrieval: domain concept layer on the hashing embedder, reindex script, held-out paraphrase eval (D29).
- Grounding: patches must cite recorded evidence (D30); cited evidence is checked for relevance to the claim,
  warning only (D32).
- Identity linking for Supabase sign-in, with a refused-access screen (D28).
- Model routing: a routine and a hard model per provider, switched after a failed fix or reopen (D31; on Claude, Sonnet 5.5 and Opus 5.5).
- UI: a status strip labels sample workspaces and says whether the model provider, GitHub and the sandbox are connected.
- Live eval: 16 cases, including a paraphrased duplicate, a superseded policy, contradictory requirements,
  prompt injection, and a requester trying to approve on their own say-so. Expected facts are graded.
- Deployment config: Dockerfiles, `render.yaml`, `frontend/vercel.json`, requirements manifests.

- Final round: patched tests run in a namespace jail as uid 65534 (D33); evidence verdicts and a sufficiency gate
  before PR approval (D34); real integration health checks shown in Settings (D35); GloVe retrieval tried and
  rejected on held-out data (D36); browser smoke test; ruff lint.

- Providers: Groq `openai/gpt-oss-120b` is the default (D38); Gemini (D37) and Claude are optional. Real Gemini
  runs happened (quota 20/day on 3.8 Flash, see KNOWN_LIMITATIONS 1a); Groq has offline tests only so far.

## Blocked (needs the owner)

0. **Groq key.** Put `GROQ_API_KEY` in `backend/.env` and run `cd backend && python -m scripts.ai_smoke`
   (add `--issue NW-1` with the backend running). Record the printed limits and results here.
1. **Claude API key (optional provider only).** Needed only with `AI_PROVIDER=anthropic`. Add `ANTHROPIC_API_KEY` as
   an environment variable in the cloud environment's settings, then start a **new** session (a running
   session does not pick it up).
2. **GitHub repository.** The repo has no remote. It needs the owner's go-ahead to create one and push.
   For the agent's own pull requests, the app also needs `RESOLVEIQ_GITHUB_TOKEN` and `GITHUB_REPO` (a fine-grained token
   with contents and pull-request write on a test repository).
3. **Hosting.** `api.render.com`, `api.vercel.com` and `api.supabase.com` are refused by this environment's
   network policy. Either deploy from the dashboards (steps in `docs/DEPLOYMENT.md`) or allow those hosts and
   provide tokens.
4. **Runner host.** The jail needs user namespaces; Render web services do not provide them. Run the runner on a
   VM or Fly.io Machine and check `/health` reports `"jail": true` (`docs/DEPLOYMENT.md`).

## Next steps for a session that has the key

```bash
cd backend && python -m scripts.migrate && python -m scripts.seed
cd .. && python -m evals.run --suite live          # spend capped by EVAL_MAX_USD (default 3.00)
```

Run it at least three times, then update `docs/EVALUATION_REPORT.md` with the range per metric, and the five
scenarios through the UI (`docs/DEMO_SCRIPT.md`). If the model underperforms on grounding or outcomes, set
`GROQ_REASONING_EFFORT=high` (or another provider) and re-run. Do not edit prompts to fit a specific case wording:
DET-40 scans for scenario phrases.

## Environment notes for this container

- Python venv at `.venv`; Postgres 16 may stop when the container restarts: `sudo service postgresql start`.
- Docker needs `sudo dockerd`, the proxy CA and `--network host` for builds.
- Eval result files are written to `evals/results/`; commit code first, then run the evals, so the stored run
  names a clean commit.
