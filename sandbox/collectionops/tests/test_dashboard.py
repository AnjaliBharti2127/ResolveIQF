from datetime import UTC, datetime

from collectionops.services import dashboard


def test_reversed_amount_reported_separately(client, conn):
    expected = conn.execute("SELECT SUM(amount_paise) FROM transactions WHERE business_date='2026-12-10' "
                            "AND status='REVERSED'").fetchone()[0]
    body = client.get("/api/dashboard/summary", params={"date": "2026-12-10"}).json()
    assert expected > 0
    assert body["reversed_amount_paise"] == expected


def test_by_agent_counts_only_successful_transactions(client, conn):
    expected = conn.execute("SELECT COUNT(*) FROM transactions WHERE business_date='2026-12-10' "
                            "AND status='SUCCESS'").fetchone()[0]
    agents = client.get("/api/dashboard/by-agent", params={"date": "2026-12-10"}).json()["agents"]
    assert sum(a["transactions"] for a in agents) == expected


def test_default_business_date_uses_ist():
    # 20:00 UTC on 10 Dec is 01:30 IST on 11 Dec
    assert dashboard.default_business_date(datetime(2026, 12, 10, 20, 0, tzinfo=UTC)) == "2026-12-11"


def test_invalid_date_is_rejected(client):
    assert client.get("/api/dashboard/summary", params={"date": "10-12-2026"}).status_code == 400
