---
doc_type: runbook
title: Runbook — customers not receiving WhatsApp messages
version: 2
status: current
effective_from: 2026-01-10
source: Ops runbook RB-07 (owner: Support Operations)
---
1. Check messaging logs for `TEMPLATE_REJECTED` and `QUOTA_EXCEEDED` in the affected window.
2. Confirm the template status with the provider dashboard; re-submit the template if rejected.
3. Check whether the customer opted out (`opt_out=true`); opted-out customers must not be messaged.
4. Only if none of the above apply, escalate to engineering with message IDs and timestamps.
