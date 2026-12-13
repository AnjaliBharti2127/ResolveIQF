---
doc_type: business_rule
title: Outbound calling window (BR-CALL-001)
rule_key: BR-CALL-001
version: 2
status: current
effective_from: 2026-03-01
source: Compliance Policy CP-2026-03, owner Compliance team (fictional organisation policy)
supersedes: BR-CALL-001@1
---
Northwind Collections' internal compliance policy restricts outbound collection calls to 09:00–19:00 in the
customer's local time zone, Monday to Saturday. No outbound collection calls on Sundays.

This is an intentional organisation-specific restriction introduced after an internal audit in February 2026.
It replaces the earlier 08:00–21:00 window (CP-2024-01).

Enforcement: the CollectionOps calling service checks every call against `config/calling_rules.json`
before dialling and rejects calls outside the window with error `CALL_WINDOW_RESTRICTED`.

Changing the window is a policy change, not a software fix. It requires written approval from the
Compliance team, followed by a configuration change reviewed by engineering.
