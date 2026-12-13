---
doc_type: business_rule
title: Collection metric definitions (BR-COLL-002)
rule_key: BR-COLL-002
version: 1
status: current
effective_from: 2025-07-01
source: Finance & Operations metric handbook, section 3 (owner: Finance)
---
Definitions used by the collection dashboard and finance reconciliation:

- **Business date** is the calendar date in Asia/Kolkata (IST) when the payment was received.
- **Total collected** for a business date is the sum of `amount` for transactions with status `SUCCESS`.
- **Reversed amount** is the sum of `amount` for transactions with status `REVERSED` (chargebacks, bounced
  instruments). Reversed transactions are shown separately and are **never** included in total collected.
- **Failed** transactions (status `FAILED`) are excluded from all monetary totals.
- **Transaction count** on the dashboard counts `SUCCESS` transactions only.
- Amounts are stored in paise (integer) and displayed in rupees.

Finance reconciles the dashboard total against the payment ledger every night. A mismatch is logged as
`reconciliation_mismatch`.
