"""Health, auth configuration, dev login and the external cron hook."""
import hmac

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, EmailStr
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.auth import issue_dev_token
from app.config import get_settings
from app.db import get_db
from app.errors import Forbidden, NotFound, ServiceUnavailable, Unauthorized
from app.models import Membership, User

router = APIRouter(tags=["system"])


@router.get("/health")
def health():
    return {"status": "ok"}


@router.get("/health/ready")
def ready(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
        applied = db.execute(text("SELECT count(*) FROM schema_migrations")).scalar_one()
    except Exception as exc:  # report, don't hide
        raise ServiceUnavailable(f"Database not ready: {exc.__class__.__name__}") from exc
    s = get_settings()
    return {"status": "ready", "migrations_applied": applied, "environment": s.environment,
            "llm_configured": bool(s.llm_api_key), "ai_provider": s.ai_provider, "sandbox_mode": s.sandbox_mode,
            "github_configured": bool(s.github_token and s.github_repo)}


@router.get("/auth/config")
def auth_config(db: Session = Depends(get_db)):
    s = get_settings()
    out = {"mode": s.auth_mode}
    if s.auth_mode == "dev":
        rows = db.execute(select(User.email, User.display_name, Membership.role)
                          .join(Membership, Membership.user_id == User.id).order_by(Membership.role)).all()
        out["dev_users"] = [{"email": r.email, "display_name": r.display_name, "role": r.role} for r in rows]
    return out


class DevLogin(BaseModel):
    email: EmailStr


@router.post("/auth/dev-login")
def dev_login(body: DevLogin, db: Session = Depends(get_db)):
    if get_settings().auth_mode != "dev":
        raise Forbidden("Dev login is disabled")
    user = db.scalar(select(User).where(func.lower(User.email) == body.email.lower()))
    if user is None:
        raise NotFound("No seeded user with that email")
    return {"access_token": issue_dev_token(user.id, user.email), "token_type": "bearer"}


@router.post("/internal/jobs/tick")
def tick(x_cron_secret: str | None = Header(default=None)):
    """Lets an external scheduler wake the worker (Render free instances sleep)."""
    secret = get_settings().cron_secret
    if not secret:
        raise Forbidden("Cron hook disabled (CRON_SECRET not set)")
    if not x_cron_secret or not hmac.compare_digest(x_cron_secret, secret):
        raise Unauthorized("Bad cron secret")
    from app.jobs.worker import run_pending
    return run_pending(max_jobs=5)
