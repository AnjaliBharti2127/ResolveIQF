"""Blocker detection: things that stop an issue from moving, computed from current state."""
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Approval, Conflict, Followup, Issue, Prd, Ticket

APPROVAL_SLA = timedelta(hours=24)
ANSWER_SLA = timedelta(hours=24)


def for_issue(db: Session, issue: Issue) -> list[dict]:
    now = datetime.now(UTC)
    out = []
    for a in db.scalars(select(Approval).where(Approval.issue_id == issue.id, Approval.status == "pending")):
        age = now - a.created_at
        out.append({"kind": "pending_approval", "severity": "high" if age > APPROVAL_SLA else "medium",
                    "message": f"Waiting for {' or '.join(a.required_roles)} to decide: {a.summary}",
                    "since": a.created_at.isoformat(), "subject_id": str(a.id)})
    if issue.status == "needs_info":
        waiting = db.scalar(select(Followup).where(Followup.issue_id == issue.id, Followup.kind == "awaiting_info")
                            .order_by(Followup.created_at.desc()).limit(1))
        since = waiting.created_at if waiting else issue.updated_at
        out.append({"kind": "awaiting_requester", "severity": "high" if now - since > ANSWER_SLA else "low",
                    "message": "Waiting for the requester to answer the agent's question",
                    "since": since.isoformat(), "subject_id": None})
    prd = db.scalar(select(Prd).where(Prd.issue_id == issue.id))
    if prd is not None:
        for c in db.scalars(select(Conflict).where(Conflict.prd_id == prd.id, Conflict.status == "open")):
            out.append({"kind": "open_conflict", "severity": "high",
                        "message": f"Requirement conflict{' on ' + c.requirement_key if c.requirement_key else ''} "
                                   "needs a PM decision", "since": c.created_at.isoformat(), "subject_id": str(c.id)})
    tickets = db.scalars(select(Ticket).where(Ticket.issue_id == issue.id)).all()
    status_by_key = {t.key: t.status for t in tickets}
    for t in tickets:
        if t.status == "blocked":
            out.append({"kind": "blocked_ticket", "severity": "high", "message": f"{t.key} is marked blocked",
                        "since": t.updated_at.isoformat(), "subject_id": str(t.id)})
        elif t.status != "done":
            waiting = [k for k in (t.depends_on or []) if status_by_key.get(k, "done") != "done"]
            if waiting:
                out.append({"kind": "dependency", "severity": "medium",
                            "message": f"{t.key} waits for {', '.join(waiting)}", "since": t.updated_at.isoformat(),
                            "subject_id": str(t.id)})
    if issue.status == "escalated" and issue.owner_id is None:
        out.append({"kind": "unowned_escalation", "severity": "high", "message": "Escalated but no engineer owns it",
                    "since": issue.updated_at.isoformat(), "subject_id": None})
    return out
