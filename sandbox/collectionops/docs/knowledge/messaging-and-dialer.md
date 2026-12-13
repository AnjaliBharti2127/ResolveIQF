---
doc_type: product_doc
title: Customer messaging (WhatsApp/SMS) and dialer
version: 1
status: current
effective_from: 2025-05-01
source: CollectionOps product docs / channels.md (owner: Product)
---
WhatsApp reminders are sent through a third-party provider using pre-approved message templates. A template
that is not approved by the provider, or a provider quota limit, causes messages to be dropped with status
`TEMPLATE_REJECTED` or `QUOTA_EXCEEDED` in the messaging logs. These are configuration/operational problems,
not code defects, in most historical cases.

The dialer places calls through a telephony provider. Call setup latency above 3 seconds has historically been
caused by provider-side congestion; the dialer logs `call_setup_ms` for every call.
