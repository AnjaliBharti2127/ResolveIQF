from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from collectionops.services.calling import check_call_window, load_rules

IST = ZoneInfo("Asia/Kolkata")


@pytest.mark.parametrize("hour,minute,allowed", [(9, 0, True), (18, 59, True), (19, 0, False), (8, 59, False)])
def test_calling_window_in_customer_local_time(hour, minute, allowed):
    at = datetime(2026, 12, 10, hour, minute, tzinfo=IST)  # Thursday
    assert check_call_window("Asia/Kolkata", at, load_rules()).allowed is allowed


def test_sunday_is_blocked():
    at = datetime(2026, 12, 13, 11, 0, tzinfo=IST)
    d = check_call_window("Asia/Kolkata", at, load_rules())
    assert not d.allowed and d.reason == "CALL_WINDOW_RESTRICTED"


def test_window_uses_customer_timezone_not_agent_timezone():
    at = datetime(2026, 12, 10, 19, 20, tzinfo=IST)  # 17:50 in Dubai
    assert check_call_window("Asia/Dubai", at, load_rules()).allowed


def test_eligibility_endpoint(client):
    r = client.get("/api/calls/eligibility", params={"customer_id": "CU001", "at": "2026-12-10T19:30:00+05:30"})
    body = r.json()
    assert body["allowed"] is False and body["rule_id"] == "BR-CALL-001"
