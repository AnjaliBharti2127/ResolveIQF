"""Nightly reconciliation of the dashboard total against the payment ledger."""
import sqlite3

from collectionops.services import dashboard


def ledger_total(conn: sqlite3.Connection, business_date: str) -> int:
    row = conn.execute("SELECT COALESCE(SUM(amount_paise), 0) AS total FROM transactions "
                       "WHERE business_date = ? AND status = 'SUCCESS'", (business_date,)).fetchone()
    return row["total"]


def reconcile(conn: sqlite3.Connection, business_date: str, logger) -> dict:
    dash = dashboard.summary(conn, business_date)["total_collected_paise"]
    ledger = ledger_total(conn, business_date)
    result = {"business_date": business_date, "dashboard_total_paise": dash, "ledger_total_paise": ledger,
              "difference_paise": dash - ledger}
    if dash != ledger:
        logger.log("WARNING", "reconciliation", "reconciliation_mismatch", **result)
    else:
        logger.log("INFO", "reconciliation", "reconciliation_ok", **result)
    return result
