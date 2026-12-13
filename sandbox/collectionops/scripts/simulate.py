"""Rebuild the demo database and produce application logs by actually exercising the app.

Every log line in logs/app.log is written by CollectionOps code paths (dashboard, reconciliation,
dialer, messaging) driven through its real API with a simulated clock.
Usage (from sandbox/collectionops): python -m scripts.simulate
"""
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from collectionops.app import create_app  # noqa: E402
from collectionops.db import connect  # noqa: E402
from collectionops.logs import AppLogger  # noqa: E402
from collectionops.seed import DATES, build_database  # noqa: E402
from collectionops.services import reconciliation  # noqa: E402

IST = ZoneInfo("Asia/Kolkata")
DB, LOG = ROOT / "data" / "collectionops.db", ROOT / "logs" / "app.log"


class Clock:
    def __init__(self):
        self.now = datetime(2026, 12, 7, 3, 0, tzinfo=UTC)

    def __call__(self):
        return self.now

    def set_ist(self, d, h, m):
        self.now = datetime(d.year, d.month, d.day, h, m, tzinfo=IST).astimezone(UTC)


def main():
    build_database(DB)
    if LOG.exists():
        LOG.unlink()
    clock = Clock()
    client = TestClient(create_app(DB, LOG, clock))
    logger = AppLogger(LOG, clock)
    conn = connect(DB)
    messaging_cfg = json.loads((ROOT / "collectionops" / "config" / "messaging.json").read_text())

    for d in DATES:
        clock.set_ist(d, 9, 5)
        logger.log("INFO", "worklist", "worklist_refreshed", business_date=d.isoformat(), customers=60)
        # Team leads look at the dashboard during the day
        for h in (10, 14, 18):
            clock.set_ist(d, h, 2)
            client.get("/api/dashboard/summary", params={"date": d.isoformat()})
        # Dialer: slow call setup around 11:00 IST (provider congestion)
        for row in conn.execute("SELECT id, setup_ms, started_at FROM calls WHERE business_date=? AND setup_ms > 2500",
                                (d.isoformat(),)):
            clock.now = datetime.fromisoformat(row["started_at"])
            logger.log("WARNING", "dialer", "call_setup_slow", call_id=row["id"], setup_ms=row["setup_ms"],
                       provider="example-telephony")
        # Messaging: failures are logged by the sender
        for row in conn.execute("SELECT id, customer_id, template, status, sent_at FROM message_deliveries "
                                "WHERE business_date=? AND status != 'DELIVERED'", (d.isoformat(),)):
            clock.now = datetime.fromisoformat(row["sent_at"])
            level = "INFO" if row["status"] == "OPTED_OUT" else "ERROR"
            detail = messaging_cfg["templates"][row["template"]].get("reason")
            logger.log(level, "messaging", "message_not_sent", message_id=row["id"], customer_id=row["customer_id"],
                       template=row["template"], status=row["status"], provider_reason=detail)
        # Agents try to call late in the day; the compliance window blocks after 19:00 customer time
        for (h, m), customer in zip([(18, 40), (18, 55), (19, 5), (19, 20), (19, 45), (20, 10)],
                                    ["CU001", "CU002", "CU003", "CU012", "CU004", "CU005"]):
            clock.set_ist(d, h, m)
            client.post("/api/calls", json={"agent_id": "A02", "customer_id": customer})
        if d.weekday() == 3:
            clock.set_ist(d, 13, 30)
            logger.log("ERROR", "worklist", "worklist_refresh_timeout", business_date=d.isoformat(), timeout_s=30,
                       note="upstream CRM sync slow; retried successfully")
        # Nightly reconciliation at 23:30 IST
        clock.set_ist(d, 23, 30)
        reconciliation.reconcile(conn, d.isoformat(), logger)
    print(f"wrote {sum(1 for _ in LOG.open())} log lines to {LOG}")


if __name__ == "__main__":
    main()
