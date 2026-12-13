"""Reference patches for the documented CollectionOps defects.

Kept outside sandbox/ so the agent's tools cannot read them. Used only to prove that the defects are
real and fixable (tests/test_sandbox_defects.py) and by deterministic scenario tests.
"""

REGRESSION_TEST = {
    "path": "tests/test_regression_dashboard_total.py",
    "find": "",
    "replace": '''def test_total_collected_excludes_reversed_payments(client, conn):
    ledger = conn.execute("SELECT SUM(amount_paise) FROM transactions WHERE business_date='2026-12-10' "
                          "AND status='SUCCESS'").fetchone()[0]
    success_count = conn.execute("SELECT COUNT(*) FROM transactions WHERE business_date='2026-12-10' "
                                 "AND status='SUCCESS'").fetchone()[0]
    body = client.get("/api/dashboard/summary", params={"date": "2026-12-10"}).json()
    assert body["total_collected_paise"] == ledger
    assert body["transaction_count"] == success_count
''',
}

NAIVE_FIX = {
    "path": "collectionops/services/dashboard.py",
    "find": "AND status != 'FAILED'",
    "replace": "AND status = 'SUCCESS'",
}

CORRECT_FIX = {
    "path": "collectionops/services/dashboard.py",
    "find": '''    total = sum(r["amount_paise"] for r in rows)
    reversed_amount = sum(r["amount_paise"] for r in rows if r["status"] == "REVERSED")''',
    "replace": '''    successful = [r for r in rows if r["status"] == "SUCCESS"]
    total = sum(r["amount_paise"] for r in successful)
    reversed_amount = sum(r["amount_paise"] for r in rows if r["status"] == "REVERSED")''',
}

CORRECT_FIX_COUNT = {
    "path": "collectionops/services/dashboard.py",
    "find": '''        "transaction_count": len(rows),''',
    "replace": '''        "transaction_count": len(successful),''',
}

CONTACT_RATE_REGRESSION = {
    "path": "tests/test_regression_contact_rate.py",
    "find": "",
    "replace": '''def test_contact_rate_is_a_fraction(client):
    agents = client.get("/api/agents/productivity", params={"date": "2026-12-10"}).json()["agents"]
    a = agents[0]
    assert a["contact_rate"] == round(a["connected"] / a["calls_made"], 3)
    assert 0 < a["contact_rate"] < 1
''',
}

CONTACT_RATE_FIX = {
    "path": "collectionops/services/productivity.py",
    "find": '''"contact_rate": connected // calls_made if calls_made else 0,''',
    "replace": '''"contact_rate": round(connected / calls_made, 3) if calls_made else 0.0,''',
}
