import uuid
from typing import Literal

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, EmailStr
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit
from app import models as m
from app.auth import Principal
from app.config import get_settings
from app.db import get_db
from app.errors import InvalidState, NotFound
from app.rbac import permissions_for
from app.routers.deps import rate_limited_principal as principal

router = APIRouter(tags=["org"])

RoleName = Literal["requester", "engineer", "product_manager", "admin"]
DEFAULT_SETTINGS = {"autonomous_patching": True, "github_enabled": False}


class SettingsPatch(BaseModel):
    autonomous_patching: bool | None = None
    github_enabled: bool | None = None


class MemberAdd(BaseModel):
    email: EmailStr
    role: RoleName


class MemberPatch(BaseModel):
    role: RoleName


def org_settings(org: m.Organization) -> dict:
    return {**DEFAULT_SETTINGS, **(org.settings or {})}


@router.get("/me")
def me(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    orgs = db.execute(select(m.Organization.id, m.Organization.name, m.Membership.role)
                      .join(m.Membership, m.Membership.org_id == m.Organization.id)
                      .where(m.Membership.user_id == p.user_id)).all()
    org = db.get(m.Organization, p.org_id)
    s = get_settings()
    # What is real in this workspace, so the UI never presents sample data or a missing integration as live.
    workspace = {"sample_data": bool((org.settings or {}).get("sample_data")),
                 "ai_provider": s.ai_provider, "ai_configured": bool(s.llm_api_key), "routine_model": s.routine_model,
                 "hard_model": s.hard_model, "github_configured": bool(s.github_token and s.github_repo),
                 "sandbox_mode": s.sandbox_mode}
    return {"user": {"id": str(p.user_id), "email": p.email, "display_name": p.display_name},
            "org": {"id": str(p.org_id), "name": p.org_name}, "role": p.role, "permissions": permissions_for(p.role),
            "workspace": workspace,
            "organizations": [{"id": str(o.id), "name": o.name, "role": o.role} for o in orgs]}


@router.get("/org")
def get_org(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    org = db.get(m.Organization, p.org_id)
    return {"id": str(org.id), "name": org.name, "slug": org.slug, "issue_prefix": org.issue_prefix,
            "settings": org_settings(org)}


@router.patch("/org/settings")
def patch_settings(body: SettingsPatch, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    p.require("org:manage")
    org = db.scalar(select(m.Organization).where(m.Organization.id == p.org_id).with_for_update())
    changes = body.model_dump(exclude_none=True)
    org.settings = {**org_settings(org), **changes}
    audit.record(db, org_id=p.org_id, actor_id=p.user_id, action="org.settings_changed", entity_type="organization",
                 entity_id=org.id, details=changes)
    db.commit()
    return {"settings": org_settings(org)}


@router.get("/org/members")
def list_members(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    p.require("org:read")
    rows = db.execute(select(m.User, m.Membership).join(m.Membership, m.Membership.user_id == m.User.id)
                      .where(m.Membership.org_id == p.org_id).order_by(m.User.display_name)).all()
    return {"items": [{"id": str(u.id), "email": u.email, "display_name": u.display_name, "role": mb.role,
                       "joined_at": mb.created_at.isoformat()} for u, mb in rows]}


@router.post("/org/members", status_code=status.HTTP_201_CREATED)
def add_member(body: MemberAdd, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    p.require("org:manage")
    user = db.scalar(select(m.User).where(func.lower(m.User.email) == body.email.lower()))
    if user is None:
        raise NotFound("No account with that email has signed in yet. Ask them to sign in once, then add them.")
    if db.get(m.Membership, (user.id, p.org_id)):
        raise InvalidState("User is already a member")
    db.add(m.Membership(user_id=user.id, org_id=p.org_id, role=body.role))
    audit.record(db, org_id=p.org_id, actor_id=p.user_id, action="member.added", entity_type="user",
                 entity_id=user.id, details={"role": body.role, "email": user.email})
    db.commit()
    return {"id": str(user.id), "email": user.email, "role": body.role}


@router.patch("/org/members/{user_id}")
def change_role(user_id: uuid.UUID, body: MemberPatch, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    p.require("org:manage")
    mb = db.get(m.Membership, (user_id, p.org_id))
    if mb is None:
        raise NotFound("Member not found")
    if mb.role == "admin" and body.role != "admin":
        admins = db.scalar(select(func.count()).select_from(m.Membership).where(
            m.Membership.org_id == p.org_id, m.Membership.role == "admin"))
        if admins <= 1:
            raise InvalidState("An organization must keep at least one admin")
    old = mb.role
    mb.role = body.role
    audit.record(db, org_id=p.org_id, actor_id=p.user_id, action="member.role_changed", entity_type="user",
                 entity_id=user_id, details={"from": old, "to": body.role})
    db.commit()
    return {"id": str(user_id), "role": body.role}


@router.get("/integrations")
def integrations(refresh: bool = False, p: Principal = Depends(principal)):
    """Live checks of the AI provider, GitHub, the sandbox runner, auth and the database. Refreshing is for admins."""
    from app.services.integrations import check_all
    return check_all(refresh=refresh and p.can("org:manage"))

