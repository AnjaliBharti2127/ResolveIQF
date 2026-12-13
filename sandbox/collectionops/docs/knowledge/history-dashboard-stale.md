---
doc_type: resolved_issue
title: "RIQ-H1: Dashboard showed yesterday's totals in the morning (resolved)"
version: 1
status: current
effective_from: 2025-11-04
source: Issue history import (legacy tracker), resolved by Engineering
---
Report: "Dashboard numbers at 9 AM are yesterday's numbers."
Root cause: the dashboard used the server's UTC date as the default business date, so between 00:00 and 05:30
IST it defaulted to the previous day. Fix: default business date computed in Asia/Kolkata. Regression test added
(`test_default_business_date_uses_ist`).
Classification: bug. Time to resolve: 2 days.
