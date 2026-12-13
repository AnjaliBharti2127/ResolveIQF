"""Per-agent daily productivity statistics."""
import sqlite3


def agent_productivity(conn: sqlite3.Connection, business_date: str) -> list[dict]:
    rows = conn.execute(
        """SELECT a.id AS agent_id, a.name AS agent_name,
                  COUNT(c.id) AS calls_made,
                  SUM(CASE WHEN c.disposition IN ('CONNECTED','PTP','REFUSED') THEN 1 ELSE 0 END) AS connected,
                  SUM(CASE WHEN c.disposition = 'PTP' THEN 1 ELSE 0 END) AS promises_to_pay,
                  COALESCE(AVG(CASE WHEN c.disposition != 'BLOCKED' THEN c.handle_seconds END), 0) AS avg_handle_seconds
           FROM agents a
           LEFT JOIN calls c ON c.agent_id = a.id AND c.business_date = ? AND c.disposition != 'BLOCKED'
           GROUP BY a.id, a.name ORDER BY a.id""",
        (business_date,),
    ).fetchall()
    result = []
    for r in rows:
        calls_made, connected = r["calls_made"], r["connected"] or 0
        result.append({
            "agent_id": r["agent_id"],
            "agent_name": r["agent_name"],
            "calls_made": calls_made,
            "connected": connected,
            "contact_rate": connected // calls_made if calls_made else 0,
            "promises_to_pay": r["promises_to_pay"] or 0,
            "avg_handle_seconds": round(r["avg_handle_seconds"] or 0, 1),
        })
    return result
