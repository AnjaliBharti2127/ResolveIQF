"""Dashboards computed from real rows. No invented numbers."""
from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth import Principal
from app.db import get_db
from app.routers.deps import rate_limited_principal as principal

router = APIRouter(prefix="/metrics", tags=["metrics"])


def _rows(db: Session, sql: str, **params) -> list[dict]:
    return [dict(r._mapping) for r in db.execute(text(sql), params)]


@router.get("/overview")
def overview(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    p.require("metrics:read")
    o = {"org": p.org_id}
    return {
        "by_status": _rows(db, "SELECT status, count(*)::int AS count FROM issues WHERE org_id=:org GROUP BY status", **o),
        "by_classification": _rows(db, """SELECT coalesce(classification,'unclassified') AS classification,
            count(*)::int AS count FROM issues WHERE org_id=:org GROUP BY 1""", **o),
        "issues_per_day": _rows(db, """SELECT to_char(date_trunc('day', created_at),'YYYY-MM-DD') AS day,
            count(*)::int AS created,
            count(*) FILTER (WHERE status IN ('resolved','closed'))::int AS resolved
            FROM issues WHERE org_id=:org AND created_at > now() - interval '30 days' GROUP BY 1 ORDER BY 1""", **o),
        "pending_approvals": db.execute(text(
            "SELECT count(*) FROM approvals WHERE org_id=:org AND status='pending'"), o).scalar_one(),
        "open_conflicts": db.execute(text(
            "SELECT count(*) FROM conflicts WHERE org_id=:org AND status='open'"), o).scalar_one(),
        "blocked_tickets": db.execute(text(
            "SELECT count(*) FROM tickets WHERE org_id=:org AND status='blocked'"), o).scalar_one(),
        "tickets_by_status": _rows(db, "SELECT status, count(*)::int AS count FROM tickets WHERE org_id=:org "
                                       "GROUP BY status", **o),
        "prds_by_status": _rows(db, "SELECT status, count(*)::int AS count FROM prds WHERE org_id=:org GROUP BY status",
                                **o),
        "followups_sent": db.execute(text(
            "SELECT count(*) FROM followups WHERE org_id=:org AND status='sent'"), o).scalar_one(),
        "reopened": db.execute(text(
            "SELECT count(*) FROM issues WHERE org_id=:org AND reopen_count > 0"), o).scalar_one(),
        "agent": _rows(db, """SELECT count(*)::int AS runs,
            count(*) FILTER (WHERE status='failed')::int AS failed_runs,
            coalesce(round(avg(extract(epoch FROM finished_at - started_at))::numeric, 1), 0)::float AS avg_run_seconds,
            coalesce(sum(cost_usd), 0)::float AS total_cost_usd,
            coalesce(sum(input_tokens + output_tokens), 0)::int AS total_tokens
            FROM agent_runs WHERE org_id=:org""", **o)[0],
        "spend_today_usd": float(db.execute(text("""SELECT coalesce(sum(cost_usd),0) FROM llm_calls
            WHERE org_id=:org AND created_at >= date_trunc('day', now())"""), o).scalar_one()),
    }


@router.get("/agent")
def agent_metrics(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    p.require("metrics:read")
    o = {"org": p.org_id}
    return {
        "tools": _rows(db, """SELECT tool_name, count(*)::int AS calls,
            count(*) FILTER (WHERE status='succeeded')::int AS succeeded,
            count(*) FILTER (WHERE status='failed')::int AS failed,
            count(*) FILTER (WHERE status='denied')::int AS denied,
            count(*) FILTER (WHERE status='timeout')::int AS timeouts,
            round(avg(duration_ms))::int AS avg_ms,
            percentile_disc(0.95) WITHIN GROUP (ORDER BY duration_ms)::int AS p95_ms
            FROM tool_executions WHERE org_id=:org GROUP BY tool_name ORDER BY calls DESC""", **o),
        "llm": _rows(db, """SELECT purpose, model, count(*)::int AS calls,
            sum(input_tokens)::int AS input_tokens, sum(output_tokens)::int AS output_tokens,
            sum(cache_read_tokens)::int AS cache_read_tokens, round(sum(cost_usd)::numeric, 4)::float AS cost_usd,
            round(avg(latency_ms))::int AS avg_latency_ms, count(*) FILTER (WHERE error IS NOT NULL)::int AS errors
            FROM llm_calls WHERE org_id=:org GROUP BY purpose, model ORDER BY calls DESC""", **o),
        "classification_revisions": _rows(db, """SELECT count(*) FILTER (WHERE version > 1 AND source='agent')::int AS agent_revisions,
            count(*) FILTER (WHERE source='human')::int AS human_overrides,
            count(*) FILTER (WHERE jsonb_array_length(ungrounded_refs) > 0)::int AS with_ungrounded_refs
            FROM classifications WHERE org_id=:org""", **o)[0],
        "feedback": _rows(db, """SELECT target_type, rating, count(*)::int AS count FROM ai_feedback
            WHERE org_id=:org GROUP BY 1,2""", **o),
    }
