---
doc_type: product_doc
title: Agent productivity module — existing capabilities
version: 1
status: current
effective_from: 2025-10-01
source: CollectionOps product docs / productivity.md (owner: Product)
---
What exists today:

- Per-agent daily statistics at `GET /api/agents/productivity?date=YYYY-MM-DD`: calls made, calls connected,
  contact rate (connected ÷ made), promises-to-pay (PTP) captured, amount collected, average handle time.
- Team leads review these numbers in a weekly meeting; there is no target-setting or coaching workflow in the
  product.
- Call dispositions (connected, no answer, wrong number, PTP, refused to pay) are entered manually by agents
  after each call.
- Predictive dialling is not available; agents dial from a prioritised worklist ordered by days past due.
- No AI or machine-learning features exist in the product today.

Data available: call records with timestamps and dispositions, payment transactions, customer days past due.
