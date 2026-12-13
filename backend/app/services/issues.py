"""Issue lifecycle: creation, access control, conversation, status, validation, reopening."""
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app import audit
from app.agent.case_file import new_case_file
from app.auth import Principal
from app.embeddings import embed
from app.errors import Forbidden, InvalidState, NotFound
from app.models import AgentState, Classification, Issue, KnowledgeDocument, Message, Organization
from app.services import followups
from app.services.jobs import enqueue_agent_run
from app.services.notifications import notify

MANUAL_STATUSES = {"open", "investigating", "escalated", "in_progress", "resolved", "closed"}
TERMINAL = {"closed"}


def issue_key(db: Session, issue: Issue) -> str:
    prefix = db.scalar(select(Organization.issue_prefix).where(Organization.id == issue.org_id))
    return f"{prefix}-{issue.number}"


def _next_number(db: Session, org_id: uuid.UUID) -> int:
    # Row-level lock on the org row serialises concurrent creations.
    return db.execute(
        update(Organization).where(Organization.id == org_id)
        .values(next_issue_number=Organization.next_issue_number + 1)
        .returning(Organization.next_issue_number - 1)
    ).scalar_one()


def create_issue(db: Session, p: Principal, *, title: str | None, description: str) -> Issue:
    description = description.strip()
    title = (title or "").strip() or _derive_title(description)
    issue = Issue(org_id=p.org_id, number=_next_number(db, p.org_id), title=title, description=description,
                  requester_id=p.user_id, embedding=embed(f"{title}\n{description}"))
    db.add(issue)
    db.flush()
    db.add(AgentState(issue_id=issue.id, org_id=p.org_id, state=new_case_file()))
    db.add(Message(org_id=p.org_id, issue_id=issue.id, author_type="user", author_id=p.user_id, content=description))
    audit.record(db, org_id=p.org_id, actor_id=p.user_id, action="issue.created", entity_type="issue",
                 entity_id=issue.id, issue_id=issue.id, details={"title": title})
    enqueue_agent_run(db, issue, trigger="issue_created", triggered_by=p.user_id)
    return issue


def _derive_title(description: str) -> str:
    first = description.splitlines()[0].strip()
    return first if len(first) <= 90 else first[:87].rstrip() + "…"


def get_issue(db: Session, p: Principal, issue_id: uuid.UUID, *, for_update: bool = False) -> Issue:
    q = select(Issue).where(Issue.id == issue_id, Issue.org_id == p.org_id)
    if for_update:
        q = q.with_for_update()
    issue = db.scalar(q)
    if issue is None:
        raise NotFound("Issue not found")
    if not p.can("issues:read_all") and issue.requester_id != p.user_id:
        raise NotFound("Issue not found")  # don't reveal existence of other people's issues
    return issue


def list_issues(db: Session, p: Principal, *, status: str | None = None, classification: str | None = None,
                q: str | None = None, mine: bool = False, limit: int = 100) -> list[Issue]:
    stmt = select(Issue).where(Issue.org_id == p.org_id)
    if not p.can("issues:read_all") or mine:
        stmt = stmt.where(or_(Issue.requester_id == p.user_id, Issue.owner_id == p.user_id))
    if status:
        stmt = stmt.where(Issue.status.in_(status.split(",")))
    if classification:
        stmt = stmt.where(Issue.classification.in_(classification.split(",")))
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Issue.title.ilike(like), Issue.description.ilike(like)))
    return list(db.scalars(stmt.order_by(Issue.updated_at.desc()).limit(min(limit, 200))))


def _require_participant(p: Principal, issue: Issue) -> None:
    if issue.requester_id != p.user_id and not p.can("issues:manage"):
        raise Forbidden("Only the requester or staff can act on this issue")


def post_message(db: Session, p: Principal, issue: Issue, content: str) -> Message:
    _require_participant(p, issue)
    if issue.status in TERMINAL:
        raise InvalidState("Issue is closed. Reopen it to continue the conversation.")
    msg = Message(org_id=p.org_id, issue_id=issue.id, author_type="user", author_id=p.user_id, content=content.strip())
    db.add(msg)
    followups.cancel(db, issue.id, ["awaiting_info"])
    if issue.status == "needs_info":
        issue.status = "open"
    issue.updated_at = datetime.now(UTC)
    enqueue_agent_run(db, issue, trigger="user_message", triggered_by=p.user_id)
    return msg


