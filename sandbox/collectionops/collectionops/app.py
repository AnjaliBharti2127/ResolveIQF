"""CollectionOps REST API."""
import uuid
from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from collectionops.db import connect
from collectionops.logs import AppLogger
from collectionops.services import calling, dashboard, messaging, productivity

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "data" / "collectionops.db"
DEFAULT_LOG = ROOT / "logs" / "app.log"


class CallRequest(BaseModel):
    agent_id: str
    customer_id: str


def create_app(db_path: Path | str = DEFAULT_DB, log_path: Path | str | None = DEFAULT_LOG,
               clock=lambda: datetime.now(UTC), readonly: bool = False) -> FastAPI:
    app = FastAPI(title="CollectionOps")
    conn = connect(db_path, readonly=readonly)
    logger = AppLogger(log_path, clock)

    def _date(date: str | None) -> str:
        if date is None:
            return dashboard.default_business_date(clock())
        try:
            datetime.strptime(date, "%Y-%m-%d")
        except ValueError:
            raise HTTPException(400, "date must be YYYY-MM-DD")
        return date

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    @app.get("/api/dashboard/summary")
    def dashboard_summary(date: str | None = None):
        d = _date(date)
        result = dashboard.summary(conn, d)
        logger.log("INFO", "dashboard", "summary_served", business_date=d,
                   total_collected_paise=result["total_collected_paise"])
        return result

    @app.get("/api/dashboard/by-agent")
    def dashboard_by_agent(date: str | None = None):
        d = _date(date)
        return {"business_date": d, "agents": dashboard.by_agent(conn, d)}

    @app.get("/api/agents/productivity")
    def agents_productivity(date: str | None = None):
        d = _date(date)
        return {"business_date": d, "agents": productivity.agent_productivity(conn, d)}

    @app.get("/api/transactions")
    def transactions(date: str | None = None, status: str | None = None, limit: int = Query(50, le=200)):
        d = _date(date)
        sql, params = "SELECT id, customer_id, agent_id, amount_paise, status, received_at, business_date, channel " \
                      "FROM transactions WHERE business_date = ?", [d]
        if status:
            sql += " AND status = ?"
            params.append(status.upper())
        rows = conn.execute(sql + " ORDER BY received_at LIMIT ?", (*params, limit)).fetchall()
        return {"business_date": d, "items": [dict(r) for r in rows]}

    @app.get("/api/calls/eligibility")
    def call_eligibility(customer_id: str, at: datetime | None = None):
        customer = conn.execute("SELECT id, timezone FROM customers WHERE id = ?", (customer_id,)).fetchone()
        if customer is None:
            raise HTTPException(404, "customer not found")
        when = at or clock()
        if when.tzinfo is None:
            raise HTTPException(400, "at must include a timezone offset")
        d = calling.check_call_window(customer["timezone"], when, calling.load_rules())
        return {"customer_id": customer_id, "allowed": d.allowed, "reason": d.reason, "rule_id": d.rule_id,
                "customer_local_time": d.customer_local_time}

    @app.post("/api/calls")
    def place_call(body: CallRequest):
        if readonly:
            raise HTTPException(405, "read-only instance")
        customer = conn.execute("SELECT id, timezone FROM customers WHERE id = ?", (body.customer_id,)).fetchone()
        if customer is None:
            raise HTTPException(404, "customer not found")
        now = clock()
        d = calling.check_call_window(customer["timezone"], now, calling.load_rules())
        if not d.allowed:
            logger.log("WARNING", "dialer", "call_blocked", agent_id=body.agent_id, customer_id=body.customer_id,
                       reason=d.reason, rule_id=d.rule_id, customer_local_time=d.customer_local_time)
            return JSONResponse(status_code=403, content={"error": d.reason, "rule_id": d.rule_id,
                                                          "customer_local_time": d.customer_local_time})
        call_id = f"C-{uuid.uuid4().hex[:8]}"
        logger.log("INFO", "dialer", "call_initiated", call_id=call_id, agent_id=body.agent_id,
                   customer_id=body.customer_id, customer_local_time=d.customer_local_time)
        return {"call_id": call_id, "status": "DIALLING"}

    @app.get("/api/messages/delivery")
    def message_delivery(date: str | None = None):
        return messaging.delivery_stats(conn, _date(date))

    return app
