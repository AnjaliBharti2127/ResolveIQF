"""Collection dashboard figures. Metric definitions: knowledge doc BR-COLL-002."""
import sqlite3
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def default_business_date(now: datetime | None = None) -> str:
    now = now or datetime.now(UTC)
    return now.astimezone(IST).date().isoformat()


def summary(conn: sqlite3.Connection, business_date: str) -> dict:
    rows = conn.execute(
        "SELECT status, amount_paise FROM transactions WHERE business_date = ? AND status != 'FAILED'",
        (business_date,),
    ).fetchall()
    total = sum(r["amount_paise"] for r in rows)
    reversed_amount = sum(r["amount_paise"] for r in rows if r["status"] == "REVERSED")
    return {
        "business_date": business_date,
        "currency": "INR",
        "total_collected_paise": total,
        "reversed_amount_paise": reversed_amount,
        "transaction_count": len(rows),
    }


def by_agent(conn: sqlite3.Connection, business_date: str) -> list[dict]:
    rows = conn.execute(
        """SELECT a.id AS agent_id, a.name AS agent_name,
                  COALESCE(SUM(t.amount_paise), 0) AS collected_paise, COUNT(t.id) AS transactions
           FROM agents a
           LEFT JOIN transactions t ON t.agent_id = a.id AND t.business_date = ? AND t.status = 'SUCCESS'
           GROUP BY a.id, a.name ORDER BY collected_paise DESC""",
        (business_date,),
    ).fetchall()
    return [dict(r) for r in rows]
