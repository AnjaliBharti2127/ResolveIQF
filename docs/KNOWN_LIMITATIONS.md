# Known limitations

These are the things ResolveIQ does not do, does only partly, or has not been verified to do. Each entry
says what the limit is, why it exists, and what would remove it. Anything not listed here and claimed in
the other docs has a test behind it (see `docs/TRACEABILITY.md`).

## Not verified

**1. The agent's judgement on a real model has not been measured across the live suite.**
Every agent test uses a scripted model, and the stored live run records all 16 cases as `not_executed` (it ran
before Groq became the default, when no Claude key was available; `docs/EVALUATION_REPORT.md`). What is proven
is that the system handles a given decision correctly. What is not proven is that the model makes good decisions:
asking the right question, reading logs well, choosing the correct fix. To remove this limitation, run
`python -m evals.run --suite live` with a key, several times.

**1a. Model providers: Groq is integrated but was not called from the build environment.**
Groq (`openai/gpt-oss-120b`) is the default provider (D38), with Gemini (D37) and Claude optional. The Groq adapter
is covered by offline tests that use the real SDK types and errors, but no request reached the live Groq API from
the build environment (no key there, and `api.groq.com` is blocked by its network policy). Run
`cd backend && python -m scripts.ai_smoke` locally: it lists the models, prints the real rate-limit headers, and
checks a tool round trip and strict structured output. On Gemini the agent did run for real: the key's free tier
allowed 20 requests a day for `gemini-3.8-flash`, steps took 5 to 240 s, and two NW-1 runs ended on a 503 overload
and then the daily quota, both reported as errors. The rate limiter is per process; several backend processes
sharing one key would each apply the limits separately, and the server's 429s remain the backstop.

**2. Supabase Auth has not been exercised against a real project.**
JWT verification is unit-tested for both HS256 and JWKS, using keys generated in the test. The browser sign-in
flow against Supabase has not been run. Dev auth mode, which production refuses, was used for end-to-end checks.

**3. A real GitHub pull request has never been opened.**
The approval → pull request path is tested with a fake GitHub client. The "GitHub not configured" path is
tested for real, and it reports an error instead of faking success. The REST calls in
`app/services/github.py` have not been run against github.com.

**4. Not deployed yet.**
No public URL exists until `docs/DEPLOYMENT.md` has been followed and the URLs have been checked. Render's
behaviour (sleeping, user namespaces) is described from its documentation, not observed.

## Sandbox and safety

**5. The static code checks on patches can be bypassed. Runtime isolation is the real boundary.**
`sandbox_runner/patching.py` rejects patches that touch config or existing tests, or that use obvious
dangerous calls (`subprocess`, `socket` and so on). This is a speed bump, not a sandbox:
`importlib.import_module('soc' + 'ket')` gets past it. The repository's own network test does exactly that,
to prove the *runtime* blocks the connection. What actually contains patched code is a scrubbed environment,
rlimits on CPU, memory, file size and processes, a wall-clock timeout, a throwaway workspace and a fresh
network namespace.

**6. Full isolation exists only where the kernel allows unprivileged user namespaces.**
Patched code runs in a jail (D33): fresh user, mount, PID and network namespaces, a private root that holds
only the workspace and a read-only Python install, a private `/proc`, and limits on CPU, memory, file size and
processes. Adversarial tests confirm it cannot see host files, other workspaces or the runner's environment,
cannot write system paths, cannot reach the network, and that a fork bomb is bounded and cleaned up. Without
user namespaces the runner refuses to execute, unless `SANDBOX_ALLOW_NO_NETNS=true` is set, which drops to a
network namespace only or plain process limits and records that in every result. Docker's default seccomp
profile blocks namespace creation, and Render is not expected to allow it, so on Render patch execution is
off unless you accept the weaker mode. A small VM (for example a Fly.io Machine or any Linux VM) runs the jail.

**7. No container or VM per test run.**
Docker-in-Docker, Firecracker and gVisor are unavailable on the target hosting. Isolation is per process,
not per kernel.

**8. Prompt injection is contained, not prevented.**
Retrieved documents, logs and user text are labelled as untrusted data in the prompt. The guarantee comes
from the policy gate: a document cannot cause a pull request, code execution outside the sandbox, or a write
(DET-24). The model's *text* can still be influenced. For example, an injected document could skew its summary.

**9. Personal data protection is narrow.**
Read-only SQL denies the customer phone column, and logs carry no phone numbers. This is a rule for one
known column, not a general PII classifier. A new sensitive column would need adding to the denylist.

## Product scope

**10. One sample application.**
The tools target CollectionOps, with its log format, its allowlisted API paths and its SQLite database.
Pointing ResolveIQ at another codebase would need new tool adapters. The agent's reasoning and the policy
gate would not change.

**11. Similarity search is hashed vocabulary, not a learned embedding.**
Embeddings are local feature-hashing vectors with a hand-written domain concept layer (decisions D8 and D29). On
held-out paraphrases, recall@1 is 0.75 (n=24) and 0.70 (n=10), below the 85% target. Wording outside the
vocabulary still matches poorly, and the vocabulary only covers this domain. Mean GloVe word vectors were tried
and rejected because they made off-topic queries look relevant (D36). A learned sentence encoder needs model
weights from a host this build environment cannot reach; swapping `embeddings.py` and running
`scripts/reembed.py` is a contained change, but recalibrate the relevance floor (D32) with it.

**12. No real-time updates.**
The UI polls: every 3 seconds while the agent runs, otherwise every 20 seconds. There are no WebSockets or
server-sent events (D18).

**13. Notifications are in-app only.**
There is no email, Slack or WhatsApp delivery. Follow-ups create in-app notifications on schedule.

**14. Follow-ups depend on a running worker.**
The job worker runs inside the API process. On a host that sleeps when idle, due follow-ups wait until the
next request, or until an external cron calls `POST /internal/jobs/tick`.

**15. Rate limiting is per instance.**
The request limiter is in memory, so it resets on restart and is not shared across instances. Paid model usage
is controlled separately and durably by the per-organisation daily LLM budget, `ORG_DAILY_LLM_BUDGET_USD`, which
is enforced before every model call.

**16. Cost figures are estimates.**
`llm_calls.cost_usd` is computed from token counts and a price table in `app/agent/llm.py`, not read from
billing. Update the table if prices change.

## Evaluation

**17. The live suite is small and its expectations are the author's.**
Sixteen cases are a smoke test of judgement, not a benchmark. Expected facts are graded by substring, which
shows a fact was stated, not that it was argued well. The accepted label sets and the scripted
requester replies were written by the same person who wrote the prompts. Scenarios 4 and 5 are evaluated for
mechanics only, because they depend on a PM's actions and on the model's patch choices.

**18. Model confidence is not calibrated.**
The model reports `low`, `medium` or `high` about its own classification. It is shown with that label and is
never used as a score or a threshold.

**19. Model routing is unmeasured.**
An issue moves to the provider's "hard" model after a failed fix or a reopen (D31). With the Groq default both are
`openai/gpt-oss-120b` unless `GROQ_MODEL_HARD` is set; with Claude they are Sonnet 5.5 and Opus 5.5. Neither the
quality difference nor any saving has been measured, because no full live run was possible.

**20. The evidence relevance check is similarity, not entailment.**
A cited item that uses the right words while contradicting the claim passes, and a search result is related
if any document in it is. The 0.15 floor was set on a small set of claims we wrote. It only produces warnings
(D32).
