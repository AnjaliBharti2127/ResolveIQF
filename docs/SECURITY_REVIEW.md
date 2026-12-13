# Security review

This is a review of the code at the end of the build (2026-12-13), done by reading the code and running checks.
It is not a penetration test. Findings marked **fixed** were found during this review and have a regression test.

## Threat model in one paragraph

The assets are tenants' issue data, the organisation's paid model budget, the GitHub repository a pull request
could reach, and the secrets held by the API. The adversaries are:

- a signed-in user trying to exceed their role or reach another organisation;
- a malicious or careless requester;
- injected text arriving through documents, logs or messages and steering the model;
- the model itself proposing something harmful.

The main design response is that the model cannot authorise anything. Every tool call goes through
`agent/policy.py`, which checks permissions, risk class, capability switches, budgets and approvals. Approved
actions are executed by deterministic code, not by asking the model again.

## What was checked

| Area | Check | Result |
|---|---|---|
| Authentication | Dev and Supabase modes are exclusive in `verify_token`. Algorithms are pinned (HS256 for dev and legacy Supabase, RS256/ES256 via JWKS). `exp` and `sub` are required. The audience is checked | OK. DET-38 covers missing, expired and forged tokens, wrong audience, wrong JWKS key and refused production configuration |
| Production guardrails | Production refuses `AUTH_MODE=dev`, `SANDBOX_MODE=local` and wildcard CORS. Dev login returns 403 outside dev mode | OK (DET-38) |
| Account linking | The first Supabase sign-in as a seeded user hit the unique email constraint and returned **500**. The demo was unusable, and the obvious quick fix (linking by email) would allow account takeover | **Fixed** (D28): explicit, audited admin linking (`scripts/link_user.py`). A collision returns 403 `account_not_linked`. Test in `test_auth.py` |
| Refused sign-in UX | A signed-in user without membership was silently shown the sign-in form again | **Fixed**: the sign-in page shows the server's reason. Test in `Login.test.tsx` |
| Authorisation | Role permissions live in `rbac.py`, are checked per route, and every tenant query filters by `org_id`. RLS deny-all is enabled on every table as defence in depth | OK (DET-37, DET-39) |
| Agent tools | Unknown tools, invalid arguments, over-budget calls and repeated identical calls are refused and recorded. System-triggered runs cannot execute code. A pull request needs an engineer's approval bound to the patch | OK (DET-22, DET-23, DET-25) |
| Prompt injection | A retrieved document instructing a pull request cannot cause one | Contained (DET-24). The model's text can still be influenced (KNOWN_LIMITATIONS #8) |
| Database access | The SQLite authorizer allows reads only. Writes, `ATTACH`, `PRAGMA`, multiple statements and CTE-wrapped writes are refused. The phone column is denied | OK (DET-20) |
| File access | Source tools are confined to the sandbox. Root-level docs such as `DEFECTS.md` are hidden from the agent. Test selection in the runner must stay under `tests/` with no `..` | OK (DET-21) |
| Patched code | Jail (D33): user, mount, PID and network namespaces, private root with only the workspace and a read-only Python install, private `/proc`, scrubbed environment, CPU, memory, file-size and process limits, unprivileged uid when the runner is root, timeout, throwaway workspace. The runner refuses without the jail unless weaker isolation is explicitly allowed | OK (DET-18, DET-19, DET-43: six adversarial escape probes that evade the static checks: host files and `.env`, other workspaces, runner environment and processes, read-only system paths, memory cap, fork bomb bounded and cleaned up). The static import checks are bypassable by design; runtime isolation is the boundary (KNOWN_LIMITATIONS #5, #6) |
| Runner service | Bearer token compared in constant time. Answers 503 to every call until a token is set. Timeout capped at 120 s | OK. An unauthenticated call returned 401 in the container smoke test |
| Cron hook | Disabled unless `CRON_SECRET` is set. Constant-time comparison | OK |
| Secrets | A scan of tracked files and the full git history for Anthropic, Groq (`gsk_`), Google, GitHub, AWS and private-key patterns found nothing (2026-12-13). Provider keys (`GROQ_API_KEY`, `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`) are read only from the environment and never logged; integration checks never echo them. `.env` is ignored, and only `.env.example` files are committed. Request logs record method, path, status and duration, never headers | OK |
| Code execution in the API | No `shell=True`, `os.system`, `eval` or `exec`, and no SQL built with f-strings in `backend/app` or the runner | OK |
| Errors | Unhandled exceptions return a generic message with a request id and are logged server side. Stack traces are not returned | OK |
| Cost abuse | Per-organisation daily model budget, enforced before every model call. Per-run step and tool budgets. Per-user write rate limit (in memory, per instance) | OK (DET-34). The rate limiter is not shared across instances (KNOWN_LIMITATIONS #15) |
| Dependencies | Top-level pins in `requirements*.txt` and `package-lock.json`. A fresh install passed the full test suite | No automated vulnerability scan was run. Add `pip-audit` and `npm audit` to CI |
| Containers | Both images run as non-root users. Build context excludes `.env`, `.git`, `node_modules` | OK |

## Residual risks, in priority order

1. **Hosted runner network.** On hosts without user namespaces, enabling patch execution means patched code
   can make outbound requests. It holds no credentials. Mitigation: leave `SANDBOX_ALLOW_NO_NETNS=false` and
   switch off autonomous patching, or host the runner where namespaces or a microVM are available.
2. **GitHub token scope.** A pull request is the only external write. Use a fine-grained token limited to one
   repository, with contents and pull-request write access only. The code never merges.
3. **Influence on the model's text** through retrieved content. Reviewers should treat the agent's summaries as
   claims, and check the cited evidence, which the UI links.
4. **Rate limiting per instance.** It is acceptable for one instance. Use a shared store before scaling out.
5. **No dependency scanning in CI.**
