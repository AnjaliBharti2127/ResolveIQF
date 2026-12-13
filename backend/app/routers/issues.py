import uuid
from typing import Literal

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models as m
from app.auth import Principal
from app.db import get_db
from app.errors import InvalidState, NotFound
from app.routers.deps import rate_limited_principal as principal
from app.services import blockers
from app.services import issues as svc
from app.services import serializers as ser
from app.services.jobs import enqueue_agent_run

router = APIRouter(prefix="/issues", tags=["issues"])

Label = Literal["bug", "new_feature", "enhancement", "configuration", "duplicate", "undetermined"]


class IssueCreate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    description: str = Field(min_length=3, max_length=8000)


class IssueUpdate(BaseModel):
    status: str | None = None
    owner_id: uuid.UUID | None = None
    clear_owner: bool = False
    priority: Literal["low", "medium", "high", "critical"] | None = None


class MessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=8000)


class ClassificationOverride(BaseModel):
    label: Label
    reason: str = Field(min_length=3, max_length=2000)
    duplicate_of_id: uuid.UUID | None = None


class Validation(BaseModel):
    resolved: bool
    comment: str | None = Field(default=None, max_length=4000)


class Reopen(BaseModel):
    reason: str = Field(min_length=3, max_length=4000)


class Feedback(BaseModel):
    target_type: Literal["classification", "message", "root_cause", "prd"]
    target_id: uuid.UUID | None = None
    rating: Literal["helpful", "incorrect"]
    comment: str | None = Field(default=None, max_length=4000)


def _out(db: Session, issue: m.Issue) -> dict:
    return ser.issue(db, issue, svc.issue_key(db, issue))


