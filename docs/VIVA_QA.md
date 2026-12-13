# Viva questions and answers

Short, honest answers, with pointers to where the evidence is. "D" numbers refer to `docs/DECISION_LOG.md`.

## Architecture

**1. Walk me through what happens when a requester files an issue.**
`POST /issues` stores the issue and its description as the first message, and enqueues an `agent_run` job.
The worker claims the job (`FOR UPDATE SKIP LOCKED`) and runs the LangGraph graph:

1. **prepare** renders a briefing from the case file and recent messages.
2. **model** calls the configured provider (Groq `openai/gpt-oss-120b` by default) with 13 strict tools.
3. **gate** checks each proposed call.
4. **execute** runs the calls that are allowed.
5. **apply** turns the final structured outcome into state changes, using rules in code.

The UI polls and shows the reply, the evidence and the tool calls.

**2. Why LangGraph rather than a hand-written loop?**
For checkpoints. Each run's graph state is saved in Postgres, keyed by the run id. If a worker dies mid-run,
another one resumes from the last step, and tool calls are replayed by their `tool_use_id` instead of being
executed twice (D3, D23, DET-33). The control flow itself is simple, and I would not use LangGraph for that alone.

**3. Why is memory a "case file" and not the whole transcript?**
Transcripts grow without bound and bury facts. The case file is structured: understanding, facts with sources,
open, answered and dropped questions, assumptions with status, hypotheses, attempts and warnings. It is merged
deterministically after each run. That is what makes "don't ask twice" enforceable in code (D2, DET-02).

**4. Why one backend service plus a separate runner?**
The only untrusted code is the patched sample app, so only that is split out. The runner holds no ResolveIQ
secrets. Everything else stays in one process for simplicity at this scale (D1).

**5. Why Postgres as the job queue?**
Postgres is already there. It gives transactional enqueue with the business change, leases for crash
recovery, idempotency keys and dead-lettering, with no extra infrastructure (D9, DET-36).

**6. How do you stop two runs for the same issue from racing?**
A second run for an issue waits while another is running for it (`Deferred`). The tests cover it (DET-36).

## Agent behaviour and control

**7. What does "the LLM proposes, the backend decides" mean concretely?**
The model can only emit tool calls and one final `AgentOutcome`. `policy.py` decides whether each call runs:
permission, risk class, capability switches, budgets, loop detection and bound approvals. `apply()` decides what
an outcome may change. For example, `resolve` without evidence, or `close_duplicate` without a real issue, is
downgraded (D5, D24, DET-06, DET-07).

**8. How do you prevent a scripted chatbot?**
There are no branches on the scenario wording, and DET-40 scans the backend for those phrases. The questions,
tool choices and labels come from the model. The live suite includes six phrasings that no prompt or test uses.

**9. How does the agent decide it has enough information?**
The model chooses `next_action`. The backend constrains it: it cannot conclude with ungrounded evidence, and
open questions must be answered or explicitly dropped. Whether it judges well is measured by the live suite,
which has not been run yet.

**10. What stops it asking the same question twice?**
`case_file.merge_outcome` compares each new question with the open and answered ones by token-overlap (Jaccard)
similarity, and suppresses near-duplicates, recording what it dropped. Answered questions are shown to the model in the briefing (DET-02).

**11. How is a classification explained, and what if the model invents evidence?**
Each classification stores a rationale, evidence ids and a decision summary. Ids that don't exist in that
issue's evidence are stripped and listed as `ungrounded_refs`, which the UI shows (DET-05).

**12. Can the model override a human's classification?**
No. A human label takes precedence. If the model proposes a different label, the human's is kept and the reply
carries a visible warning ("Kept the human classification…") (DET-04).

**13. Why strict tools plus a JSON output format?**
Strict schemas remove a whole class of malformed calls. The final outcome is schema-checked on every provider: on
Groq (the default) through a `submit_outcome` function, because Groq cannot combine structured outputs with tools;
on Gemini through `response_json_schema`; on Claude through `output_config`. Malformed output gets one correction,
then the run fails visibly (D4, D22, D38, DET-34).

**14. How do you show reasoning without exposing chain of thought?**
We never display or store the model's thinking. The UI shows the decision summary, cited evidence, tool calls
with inputs and outputs, and the "proposed X, backend applied Y" note.

## Investigation and fixes

**15. How does it find the dashboard bug without being told?**
It has read tools over the real app: log search, API inspection, read-only SQL, source search and file reads.
Defect 1 leaves a trail: reconciliation mismatches in the logs, two endpoints that disagree, and SQL that
reproduces the ledger. `DEFECTS.md` is hidden from the agent (DET-08 to DET-10, DET-21).

**16. How is a fix validated?**
A patch is a set of search-and-replace edits (D10), applied to a throwaway copy of CollectionOps. It must
include a regression test that fails on the original code. The runner runs the whole suite, and both the result
and the isolation level are recorded (DET-14 to DET-16).

**17. What happens when the fix is wrong?**
The naive fix breaks `test_reversed_amount_reported_separately`. The failed attempt stays on record with its
output, and the agent gets one more attempt. After the budget of 2, it escalates with a full report (DET-15,
DET-17, scenario 5).

