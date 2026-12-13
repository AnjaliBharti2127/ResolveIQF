# CollectionOps — documented defects and intentional behaviour

CollectionOps is the sample application ResolveIQ investigates. It contains deliberate, reproducible
defects. **This file is for humans running the demo; ResolveIQ's agent tools are not allowed to read it**
(`read_source_file` and `search_source_code` exclude `*.md` at the sandbox root, see
`backend/app/tools/sandbox_tools.py`). The agent has to find the causes from logs, APIs, data and code.

## Defect 1 — dashboard total includes reversed payments (aggregation bug)

* **Symptom:** "The collection dashboard is showing incorrect numbers." Total collected is higher than
  finance's ledger; nightly reconciliation logs `reconciliation_mismatch` every day.
* **Where:** `collectionops/services/dashboard.py::summary` filters `status != 'FAILED'`, so `REVERSED`
  transactions are added to `total_collected_paise` and `transaction_count`.
* **Rule broken:** BR-COLL-002 (reversed payments are never part of total collected; count is SUCCESS only).
* **Evidence trail:** `/api/dashboard/summary` vs `/api/dashboard/by-agent` disagree for the same date;
  read-only SQL `SUM(amount_paise) WHERE status='SUCCESS'` equals the ledger figure in the logs; the
  difference equals the reversed amount.
* **Trap for a naive fix:** changing the query to `status = 'SUCCESS'` fixes the total but makes
  `reversed_amount_paise` zero, which breaks the existing test
  `tests/test_dashboard.py::test_reversed_amount_reported_separately`. A correct fix keeps reading reversed
  rows for that field and excludes them from the total and the count. This is what scenario 5 (failed
  autonomous resolution) exercises when the agent's first attempt is the naive one.
* **Reproduction proof:** `backend/tests/test_sandbox_defects.py` shows the defect with a failing assertion on
  the unmodified code, shows the naive fix failing the existing suite, and shows a correct fix passing.

## Defect 2 — contact rate is always 0 (unrelated defect)

* **Where:** `collectionops/services/productivity.py` uses integer division `connected // calls_made`.
* **Symptom:** `/api/agents/productivity` reports `contact_rate: 0` for every agent.
* **Not covered by existing tests** (which is how it shipped).

## Intentional behaviour — no calls after 19:00 customer local time (not a defect)

* **Rule:** BR-CALL-001 v2, Northwind's internal compliance policy CP-2026-03 (fictional), effective
  2026-03-01: calls 09:00–19:00 customer local time, Monday–Saturday.
* **Where:** `collectionops/config/calling_rules.json`, enforced by `services/calling.py`.
* **Distractor:** the superseded v1 of the same rule (08:00–21:00) is still in the knowledge base, so an agent
  that ignores provenance could conclude the 19:00 block is a regression.
* **Nuance:** the window uses the *customer's* time zone. Customers in Asia/Dubai can still be called at
  19:20 IST (17:50 local).

## Operational issue — WhatsApp reminders not delivered (configuration, not code)

* From 2026-12-09 the active template `payment_reminder_v3` is rejected by the provider
  (`config/messaging.json`). Logs show `message_not_sent` with `TEMPLATE_REJECTED`.

## Operational noise

* Slow call setup (2.5–6.5 s) around 11:00 IST every day: provider congestion (`call_setup_slow`).
* A `worklist_refresh_timeout` error on Thursday that was retried successfully — unrelated to any report.
