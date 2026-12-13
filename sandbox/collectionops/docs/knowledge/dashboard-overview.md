---
doc_type: product_doc
title: Collection dashboard — product overview
version: 1
status: current
effective_from: 2025-07-01
source: CollectionOps product docs / dashboard.md (owner: Product)
---
The collection dashboard shows, per business date: total collected, reversed amount, transaction count,
and a breakdown by collection agent. It is served by `GET /api/dashboard/summary?date=YYYY-MM-DD` and
`GET /api/dashboard/by-agent?date=YYYY-MM-DD`.

Users: collection team leads and finance analysts. Finance uses the total collected figure for the
nightly reconciliation with the payment ledger.

Known limitations: no export from the dashboard itself (see the transaction export feature); data is
computed on request, not cached.
