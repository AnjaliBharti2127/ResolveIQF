import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models as m
from app.auth import Principal
from app.db import get_db
from app.routers.deps import rate_limited_principal as principal
from app.services import approvals as svc
from app.services import serializers as ser
from app.services.issues import issue_key

router = APIRouter(prefix="/approvals", tags=["approvals"])


class Decision(BaseModel):
    approve: bool
    note: str | None = Field(default=None, max_length=2000)


@router.get("")
def list_approvals(status: str | None = "pending", p: Principal = Depends(principal), db: Session = Depends(get_db)):
    p.require("approvals:read")
    q = select(m.Approval).where(m.Approval.org_id == p.org_id)
    if status:
        q = q.where(m.Approval.status.in_(status.split(",")))
    if not p.can("issues:read_all"):
        q = q.join(m.Issue, m.Issue.id == m.Approval.issue_id).where(m.Issue.requester_id == p.user_id)
    items = []
    for a in db.scalars(q.order_by(m.Approval.created_at.desc()).limit(200)):
        issue = db.get(m.Issue, a.issue_id) if a.issue_id else None
        d = ser.approval(db, a, issue_key(db, issue) if issue else None)
        d["can_decide"] = p.role in a.required_roles and a.status == "pending"
        items.append(d)
    return {"items": items}


@router.post("/{approval_id}/decision")
def decide(approval_id: uuid.UUID, body: Decision, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    approval = svc.decide(db, p, approval_id, approve=body.approve, note=body.note)
    db.commit()
    return ser.approval(db, approval)