def update_issue(db: Session, p: Principal, issue: Issue, *, status: str | None, owner_id: uuid.UUID | None,
                 priority: str | None, clear_owner: bool = False) -> Issue:
    p.require("issues:manage")
    changes: dict = {}
    if priority and priority != issue.priority:
        changes["priority"] = [issue.priority, priority]
        issue.priority = priority
    if owner_id or clear_owner:
        new_owner = None if clear_owner else owner_id
        if new_owner and not _is_member(db, p.org_id, new_owner):
            raise InvalidState("Owner must be a member of this organization")
        changes["owner_id"] = [str(issue.owner_id) if issue.owner_id else None, str(new_owner) if new_owner else None]
        issue.owner_id = new_owner
        if new_owner:
            followups.cancel(db, issue.id, ["escalation_unowned"])
            notify(db, org_id=p.org_id, user_ids=[new_owner], kind="assigned", issue_id=issue.id,
                   title=f"You now own {issue_key(db, issue)}", body=issue.title)
    if status and status != issue.status:
        if status not in MANUAL_STATUSES:
            raise InvalidState(f"Status '{status}' is set by the workflow, not manually")
        changes["status"] = [issue.status, status]
        _transition(db, issue, status, actor=p)
    if changes:
        issue.updated_at = datetime.now(UTC)
        audit.record(db, org_id=p.org_id, actor_id=p.user_id, action="issue.updated", entity_type="issue",
                     entity_id=issue.id, issue_id=issue.id, details=changes)
    return issue


