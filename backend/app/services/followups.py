"""Follow-up scheduling. Rows are swept by the worker (app/jobs/worker.py:sweep_followups)."""
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import Followup, Issue, Membership
from app.services.notifications import notify

DEFAULT_DELAYS = {
    "awaiting_info": timedelta(hours=24),
    "pending_approval": timedelta(hours=24),
    "validation_request": timedelta(hours=48),
    "blocked_ticket": timedelta(hours=24),
    "escalation_unowned": timedelta(hours=4),
}


def schedule(db: Session, issue: Issue, kind: str, message: str, *, target_user_id: uuid.UUID | None,
             subject_id: uuid.UUID | None = None, delay: timedelta | None = None) -> None:
    """Idempotent: at most one scheduled follow-up per (issue, kind, subject)."""
    due = datetime.now(UTC) + (delay if delay is not None else DEFAULT_DELAYS[kind])
    stmt = insert(Followup).values(org_id=issue.org_id, issue_id=issue.id, kind=kind, subject_id=subject_id,
                                   target_user_id=target_user_id, message=message, due_at=due)
    db.execute(stmt.on_conflict_do_nothing())


def cancel(db: Session, issue_id: uuid.UUID, kinds: list[str] | None = None, subject_id: uuid.UUID | None = None) -> None:
    q = update(Followup).where(Followup.issue_id == issue_id, Followup.status == "scheduled")
    if kinds:
        q = q.where(Followup.kind.in_(kinds))
    if subject_id:
        q = q.where(Followup.subject_id == subject_id)
    db.execute(q.values(status="cancelled"))


def sweep_due(db: Session, limit: int = 50) -> int:
    """Send due follow-ups. Claims rows with SKIP LOCKED so concurrent workers never double-send."""
    rows = db.scalars(
        select(Followup).where(Followup.status == "scheduled", Followup.due_at <= datetime.now(UTC))
        .order_by(Followup.due_at).limit(limit).with_for_update(skip_locked=True)
    ).all()
    for fu in rows:
        targets = [fu.target_user_id]
        if fu.target_user_id is None:
            # Unowned: tell everyone who could pick it up.
            roles = ["engineer", "admin"] if fu.kind in ("escalation_unowned", "pending_approval") else ["admin"]
            targets = list(db.scalars(select(Membership.user_id).where(
                Membership.org_id == fu.org_id, Membership.role.in_(roles))))
        notify(db, org_id=fu.org_id, user_ids=targets, kind=f"followup:{fu.kind}",
               title="Follow-up: action needed", body=fu.message, issue_id=fu.issue_id)
        fu.status, fu.sent_at, fu.attempts = "sent", datetime.now(UTC), fu.attempts + 1
    return len(rows)
