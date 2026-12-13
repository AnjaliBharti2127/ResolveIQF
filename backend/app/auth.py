"""Server-side JWT verification and the per-request Principal.

Supabase issues the access token; we verify signature, expiry and audience here
and look up the caller's membership/role in our own tables. Roles in JWT claims
are ignored (DECISION_LOG D13).
"""
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache

import jwt
from fastapi import Depends, Header, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.errors import Forbidden, Unauthorized
from app.models import Membership, Organization, User
from app.rbac import role_has

DEV_ISSUER = "resolveiq-dev"


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    email: str
    display_name: str
    org_id: uuid.UUID
    org_name: str
    role: str

    def can(self, permission: str) -> bool:
        return role_has(self.role, permission)

    def require(self, permission: str) -> None:
        if not self.can(permission):
            raise Forbidden(f"Role '{self.role}' lacks permission '{permission}'", details={"permission": permission})


@lru_cache
def _jwks_client(url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(url, cache_keys=True, lifespan=3600)


def verify_token(token: str) -> dict:
    s = get_settings()
    try:
        if s.auth_mode == "dev":
            return jwt.decode(token, s.dev_jwt_secret, algorithms=["HS256"], audience="authenticated",
                              issuer=DEV_ISSUER, options={"require": ["exp", "sub"]})
        if s.supabase_jwt_secret:
            return jwt.decode(token, s.supabase_jwt_secret, algorithms=["HS256"],
                              audience=s.supabase_jwt_audience, options={"require": ["exp", "sub"]})
        jwks_url = f"{s.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"
        signing_key = _jwks_client(jwks_url).get_signing_key_from_jwt(token)
        return jwt.decode(token, signing_key.key, algorithms=["RS256", "ES256"],
                          audience=s.supabase_jwt_audience, options={"require": ["exp", "sub"]})
    except jwt.ExpiredSignatureError as exc:
        raise Unauthorized("Token expired") from exc
    except jwt.PyJWKClientError as exc:
        raise Unauthorized("Could not obtain signing key for token") from exc
    except jwt.InvalidTokenError as exc:
        raise Unauthorized(f"Invalid token: {exc}") from exc


def issue_dev_token(user_id: uuid.UUID, email: str, ttl_minutes: int = 12 * 60) -> str:
    s = get_settings()
    if s.auth_mode != "dev":
        raise Forbidden("Dev tokens are only available in dev auth mode")
    now = datetime.now(UTC)
    claims = {"sub": str(user_id), "email": email, "aud": "authenticated", "iss": DEV_ISSUER,
              "iat": now, "exp": now + timedelta(minutes=ttl_minutes)}
    return jwt.encode(claims, s.dev_jwt_secret, algorithm="HS256")


def get_principal(
    request: Request,
    authorization: str | None = Header(default=None),
    x_org_id: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> Principal:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise Unauthorized("Missing bearer token")
    claims = verify_token(authorization.split(" ", 1)[1].strip())
    subject = str(claims["sub"])
    user = db.scalar(select(User).where(User.auth_subject == subject))
    if user is None:
        try:
            user_id = uuid.UUID(subject)
        except ValueError as exc:
            raise Unauthorized("Token subject is not a valid user id") from exc
        user = db.get(User, user_id)
    if user is None:
        email = claims.get("email")
        if not email:
            raise Forbidden("Token has no email claim; cannot provision user", code="not_provisioned")
        if db.scalar(select(User.id).where(func.lower(User.email) == email.lower())) is not None:
            # Never link by email automatically: whoever controls the IdP account would inherit the profile.
            raise Forbidden("A profile with this email exists but is not linked to this sign-in. "
                            "An administrator can link it with scripts/link_user.py.", code="account_not_linked")
        # First sign-in: create the profile row. Access still requires an admin to add a membership.
        meta = claims.get("user_metadata") or {}
        user = User(id=user_id, email=email, display_name=meta.get("full_name") or email.split("@")[0])
        db.add(user)
        db.commit()

    query = select(Membership, Organization).join(Organization, Organization.id == Membership.org_id).where(
        Membership.user_id == user.id)
    if x_org_id:
        try:
            query = query.where(Membership.org_id == uuid.UUID(x_org_id))
        except ValueError as exc:
            raise Unauthorized("X-Org-Id is not a valid id") from exc
    row = db.execute(query.order_by(Membership.created_at)).first()
    if row is None:
        raise Forbidden("You are not a member of this organization", code="not_a_member")
    membership, org = row
    principal = Principal(user.id, user.email, user.display_name, org.id, org.name, membership.role)
    request.state.principal = principal
    return principal
