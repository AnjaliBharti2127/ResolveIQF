"""Link an existing profile to an identity-provider subject (an admin action, run on the server).

Use it when a seeded or pre-created user signs in through Supabase for the first time: Supabase assigns its
own user id, which differs from the profile's id. Find the id in Supabase (Authentication > Users), then:

    python -m scripts.link_user --email riya@demo.resolveiq.dev --subject 2f1c...-uuid

The link is recorded in the audit log of every organisation the user belongs to.
"""
import argparse
import sys

from sqlalchemy import func, select

from app import audit
from app.db import session_scope
from app.models import Membership, User


def link(email: str, subject: str) -> str:
    with session_scope() as db:
        user = db.scalar(select(User).where(func.lower(User.email) == email.lower()))
        if user is None:
            raise SystemExit(f"No profile with email {email}")
        holder = db.scalar(select(User).where(User.auth_subject == subject))
        if holder is not None and holder.id != user.id:
            raise SystemExit(f"Subject {subject} is already linked to {holder.email}")
        if db.get(User, _uuid_or_none(subject)) not in (None, user):
            raise SystemExit(f"Subject {subject} is the id of another profile")
        previous, user.auth_subject = user.auth_subject, subject
        for org_id in db.scalars(select(Membership.org_id).where(Membership.user_id == user.id)):
            audit.record(db, org_id=org_id, actor_type="system", action="member.auth_linked", entity_type="user",
                         entity_id=user.id, details={"email": user.email, "previous_subject": previous})
        return f"Linked {user.email} to subject {subject}"


def _uuid_or_none(value: str):
    import uuid
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m scripts.link_user")
    ap.add_argument("--email", required=True)
    ap.add_argument("--subject", required=True, help="the user's id in the identity provider (JWT sub)")
    args = ap.parse_args(argv)
    print(link(args.email, args.subject))
    return 0


if __name__ == "__main__":
    sys.exit(main())