def _is_member(db: Session, org_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    from app.models import Membership
    return db.get(Membership, (user_id, org_id)) is not None


def _transition(db: Session, issue: Issue, status: str, *, actor: Principal | None) -> None:
    issue.status = status
    now = datetime.now(UTC)
    key = issue_key(db, issue)
    if status == "resolved":
        issue.resolved_at = now
        notify(db, org_id=issue.org_id, user_ids=[issue.requester_id], kind="validation_request", issue_id=issue.id,
               title=f"{key} is marked resolved — does it work for you?",
               body="Please confirm the fix addresses your original problem, or tell us what is still wrong.")
        followups.schedule(db, issue, "validation_request",
                           f"{key} was resolved but the requester has not confirmed the fix yet.",
                           target_user_id=issue.requester_id)
    elif status == "closed":
        issue.closed_at = now
        followups.cancel(db, issue.id)
        _remember_resolution(db, issue)
    else:
        notify(db, org_id=issue.org_id, user_ids=[issue.requester_id], kind="status_changed", issue_id=issue.id,
               title=f"{key} is now {status.replace('_', ' ')}", body=issue.title)


def _remember_resolution(db: Session, issue: Issue) -> None:
    """Closed issues become searchable history for future duplicate detection and diagnosis (F1)."""
    state = db.get(AgentState, issue.id)
    case = state.state if state else {}
    root = (case.get("root_cause") or {}).get("hypothesis") or "not recorded"
    facts = "\n".join(f"- {f['statement']}" for f in case.get("facts", [])[:12])
    content = (f"Original report: {issue.description}\nClassification: {issue.classification}\n"
               f"Root cause / outcome: {root}\nKey facts:\n{facts or '- none recorded'}")
    title = f"{issue_key(db, issue)}: {issue.title}"
    db.add(KnowledgeDocument(org_id=issue.org_id, doc_type="resolved_issue", title=title, content=content,
                             source=f"issue:{issue.id}", issue_id=issue.id, embedding=embed(f"{title}\n{content}"),
                             effective_from=datetime.now(UTC).date(), reviewed_at=datetime.now(UTC).date()))


def validate_resolution(db: Session, p: Principal, issue: Issue, *, resolved: bool, comment: str | None) -> Issue:
    if issue.requester_id != p.user_id:
        raise Forbidden("Only the original requester can validate the resolution")
    if issue.status != "resolved":
        raise InvalidState("Only resolved issues can be validated")
    followups.cancel(db, issue.id, ["validation_request"])
    if resolved:
        audit.record(db, org_id=p.org_id, actor_id=p.user_id, action="issue.validated", entity_type="issue",
                     entity_id=issue.id, issue_id=issue.id, details={"comment": comment})
        if comment:
            db.add(Message(org_id=p.org_id, issue_id=issue.id, author_type="user", author_id=p.user_id,
                           content=f"Confirmed fixed. {comment}"))
        _transition(db, issue, "closed", actor=p)
        return issue
    return reopen(db, p, issue, reason=comment or "Requester reports the problem is not resolved.")


def reopen(db: Session, p: Principal, issue: Issue, *, reason: str) -> Issue:
    _require_participant(p, issue)
    if issue.status not in ("resolved", "closed"):
        raise InvalidState("Only resolved or closed issues can be reopened")
    previous = issue.status
    issue.status, issue.reopen_count = "open", issue.reopen_count + 1
    issue.resolved_at = issue.closed_at = None
    issue.updated_at = datetime.now(UTC)
    db.add(Message(org_id=p.org_id, issue_id=issue.id, author_type="user", author_id=p.user_id,
                   content=f"Reopening: {reason}", metadata_={"event": "reopen"}))
    audit.record(db, org_id=p.org_id, actor_id=p.user_id, action="issue.reopened", entity_type="issue",
                 entity_id=issue.id, issue_id=issue.id, details={"reason": reason, "previous_status": previous,
                                                                  "reopen_count": issue.reopen_count})
    notify(db, org_id=p.org_id, user_ids=[issue.owner_id], kind="reopened", issue_id=issue.id,
           title=f"{issue_key(db, issue)} was reopened", body=reason)
    enqueue_agent_run(db, issue, trigger="reopen", triggered_by=p.user_id,
                      note=f"The issue was reopened by the requester after being {previous}. Reason: {reason}")
    return issue


def override_classification(db: Session, p: Principal, issue: Issue, *, label: str, reason: str,
                            duplicate_of_id: uuid.UUID | None = None) -> Classification:
    """Human correction. Recorded as a classification revision, as AI feedback and as knowledge (F5)."""
    from app.models import AiFeedback
    p.require("classification:override")
    previous = issue.classification
    version = (db.scalar(select(func.max(Classification.version)).where(Classification.issue_id == issue.id)) or 0) + 1
    c = Classification(org_id=p.org_id, issue_id=issue.id, version=version, label=label, rationale=reason,
                       source="human", created_by=p.user_id, change_reason=reason)
    db.add(c)
    issue.classification = label
    if label == "duplicate":
        if not duplicate_of_id:
            raise InvalidState("duplicate_of_id is required when classifying as duplicate")
        get_issue(db, p, duplicate_of_id)
        issue.duplicate_of_id = duplicate_of_id
    db.add(AiFeedback(org_id=p.org_id, issue_id=issue.id, target_type="classification", rating="incorrect"
                      if previous and previous != label else "helpful", comment=reason, corrected_label=label,
                      user_id=p.user_id))
    if previous and previous != label:
        text = (f"For a report like: \"{issue.description[:400]}\" the agent classified it as '{previous}'. "
                f"A {p.role.replace('_', ' ')} corrected it to '{label}'. Reason: {reason}")
        db.add(KnowledgeDocument(org_id=p.org_id, doc_type="decision_feedback",
                                 title=f"Correction: {previous} → {label} ({issue_key(db, issue)})", content=text,
                                 source=f"human_correction:{p.user_id}", issue_id=issue.id, created_by=p.user_id,
                                 embedding=embed(text), effective_from=datetime.now(UTC).date(),
                                 reviewed_at=datetime.now(UTC).date()))
    audit.record(db, org_id=p.org_id, actor_id=p.user_id, action="classification.overridden",
                 entity_type="issue", entity_id=issue.id, issue_id=issue.id,
                 details={"from": previous, "to": label, "reason": reason})
    db.add(Message(org_id=p.org_id, issue_id=issue.id, author_type="system",
                   content=f"Classification changed from {previous or 'none'} to {label} by {p.display_name}: {reason}"))
    return c
