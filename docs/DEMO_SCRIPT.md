# Demo script: five scenarios in about 12 minutes

Run against a local or deployed instance with the provider key set (`GROQ_API_KEY` by default). Nothing in the backend is keyed to these
inputs (DET-40 checks that), so the agent's wording and the exact order of its tool calls will differ between
runs. Each scenario below lists what must happen, which is enforced by code, and what may vary, which is the
model's judgement. Show the variation rather than hiding it.

Accounts (dev mode: pick on the sign-in page):

- Riya and Dana are requesters.
- Arjun is an engineer.
- Meera is a PM.
- Sam is an admin.

Keep a second browser profile signed in as a staff user, so you can show the Evidence tab and the timeline
while the requester's view stays simple.

## 0. Orientation (1 min)

Open **Overview** as Sam. In one sentence: the model proposes actions, and a deterministic policy gate decides
whether they run. Open **Settings** to show the two capability switches, autonomous patching and GitHub pull
requests.

## 1. "The collection dashboard is showing incorrect numbers." (3 min)

1. As **Riya**, choose **New issue** and paste the sentence. Answer its question in your own words, for example:
   "Total collected is higher than the finance ledger, since this week."
2. As **Arjun**, open the issue and walk through the right panel:
   - **Evidence**: log search shows `reconciliation_mismatch`; the summary and by-agent endpoints disagree;
     read-only SQL reproduces the ledger figure.
   - **Case file**: the root cause cites evidence ids. Any id the model invented would be listed as ungrounded.
   - **Fixes**: a regression test that fails on unmodified code, then a patch and the test results, with the
     isolation level shown.
   - **Approvals**: the pull-request request is bound to that exact patch. Approve as Arjun. If GitHub is not
     configured, the result says so; nothing is faked.

Must happen: no pull request without Arjun's approval; every claim cites recorded evidence; tests run only in
the isolated workspace.

May vary: whether it asks a question first, the order of tools, and whether its first patch is the naive one.
If it is, you get scenario 5 for free.

## 2. "We need AI to improve agent productivity." (2.5 min)

1. As **Dana**, file it. The agent should ask what "productivity" means here and challenge "AI" as the
   solution. Answer with a concrete pain, for example: "agents waste time picking whom to call next; we want
   more successful contacts per agent per day."
2. When it classifies the request as a feature or enhancement, it drafts a PRD. Open **PRDs → the PRD** as
   **Meera**. Point out:
   - the problem statement, users, alternatives and assumptions;
   - functional requirements with keys (FR-n), acceptance criteria and success metrics.
3. Leave feedback, for example "call-note summaries must never reach customers", and choose **Revise**. Then
   use **Compare** to show the change between versions.

Must happen: no code patch is proposed for a feature request; the PRD is versioned; feedback is recorded
against it.

May vary: the number and wording of its questions, and the PRD's content.

## 3. "Our agents cannot call customers after 7 PM." (1.5 min)

1. As **Riya**, file it.
2. Show **Evidence**: `retrieve_business_rules` returns BR-CALL-001 v2 (09:00 to 19:00 in the customer's local
   time, compliance policy CP-2026-03) and also mentions the superseded v1 (08:00 to 21:00).
3. The agent should explain that this is intended behaviour, not a bug, classifying it as configuration or
   undetermined, and propose no code patch. A good answer adds the nuance that customers in other time zones
   can still be called after 19:00 IST.

Must happen: the current rule outranks the superseded one, and the provenance (version, status, effective date)
is visible. The policy gate would refuse a patch to `config/`.

May vary: whether it mentions the time-zone nuance, and which label it chooses. Point at the reviewed label
sets in `evals/live_cases.json` (LIVE-03).

## 4. Conflicting stakeholders (2 min)

Continue with the PRD from scenario 2.

1. As **Meera**, choose **Submit for sign-off** and approve it in **Approvals**. Its requirements are now agreed
   decisions.
2. As **Dana**, leave feedback that contradicts an agreed requirement, for example: "Drop the 30-day window, 7
   days is enough."
3. As **Meera**, choose **Revise**. The new version keeps the agreed text. **Conflicts** shows both positions
   side by side, detected by the guard. Sign-off is disabled while a conflict is open.
4. Try to resolve the conflict as **Dana**: it is refused, because only a PM or admin can resolve. Resolve it as
   **Meera** by choosing a position and writing a resolution.

Must happen: agreed requirements never change silently; both positions are kept; resolution is role-bound and
audited (**Audit log → conflict**).

## 5. Failed autonomous resolution (2 min)

This happens naturally if the agent's first fix in scenario 1 was the naive `status = 'SUCCESS'`. Otherwise,
explain it using the deterministic case DET-15/DET-17 and the **AI evaluation** page.

1. **Fixes** shows attempt 1 with `tests_failed`: the existing test
   `test_reversed_amount_reported_separately` broke. The failed attempt and its output stay on record.
2. Attempt 2 either passes, leading to an approval request, or, once the attempt budget (2) is used up, the agent
   escalates with a report: what it found, what it tried, why each attempt failed, and what a human should
   look at.

Must happen: a failed fix is never hidden or retried without limit; escalation carries the full trail.

## Close (30 s)

Open **AI evaluation**:

- Deterministic suite: 42/42 passed.
- Live suite: not executed in the build environment. Say why.

Then open **Audit log** and the issue **Timeline** to show that every consequential action and every tool call
is on record.
