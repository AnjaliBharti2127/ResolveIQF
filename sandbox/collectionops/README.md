# CollectionOps (sandbox)

A small collection-management service used as ResolveIQ's investigation target: payments, agent
productivity, a dashboard, customer calling with a compliance window, WhatsApp reminders, logs and tests.

```bash
python -m scripts.simulate        # rebuild data/collectionops.db and logs/app.log
python -m pytest                  # the app's own test suite
```

API (all read-only except `POST /api/calls`): `/api/dashboard/summary`, `/api/dashboard/by-agent`,
`/api/agents/productivity`, `/api/transactions`, `/api/calls/eligibility`, `/api/messages/delivery`.
