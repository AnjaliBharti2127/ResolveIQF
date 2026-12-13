"""WhatsApp reminder sending (provider simulated) and delivery statistics."""
import json
import sqlite3
from pathlib import Path

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "messaging.json"


def load_config(path: Path = CONFIG_PATH) -> dict:
    return json.loads(path.read_text())


def delivery_status(config: dict, *, opted_out: bool, sent_today: int) -> str:
    if opted_out:
        return "OPTED_OUT"
    template = config["templates"][config["active_template"]]
    if template["status"] != "APPROVED":
        return "TEMPLATE_REJECTED"
    if sent_today >= config["daily_quota"]:
        return "QUOTA_EXCEEDED"
    return "DELIVERED"


def delivery_stats(conn: sqlite3.Connection, business_date: str) -> dict:
    rows = conn.execute("SELECT status, template, COUNT(*) AS n FROM message_deliveries WHERE business_date = ? "
                        "GROUP BY status, template", (business_date,)).fetchall()
    return {"business_date": business_date, "by_status": [dict(r) for r in rows]}
