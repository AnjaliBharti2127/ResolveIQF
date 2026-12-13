"""Notifications and audit log."""
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import models as m
from app.auth import Principal
from app.db import get_db
from app.routers.deps import rate_limited_principal as principal
from app.services import serializers as ser

router = APIRouter(tags=["notifications", "audit"])


@router.get("/notifications")
def list_notifications(unread: bool = False, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    q = select(m.Notification).where(m.Notification.user_id == p.user_id, m.Notification.org_id == p.org_id)
    if unread:
        q = q.where(m.Notification.read_at.is_(None))
    items = db.scalars(q.order_by(m.Notification.created_at.desc()).limit(100)).all()
    unread_count = len(db.scalars(select(m.Notification.id).where(
        m.Notification.user_id == p.user_id, m.Notification.org_id == p.org_id, m.Notification.read_at.is_(None))).all())
    return {"items": [ser.notification(n) for n in items], "unread": unread_count}


@router.post("/notifications/{notification_id}/read")
def mark_read(notification_id: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    db.execute(update(m.Notification).where(m.Notification.id == notification_id, m.Notification.user_id == p.user_id)
               .values(read_at=datetime.now(UTC)))
    db.commit()
    return {"ok": True}


@router.post("/notifications/read-all")
def mark_all_read(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    db.execute(update(m.Notification).where(m.Notification.user_id == p.user_id, m.Notification.read_at.is_(None))
               .values(read_at=datetime.now(UTC)))
    db.commit()
    return {"ok": True}


@router.get("/audit")
def audit_log(action: str | None = None, issue_id: uuid.UUID | None = None, actor_type: str | None = None,
              before_id: int | None = None, limit: int = 100, p: Principal = Depends(principal),
              db: Session = Depends(get_db)):
    p.require("audit:read")
    q = select(m.AuditEvent).where(m.AuditEvent.org_id == p.org_id)
    if action:
        q = q.where(m.AuditEvent.action.like(f"{action}%"))
    if issue_id:
        q = q.where(m.AuditEvent.issue_id == issue_id)
    if actor_type:
        q = q.where(m.AuditEvent.actor_type == actor_type)
    if before_id:
        q = q.where(m.AuditEvent.id < before_id)
    rows = db.scalars(q.order_by(m.AuditEvent.id.desc()).limit(min(limit, 500))).all()
    actors = {u.id: u.display_name for u in db.scalars(select(m.User).where(
        m.User.id.in_({r.actor_id for r in rows if r.actor_id})))}
    return {"items": [{**ser.audit_event(r), "actor_name": actors.get(r.actor_id)} for r in rows]}