**18. Why can't the agent edit tests or configuration?**
Editing a failing test is how an agent "passes". Configuration encodes policy, such as the calling window,
which needs a human. The patch validator refuses both (DET-19).

**19. Does it ever merge?**
No. A pull request is opened only after an engineer approves that exact patch, only if an admin has enabled
GitHub, and never merged. With GitHub unconfigured, it reports an error instead of pretending (DET-25, DET-26).

## Safety

**20. How is the database kept read-only?**
SQLite's authorizer callback allows only reads, so `ATTACH`, `PRAGMA`, multiple statements and CTE-wrapped
writes are refused. The phone column is denied (D11, DET-20).

**21. How is patched code isolated?**
It runs with a scrubbed environment, rlimits on CPU, memory, file size and processes, a timeout, a throwaway
directory, and `unshare -rn` for no network where the kernel allows it. Without that, the runner refuses unless
explicitly allowed, and then it records `isolation: process` (D20, DET-18).

**22. Your patch checker blocks `import socket`. Can't code just use importlib?**
Yes, and our own network test does exactly that. The static check is a speed bump. The runtime isolation is the
boundary (KNOWN_LIMITATIONS #5).

**23. What about prompt injection through the knowledge base?**
Retrieved content is labelled as untrusted data. The real defence is that no text can authorise an action: a
document telling the agent to open a pull request achieves nothing (DET-24). It can still skew the model's
wording.

**24. How do you stop a public demo from running up the API bill?**
New sign-ups have no membership, and so no access. Each organisation has a daily model budget, enforced before
every call. Each run has step and tool budgets, and there is a per-user rate limit (DET-34).

**25. How are tenants isolated?**
Every query is scoped by `org_id` through service helpers, roles are stored in the database, and RLS deny-all is
enabled as defence in depth. Requesters see only their own issues (D12, D13, DET-37).

**26. What security bug did you find late?**
Signing in through Supabase as a seeded demo user crashed with a unique email error. Linking by email would
have been an account-takeover risk, so linking is now an explicit, audited admin action (D28).

## Product management

**27. How does a vague request become a PRD?**
The agent asks questions and challenges the proposed solution. When it classifies the request as a feature or
enhancement, a separate job drafts a structured PRD: problem, users, alternatives, keyed requirements, acceptance
criteria and metrics. Re-running the job does not duplicate it (D26, DET-28).

**28. How does a PRD change without losing agreed decisions?**
On approval, each requirement becomes an agreed decision. A later version that changes or drops one is not
applied: the agreed text is kept, and a conflict is opened with both positions (DET-29).

**29. Who resolves stakeholder conflicts?**
A PM or admin, by choosing a position or writing one. Sign-off is blocked while conflicts are open, and stale
versions cannot be signed off (DET-29, DET-30).

**30. Where do tickets come from?**
They are generated deterministically from the approved version's requirements, not by the model. So they
always match what was signed off (D25).

## Follow-through and knowledge

**31. How does it follow up?**
Follow-ups are scheduled rows: awaiting information, pending approvals, blocked tickets. A sweep sends each one
once and cancels it when it becomes moot. Hosts that sleep need the cron hook (DET-31).

**32. How is a fix confirmed?**
The requester validates the resolved issue. Confirming closes it and stores it as a `resolved_issue` document
for future similarity. Rejecting it reopens the issue and restarts the agent with that context (DET-32).

**33. How does it handle outdated or conflicting rules?**
Every document has a version, status, effective date and source. Retrieval prefers the current version but names
the superseded one, and two current documents with the same `rule_key` that contradict each other are flagged
(DET-11, DET-12).

**34. Your similarity search is lexical. Isn't that weak?**
Yes. Paraphrases match poorly. The embedder was built while Claude, which has no embeddings endpoint, was the only
provider; a learned alternative was tried and rejected on held-out data (D36).
The agent judges the candidates, which helps. Swapping the embedder is a contained change (D8).

## Evaluation and honesty

**35. What does 42/42 mean?**
It means the system does the right thing *given* a decision: gates, tools, sandbox, approvals and recovery are
all real, and only the model's decisions are scripted. It says nothing about the model's judgement.

**36. Then where is the accuracy number?**
In the live suite, which has not been run: the build environment had no API key. All 16 cases are
recorded as `not_executed`, and the metrics show "not measured, n=0" rather than a made-up number.

**37. How do you know your grader isn't just reporting passes?**
I injected failing, skipping and missing tests and checked they came out as failed, skipped and not executed.
`evals/tests` keeps those checks. That exercise found a real bug: one missing id aborted the whole run.

**38. Is the model's confidence used anywhere?**
Only for display, labelled "self-reported, not calibrated". It is never used as a threshold or score.

## Operations

**39. Is it deployed?**
No. Both images were built and smoke-tested together locally, and the Render and Vercel configuration is
written. It is not called deployed until the checklist in `DEPLOYMENT.md` passes against real URLs.

**40. What would you do next?**
1. Run the live suite several times and fix what it reveals.
2. Deploy and verify.
3. Host the runner where network namespaces or microVMs exist.
4. Swap in semantic embeddings.
5. Move the rate limiter to a shared store.
6. Add `pip-audit` and `npm audit` to CI.
