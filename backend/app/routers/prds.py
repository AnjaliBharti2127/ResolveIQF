"""PRD studio, conflict resolution and engineering tickets."""
import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models as m
from app.auth import Principal
from app.db import get_db
from app.routers.deps import rate_limited_principal as principal
from app.services import prds as svc
from app.services import serializers as ser
from app.services.issues import issue_key

router = APIRouter(prefix="/prds", tags=["prds"])
conflicts_router = APIRouter(prefix="/conflicts", tags=["prds"])
tickets_router = APIRouter(prefix="/tickets", tags=["tickets"])


def _summary(db: Session, prd: m.Prd) -> dict:
    issue = db.get(m.Issue, prd.issue_id)
    open_conflicts = db.scalars(select(m.Conflict.id).where(m.Conflict.prd_id == prd.id,
                                                            m.Conflict.status == "open")).all()
    return {**ser.prd(prd), "issue_key": issue_key(db, issue), "issue_title": issue.title,
            "open_conflicts": len(open_conflicts)}


@router.get("")
def list_prds(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    p.require("prds:read")
    q = select(m.Prd).where(m.Prd.org_id == p.org_id)
    if not p.can("issues:read_all"):
        q = q.join(m.Issue, m.Issue.id == m.Prd.issue_id).where(m.Issue.requester_id == p.user_id)
    return {"items": [_summary(db, x) for x in db.scalars(q.order_by(m.Prd.updated_at.desc()))]}


@router.get("/{prd_id}")
def get_prd(prd_id: uuid.UUID, version: int | None = None, p: Principal = Depends(principal),
            db: Session = Depends(get_db)):
    p.require("prds:read")
    prd = svc.get_prd(db, p, prd_id)
    versions = db.scalars(select(m.PrdVersion).where(m.PrdVersion.prd_id == prd.id).order_by(m.PrdVersion.version)).all()
    shown = svc.version_of(db, prd, version)
    return {
        "prd": _summary(db, prd),
        "version": ser.prd_version(shown),
        "versions": [{k: v for k, v in ser.prd_version(x).items() if k != "content"} for x in versions],
        "decisions": [ser.prd_decision(x) for x in db.scalars(
            select(m.PrdDecision).where(m.PrdDecision.prd_id == prd.id).order_by(m.PrdDecision.created_at))],
        "feedback": [ser.prd_feedback(db, x) for x in db.scalars(
            select(m.PrdFeedback).where(m.PrdFeedback.prd_id == prd.id).order_by(m.PrdFeedback.created_at))],
        "conflicts": [ser.conflict(db, x) for x in db.scalars(
            select(m.Conflict).where(m.Conflict.prd_id == prd.id).order_by(m.Conflict.created_at))],
        "can_manage": p.can("prds:manage"),
    }


@router.get("/{prd_id}/compare")
def compare(prd_id: uuid.UUID, from_version: int, to_version: int, p: Principal = Depends(principal),
            db: Session = Depends(get_db)):
    p.require("prds:read")
    prd = svc.get_prd(db, p, prd_id)
    a, b = svc.version_of(db, prd, from_version), svc.version_of(db, prd, to_version)
    return {"from": ser.prd_version(a), "to": ser.prd_version(b), "diff": svc.diff_versions(a.content, b.content)}


class FeedbackIn(BaseModel):
    body: str = Field(min_length=2, max_length=4000)
    requirement_key: str | None = Field(None, max_length=20)


@router.post("/{prd_id}/feedback", status_code=201)
def feedback(prd_id: uuid.UUID, body: FeedbackIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    prd = svc.get_prd(db, p, prd_id)
    fb = svc.add_feedback(db, p, prd, body=body.body, requirement_key=body.requirement_key)
    db.commit()
    return ser.prd_feedback(db, fb)


class ReviseIn(BaseModel):
    note: str | None = Field(None, max_length=2000)


@router.post("/{prd_id}/revise", status_code=202)
def revise(prd_id: uuid.UUID, body: ReviseIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    prd = svc.get_prd(db, p, prd_id, for_update=True)
    key = svc.request_revision(db, p, prd, body.note)
    db.commit()
    return {"queued": True, "job_key": key}


@router.post("/{prd_id}/submit")
def submit(prd_id: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    prd = svc.get_prd(db, p, prd_id, for_update=True)
    approval = svc.submit_for_signoff(db, p, prd)
    db.commit()
    return ser.approval(db, approval)


@conflicts_router.get("")
def list_conflicts(status: str | None = "open", p: Principal = Depends(principal), db: Session = Depends(get_db)):
    p.require("prds:read")
    q = select(m.Conflict).where(m.Conflict.org_id == p.org_id)
    if status:
        q = q.where(m.Conflict.status == status)
    if not p.can("issues:read_all"):
        q = q.join(m.Prd, m.Prd.id == m.Conflict.prd_id).join(m.Issue, m.Issue.id == m.Prd.issue_id) \
            .where(m.Issue.requester_id == p.user_id)
    items = []
    for c in db.scalars(q.order_by(m.Conflict.created_at.desc())):
        prd = db.get(m.Prd, c.prd_id)
        items.append({**ser.conflict(db, c), "prd_title": prd.title, "issue_id": str(prd.issue_id)})
    return {"items": items, "can_resolve": p.can("conflicts:resolve")}


class ResolveIn(BaseModel):
    resolution: str = Field(min_length=3, max_length=2000, description="The decision and its reason")
    chosen_statement: str | None = Field(None, max_length=2000,
                                         description="The requirement text that becomes the agreed decision")


@conflicts_router.post("/{conflict_id}/resolve")
def resolve(conflict_id: uuid.UUID, body: ResolveIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    c = svc.resolve_conflict(db, p, conflict_id, resolution=body.resolution, chosen_statement=body.chosen_statement)
    db.commit()
    return ser.conflict(db, c)


@tickets_router.get("")
def list_tickets(issue_id: uuid.UUID | None = None, status: str | None = None, p: Principal = Depends(principal),
                 db: Session = Depends(get_db)):
    p.require("tickets:read")
    q = select(m.Ticket).where(m.Ticket.org_id == p.org_id)
    if issue_id:
        q = q.where(m.Ticket.issue_id == issue_id)
    if status:
        q = q.where(m.Ticket.status == status)
    return {"items": [ser.ticket(db, t) for t in db.scalars(q.order_by(m.Ticket.created_at))]}


class TicketPatch(BaseModel):
    status: str | None = Field(None, pattern="^(todo|in_progress|blocked|done)$")
    assignee_id: uuid.UUID | None = None


@tickets_router.patch("/{ticket_id}")
def patch_ticket(ticket_id: uuid.UUID, body: TicketPatch, p: Principal = Depends(principal),
                 db: Session = Depends(get_db)):
    t = svc.update_ticket(db, p, ticket_id, status=body.status, assignee_id=body.assignee_id)
    db.commit()
    return ser.ticket(db, t)
