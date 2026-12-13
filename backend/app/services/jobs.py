"""Durable job queue on Postgres (DECISION_LOG D9). Enqueue side; the worker lives in app/jobs/worker.py."""
import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import AgentRun, Issue, Job


def enqueue(db: Session, *, kind: str, payload: dict, idempotency_key: str,
            org_id: uuid.UUID | None = None, run_at: datetime | None = None, max_attempts: int = 3) -> None:
    """Insert a job unless one with the same idempotency key exists."""
    values = dict(kind=kind, payload=payload, idempotency_key=idempotency_key, org_id=org_id, max_attempts=max_attempts)
    if run_at is not None:
        values["run_at"] = run_at
    db.execute(insert(Job).values(**values).on_conflict_do_nothing(index_elements=["idempotency_key"]))


def enqueue_agent_run(db: Session, issue: Issue, *, trigger: str, triggered_by: uuid.UUID | None,
                      note: str | None = None) -> AgentRun:
    """Queue an agent run for an issue.

    If a run is already queued (not yet started) it will see the latest messages
    when it starts, so we reuse it instead of stacking duplicate runs.
    """
    queued = db.scalar(select(AgentRun).where(AgentRun.issue_id == issue.id, AgentRun.status == "queued"))
    if queued is not None:
        if note:
            queued.outcome = {**(queued.outcome or {}), "notes": [*(queued.outcome or {}).get("notes", []), note]}
        return queued
    run = AgentRun(org_id=issue.org_id, issue_id=issue.id, trigger=trigger, triggered_by=triggered_by,
                   outcome={"notes": [note]} if note else None)
    db.add(run)
    db.flush()
    issue.agent_status = "queued"
    enqueue(db, kind="agent_run", payload={"run_id": str(run.id)}, idempotency_key=f"agent_run:{run.id}",
            org_id=issue.org_id, max_attempts=2)
    return run
