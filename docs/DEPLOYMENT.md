# Deployment

The target layout:

| Piece | Host | Notes |
|---|---|---|
| Postgres with pgvector, Auth | Supabase | One project |
| API, agent and job worker | Render web service (`deploy/api.Dockerfile`) | Runs migrations and seed on start |
| Sandbox runner | Render web service (`deploy/runner.Dockerfile`) | Holds no secrets except its own token |
| Frontend | Vercel (`frontend/`) | Static Vite build |

**Status:** both images were built and smoke-tested together on a local machine (2026-12-13). This
configuration has **not** been deployed, and no public URL has been verified. Until the checklist at the end
passes against the real URLs, do not describe the app as deployed.

## 1. Supabase

1. Create a project. In **Project Settings → Database**, copy the **session pooler** connection string, then
   change its scheme to `postgresql+psycopg://`. This is `DATABASE_URL`. The migration runs
   `CREATE EXTENSION vector`, which Supabase allows.
2. In **Project Settings → API**, note the project URL (`SUPABASE_URL`) and the anon key (frontend only).
   The backend verifies tokens with the project's JWKS. Set `SUPABASE_JWT_SECRET` instead only if the project
   still signs with the legacy shared secret.
3. In **Authentication → URL configuration**, add the Vercel URL as the site URL and as a redirect URL
   (`https://<app>.vercel.app/app`). This is needed for magic links.
4. Demo accounts. In **Authentication → Users**, create users with the seeded emails
   (`riya@demo.resolveiq.dev`, `arjun@demo.resolveiq.dev`, `meera@demo.resolveiq.dev`,
   `sam@demo.resolveiq.dev` and so on, as listed in `backend/scripts/seed.py`), with passwords you hand to
   reviewers privately. Supabase gives each user its own id. After the API has started once (step 2 seeds the
   database), link each one from the Render shell:

   ```bash
   python -m scripts.link_user --email riya@demo.resolveiq.dev --subject <Supabase user id>
   ```

   Until a user is linked, signing in shows "not linked to this sign-in". New sign-ups get a profile but no
   membership, and so no access, until an admin adds them in **Settings**. Keep public sign-ups disabled
   unless you want that.

## 2. Render

Use **New → Blueprint** and select this repository. `render.yaml` creates `resolveiq-api` and
`resolveiq-runner`. Fill in the secrets it marks `sync: false`:

| Service | Variable | Value |
|---|---|---|
| runner | `RUNNER_TOKEN` | A long random string, for example from `openssl rand -hex 32` |
| api | `SANDBOX_RUNNER_TOKEN` | The same string as `RUNNER_TOKEN` |
| api | `SANDBOX_RUNNER_URL` | The runner's Render URL |
| api | `DATABASE_URL`, `SUPABASE_URL` | From step 1 |
| api | `CORS_ORIGINS` | `["https://<app>.vercel.app"]`. A wildcard is refused in production |
| api | `GROQ_API_KEY` | Your Groq key (`AI_PROVIDER=groq`, `GROQ_MODEL=openai/gpt-oss-120b` are set in `render.yaml`). To use Gemini or Claude instead, set `AI_PROVIDER` and `GEMINI_API_KEY` or `ANTHROPIC_API_KEY`. Spend is capped per organisation per day by `ORG_DAILY_LLM_BUDGET_USD` (default 5) |
| api | `CRON_SECRET` | A random string, if you use the cron hook (step 4) |
| api | `RESOLVEIQ_GITHUB_TOKEN`, `GITHUB_REPO` | Optional: a fine-grained token for one repository, with contents and pull-request write access. Pull requests also need an admin to switch on `github_enabled` in Settings, and an engineer's approval for each one |

The API refuses to start in production with `AUTH_MODE=dev`, `SANDBOX_MODE=local`, or a wildcard CORS origin.

**Runner isolation, a decision you have to make.** The runner jails patched code (private root, PID and network
namespaces, D33) only if the host allows unprivileged user namespaces, and Render is not expected to. A Linux
VM such as a Fly.io Machine does; there, deploy the same `deploy/runner.Dockerfile` with a seccomp profile that
allows `unshare`, and check that `/health` reports `"jail": true`. With the default
`SANDBOX_ALLOW_NO_NETNS=false` the runner then refuses to execute patches. The agent still investigates,
proposes fixes and escalates, but cannot run tests. This was verified locally inside Docker: the runner returns
a 503 "Network isolation (unshare -rn) is unavailable", and the API shows it to the user. Setting it to `true`
lets tests run, with the result recorded as `isolation: process`. Patched code then has outbound network, but no
credentials (KNOWN_LIMITATIONS #6). If you leave it `false`, also switch off `autonomous_patching` in
Settings, so the agent does not plan around a capability it does not have.

## 3. Vercel

Import the repository with **Root Directory** set to `frontend`. Set these environment variables:

- `VITE_API_URL` to the API's Render URL, without a trailing slash.
- `VITE_SUPABASE_URL` and `VITE_SUPABASE_ANON_KEY` from step 1.

`vercel.json` sends all routes to `index.html` and adds basic security headers.

## 4. Keeping follow-ups on time

The job worker runs inside the API process. If the Render plan sleeps when idle, point an external scheduler
(any cron service) at the API every 5 to 10 minutes:

```bash
curl -X POST https://<api>.onrender.com/api/v1/internal/jobs/tick -H "X-Cron-Secret: $CRON_SECRET"
```

## 5. Verify before calling it deployed

- `GET https://<api>/api/v1/health/ready` returns `"status": "ready"`, `"migrations_applied": 5`,
  `"llm_configured": true` and `"sandbox_mode": "remote"`.
- `GET https://<runner>/health` returns `"status": "ok"`. Note the values of `jail` and `netns`.
- `POST https://<runner>/workspaces` without a token returns 401.
- In the app, sign in as a linked requester, file an issue, and watch the agent reply with tool calls listed
  under Evidence.
- Sign in as the engineer, open **Sandbox → Tests** and run the suite. You should see the result with its
  isolation level, or the explicit refusal.
- Sign in with an unlinked account. You should see the "don't have access yet" screen, not an error.
- Run `python -m evals.run --suite live` against the deployment's API key from a machine that can reach the
  database used for evals (never production data). Then update `docs/EVALUATION_REPORT.md`.

Record the URLs and the date checked in the README only after these pass.
