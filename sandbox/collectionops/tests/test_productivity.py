def test_calls_made_and_connected_counts(client, conn):
    expected_calls = conn.execute("SELECT COUNT(*) FROM calls WHERE business_date='2026-12-10' AND agent_id='A01' "
                                  "AND disposition != 'BLOCKED'").fetchone()[0]
    agents = client.get("/api/agents/productivity", params={"date": "2026-12-10"}).json()["agents"]
    a01 = next(a for a in agents if a["agent_id"] == "A01")
    assert a01["calls_made"] == expected_calls
    assert 0 < a01["connected"] <= a01["calls_made"]