@router.get("")
def list_issues(status: str | None = None, classification: str | None = None, q: str | None = None,
                mine: bool = False, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    return {"items": [_out(db, i) for i in svc.list_issues(db, p, status=status, classification=classification,
                                                             q=q, mine=mine)]}


@router.post("", status_code=status.HTTP_201_CREATED)
def create_issue(body: IssueCreate, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    p.require("issues:create")
    issue = svc.create_issue(db, p, title=body.title, description=body.description)
    db.commit()
    return _out(db, issue)


@router.get("/{issue_id}")
def get_issue(issue_id: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    return _out(db, svc.get_issue(db, p, issue_id))


@router.patch("/{issue_id}")
def update_issue(issue_id: uuid.UUID, body: IssueUpdate, p: Principal = Depends(principal),
                 db: Session = Depends(get_db)):
    issue = svc.get_issue(db, p, issue_id, for_update=True)
    svc.update_issue(db, p, issue, status=body.status, owner_id=body.owner_id, priority=body.priority,
                     clear_owner=body.clear_owner)
    db.commit()
    return _out(db, issue)


@router.get("/{issue_id}/messages")
def list_messages(issue_id: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    issue = svc.get_issue(db, p, issue_id)
    rows = db.scalars(select(m.Message).where(m.Message.issue_id == issue.id).order_by(m.Message.created_at))
    return {"items": [ser.message(db, x) for x in rows]}


@router.post("/{issue_id}/messages", status_code=status.HTTP_202_ACCEPTED)
def post_message(issue_id: uuid.UUID, body: MessageCreate, p: Principal = Depends(principal),
                 db: Session = Depends(get_db)):
    issue = svc.get_issue(db, p, issue_id, for_update=True)
    msg = svc.post_message(db, p, issue, body.content)
    db.commit()
    return {"message": ser.message(db, msg), "agent_status": issue.agent_status}


@router.get("/{issue_id}/workspace")
def workspace(issue_id: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """Everything the investigation workspace needs, in one round trip."""
    issue = svc.get_issue(db, p, issue_id)

    def rows(model, order=None):
        col = order if order is not None else model.created_at
        return db.scalars(select(model).where(model.issue_id == issue.id).order_by(col)).all()

    state = db.get(m.AgentState, issue.id)
    prd = db.scalar(select(m.Prd).where(m.Prd.issue_id == issue.id))
    return {
        "issue": _out(db, issue),
        "case_file": state.state if state else None,
        "messages": [ser.message(db, x) for x in rows(m.Message)],
        "classifications": [ser.classification(x) for x in rows(m.Classification, m.Classification.version)],
        "evidence": [ser.evidence(x) for x in rows(m.Evidence, m.Evidence.seq)],
        "tool_executions": [ser.tool_execution(x) for x in rows(m.ToolExecution)],
        "patches": [ser.patch(x) for x in rows(m.PatchProposal, m.PatchProposal.attempt)],
        "approvals": [ser.approval(db, x) for x in rows(m.Approval)],
        "runs": [ser.run(x) for x in rows(m.AgentRun)],
        "followups": [ser.followup(x) for x in rows(m.Followup)],
        "prd": ser.prd(prd) if prd else None,
        "tickets": [ser.ticket(db, t) for t in rows(m.Ticket)] if p.can("tickets:read") else [],
        "blockers": blockers.for_issue(db, issue),
    }


@router.get("/{issue_id}/timeline")
def timeline(issue_id: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """Merged, chronological activity stream (messages, audit events, tool calls)."""
    issue = svc.get_issue(db, p, issue_id)
    events = []
    for x in db.scalars(select(m.Message).where(m.Message.issue_id == issue.id)):
        events.append({"type": "message", "at": x.created_at, "data": ser.message(db, x)})
    for x in db.scalars(select(m.AuditEvent).where(m.AuditEvent.issue_id == issue.id)):
        events.append({"type": "audit", "at": x.created_at, "data": ser.audit_event(x)})
    for x in db.scalars(select(m.ToolExecution).where(m.ToolExecution.issue_id == issue.id)):
        events.append({"type": "tool", "at": x.created_at, "data": ser.tool_execution(x)})
    events.sort(key=lambda e: e["at"])
    return {"items": [{**e, "at": e["at"].isoformat()} for e in events]}


@router.post("/{issue_id}/classification")
def override_classification(issue_id: uuid.UUID, body: ClassificationOverride, p: Principal = Depends(principal),
                            db: Session = Depends(get_db)):
    issue = svc.get_issue(db, p, issue_id, for_update=True)
    c = svc.override_classification(db, p, issue, label=body.label, reason=body.reason,
                                    duplicate_of_id=body.duplicate_of_id)
    db.commit()
    return ser.classification(c)


@router.post("/{issue_id}/validate")
def validate(issue_id: uuid.UUID, body: Validation, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    issue = svc.get_issue(db, p, issue_id, for_update=True)
    svc.validate_resolution(db, p, issue, resolved=body.resolved, comment=body.comment)
    db.commit()
    return _out(db, issue)


@router.post("/{issue_id}/reopen")
def reopen(issue_id: uuid.UUID, body: Reopen, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    issue = svc.get_issue(db, p, issue_id, for_update=True)
    svc.reopen(db, p, issue, reason=body.reason)
    db.commit()
    return _out(db, issue)


@router.post("/{issue_id}/agent/retry", status_code=status.HTTP_202_ACCEPTED)
def retry_agent(issue_id: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    issue = svc.get_issue(db, p, issue_id, for_update=True)
    if issue.requester_id != p.user_id and not p.can("issues:manage"):
        raise NotFound("Issue not found")
    if issue.agent_status in ("queued", "running"):
        raise InvalidState("The agent is already working on this issue")
    run = enqueue_agent_run(db, issue, trigger="retry", triggered_by=p.user_id)
    db.commit()
    return ser.run(run)


@router.post("/{issue_id}/feedback", status_code=status.HTTP_201_CREATED)
def feedback(issue_id: uuid.UUID, body: Feedback, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    from app import audit
    issue = svc.get_issue(db, p, issue_id)
    fb = m.AiFeedback(org_id=p.org_id, issue_id=issue.id, target_type=body.target_type, target_id=body.target_id,
                      rating=body.rating, comment=body.comment, user_id=p.user_id)
    db.add(fb)
    audit.record(db, org_id=p.org_id, actor_id=p.user_id, action="ai_feedback.recorded", entity_type="issue",
                 entity_id=issue.id, issue_id=issue.id, details=body.model_dump(mode="json"))
    db.commit()
    return {"id": str(fb.id)}


runs_router = APIRouter(prefix="/runs", tags=["runs"])


@runs_router.get("/{run_id}")
def get_run(run_id: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    run = db.scalar(select(m.AgentRun).where(m.AgentRun.id == run_id, m.AgentRun.org_id == p.org_id))
    if run is None:
        raise NotFound("Run not found")
    svc.get_issue(db, p, run.issue_id)  # access check
    calls = db.scalars(select(m.LlmCall).where(m.LlmCall.run_id == run.id).order_by(m.LlmCall.created_at))
    return {**ser.run(run), "outcome": run.outcome, "llm_calls": [
        {"purpose": c.purpose, "model": c.model, "input_tokens": c.input_tokens, "output_tokens": c.output_tokens,
         "cost_usd": float(c.cost_usd), "latency_ms": c.latency_ms, "stop_reason": c.stop_reason, "error": c.error}
        for c in calls]}
