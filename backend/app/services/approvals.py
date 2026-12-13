"""Human approval gates.

Approvals are bound to a specific subject (a patch, a PRD version). Deciding one
checks the decider's role server-side, records an audit event, and runs the
kind-specific effect (DECISION_LOG D21) inside the same transaction.
"""
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app import audit
from app.auth import Principal
from app.errors import Forbidden, InvalidState, NotFound
from app.models import Approval, Issue, Membership
from app.rbac import approval_roles
from app.services import followups
from app.services.notifications import notify

# kind -> effect(db, approval, principal, approved: bool). Registered by the owning modules.
EFFECTS: dict[str, Callable[[Session, Approval, Principal, bool], None]] = {}


def register_effect(kind: str):
    def deco(fn):
        EFFECTS[kind] = fn
        return fn
    return deco


def request_approval(db: Session, *, issue: Issue | None, org_id: uuid.UUID, kind: str, subject_type: str,
                     subject_id: uuid.UUID, summary: str, requested_by_type: str,
                     requested_by: uuid.UUID | None = None) -> Approval:
    """Create a pending approval, or return the existing pending one for the same subject (idempotent)."""
    roles = approval_roles(kind)
    db.execute(insert(Approval).values(
        org_id=org_id, issue_id=issue.id if issue else None, kind=kind, subject_type=subject_type,
        subject_id=subject_id, summary=summary, required_roles=roles, requested_by_type=requested_by_type,
        requested_by=requested_by,
    ).on_conflict_do_nothing(index_elements=["kind", "subject_id"], index_where=Approval.status == "pending"))
    approval = db.scalar(select(Approval).where(Approval.kind == kind, Approval.subject_id == subject_id,
                                                Approval.status == "pending"))
    approvers = db.scalars(select(Membership.user_id).where(Membership.org_id == org_id, Membership.role.in_(roles)))
    notify(db, org_id=org_id, user_ids=list(approvers), kind="approval_requested", issue_id=approval.issue_id,
           title=f"Approval needed: {kind.replace('_', ' ')}", body=summary)
    if issue is not None:
        followups.schedule(db, issue, "pending_approval", f"Approval pending: {summary}", target_user_id=None,
                           subject_id=approval.id)
    audit.record(db, org_id=org_id, actor_type=requested_by_type, actor_id=requested_by, action="approval.requested",
                 entity_type="approval", entity_id=approval.id, issue_id=approval.issue_id,
                 details={"kind": kind, "subject_id": str(subject_id)})
    return approval


def decide(db: Session, p: Principal, approval_id: uuid.UUID, *, approve: bool, note: str | None) -> Approval:
    approval = db.scalar(select(Approval).where(Approval.id == approval_id, Approval.org_id == p.org_id)
                         .with_for_update())
    if approval is None:
        raise NotFound("Approval not found")
    if approval.status != "pending":
        raise InvalidState(f"Approval is already {approval.status}")
    if p.role not in approval.required_roles or not p.can(f"approvals:decide:{approval.kind}"):
        audit.record(db, org_id=p.org_id, actor_id=p.user_id, action="approval.decision_denied",
                     entity_type="approval", entity_id=approval.id, issue_id=approval.issue_id,
                     details={"role": p.role, "required_roles": approval.required_roles})
        db.commit()  # keep the record of the denied attempt
        raise Forbidden(f"Role '{p.role}' cannot decide '{approval.kind}' approvals",
                        details={"required_roles": approval.required_roles})
    approval.status = "approved" if approve else "rejected"
    approval.decided_by, approval.decided_at, approval.decision_note = p.user_id, datetime.now(UTC), note
    if approval.issue_id:
        followups.cancel(db, approval.issue_id, ["pending_approval"], subject_id=approval.id)
    audit.record(db, org_id=p.org_id, actor_id=p.user_id, action=f"approval.{approval.status}",
                 entity_type="approval", entity_id=approval.id, issue_id=approval.issue_id,
                 details={"kind": approval.kind, "note": note})
    db.flush()  # the effect re-reads state through the policy gate; it must see this decision
    effect = EFFECTS.get(approval.kind)
    if effect is not None:
        effect(db, approval, p, approve)
    return approval
