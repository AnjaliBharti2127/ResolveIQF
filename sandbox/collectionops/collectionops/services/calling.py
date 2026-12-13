"""Outbound calling and the organisation's calling-window compliance rule (BR-CALL-001).

The window is deliberately restrictive: it is Northwind's internal policy, not a defect.
"""
import json
from dataclasses import dataclass
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

RULES_PATH = Path(__file__).resolve().parents[1] / "config" / "calling_rules.json"
WEEKDAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]


@dataclass(frozen=True)
class CallDecision:
    allowed: bool
    reason: str | None
    rule_id: str
    customer_local_time: str


def load_rules(path: Path = RULES_PATH) -> dict:
    return json.loads(path.read_text())


def check_call_window(customer_timezone: str, at: datetime, rules: dict) -> CallDecision:
    local = at.astimezone(ZoneInfo(customer_timezone))
    start = time.fromisoformat(rules["window_start"])
    end = time.fromisoformat(rules["window_end"])
    local_str = local.strftime("%a %H:%M %Z")
    if WEEKDAYS[local.weekday()] in rules["blocked_weekdays"]:
        return CallDecision(False, "CALL_WINDOW_RESTRICTED", rules["rule_id"], local_str)
    if not (start <= local.time() < end):
        return CallDecision(False, "CALL_WINDOW_RESTRICTED", rules["rule_id"], local_str)
    return CallDecision(True, None, rules["rule_id"], local_str)
