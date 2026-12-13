"""PRD lifecycle: versions, the agreed-decision guard, feedback, conflicts, sign-off and tickets.

Content is stored per version as JSON (see app/agent/prd.py for the schema). Requirements carry stable
keys (FR-n, NFR-n, AC-n). Once a version is approved its requirements become agreed decisions, and no
later version may change them without an explicit, authorised conflict resolution.
"""
import copy
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app import audit
from app.auth import Principal
from app.errors import InvalidState, NotFound
from app.models import (
    Approval,
    Conflict,
    Issue,
    Membership,
    Message,
    Organization,
    Prd,
    PrdDecision,
    PrdFeedback,
    PrdVersion,
    Ticket,
    User,
)
from app.services import approvals, followups
from app.services.issues import _transition, issue_key
from app.services.notifications import notify

KEYED_SECTIONS = ("functional_requirements", "non_functional_requirements", "acceptance_criteria")
TEXT_SECTIONS = ("executive_summary", "problem_statement", "existing_workflow")
LIST_SECTIONS = ("target_users", "business_objectives", "user_stories", "success_metrics", "dependencies",
                 "risks_and_edge_cases", "open_questions")


def item_text(section: str, item: dict) -> str:
    return item.get("criterion", "") if section == "acceptance_criteria" else item.get("statement", "")


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def keyed_items(content: dict) -> dict[str, tuple[str, dict]]:
    """key -> (section, item) for every requirement and acceptance criterion."""
    out = {}
    for section in KEYED_SECTIONS:
        for item in content.get(section, []):
            out[item["key"]] = (section, item)
    return out


# ------------------------------------------------------------------ the guard

def guard(db: Session, prd: Prd, content: dict, *, proposed_by: str) -> tuple[dict, list[dict]]:
    """Keep agreed requirements exactly as agreed. Returns (content to store, conflicts to open).

    A proposal that changes or removes an agreed requirement is not applied: the agreed item is put back
    and a conflict records both positions with their sources.
    """
    content = copy.deepcopy(content)
    agreed = db.scalars(select(PrdDecision).where(PrdDecision.prd_id == prd.id, PrdDecision.status == "agreed")).all()
    items = keyed_items(content)
    conflicts = []
    for d in agreed:
        source_item = _agreed_item(db, prd, d)
        section = source_item[0] if source_item else ("acceptance_criteria" if d.requirement_key.startswith("AC")
                                                      else "non_functional_requirements"
                                                      if d.requirement_key.startswith("NFR") else
                                                      "functional_requirements")
        restored = copy.deepcopy(source_item[1]) if source_item else {"key": d.requirement_key}
        restored["criterion" if section == "acceptance_criteria" else "statement"] = d.statement
        current = items.get(d.requirement_key)
        if current is not None and _norm(item_text(current[0], current[1])) == _norm(d.statement):
            continue
        decider = db.get(User, d.decided_by) if d.decided_by else None
        proposed = item_text(*current) if current else "(removed)"
        conflicts.append({
            "requirement_key": d.requirement_key,
            "description": f"{proposed_by} proposed to {'change' if current else 'remove'} agreed requirement "
                           f"{d.requirement_key}. The agreed text was kept.",
            "positions": [
                {"source": f"Agreed decision ({d.source.replace('_', ' ')}, v{d.source_version})",
                 "stakeholder": decider.display_name if decider else None, "position": d.statement},
                {"source": f"Proposed revision by {proposed_by}", "stakeholder": None, "position": proposed},
            ]})
        if current is not None:
            current[1].clear()
            current[1].update(restored)
        else:
            content.setdefault(section, []).append(restored)
    return content, conflicts


def _agreed_item(db: Session, prd: Prd, d: PrdDecision):
    if d.source_version is None:
        return None
    v = db.scalar(select(PrdVersion).where(PrdVersion.prd_id == prd.id, PrdVersion.version == d.source_version))
    return keyed_items(v.content).get(d.requirement_key) if v else None


# ------------------------------------------------------------------ versions

def get_or_create_prd(db: Session, issue: Issue, title: str) -> Prd:
    prd = db.scalar(select(Prd).where(Prd.issue_id == issue.id).with_for_update())
    if prd is None:
        prd = Prd(org_id=issue.org_id, issue_id=issue.id, title=title[:200])
        db.add(prd)
        db.flush()
    return prd


def save_version(db: Session, prd: Prd, content: dict, *, change_summary: str, created_by_type: str,
                 created_by: uuid.UUID | None = None, job_key: str | None = None,
                 model_conflicts: list[dict] | None = None) -> tuple[PrdVersion, list[Conflict]]:
    proposer = "the agent" if created_by_type == "agent" else (db.get(User, created_by).display_name
                                                              if created_by else "a user")
    content, guard_conflicts = guard(db, prd, content, proposed_by=proposer)
    version = PrdVersion(org_id=prd.org_id, prd_id=prd.id, version=prd.current_version + 1, content=content,
                         change_summary=change_summary, based_on_version=prd.current_version or None,
                         created_by_type=created_by_type, created_by=created_by, job_key=job_key)
    db.add(version)
    prd.current_version = version.version
    prd.status = "draft"
    prd.updated_at = datetime.now(UTC)
    opened = []
    for c, detected in [(c, "guard") for c in guard_conflicts] + [(c, "agent") for c in (model_conflicts or [])]:
        row = Conflict(org_id=prd.org_id, prd_id=prd.id, requirement_key=c.get("requirement_key"),
                       description=c["description"], positions=c["positions"], detected_by=detected)
        db.add(row)
        opened.append(row)
    db.flush()
    issue = db.get(Issue, prd.issue_id)
    if issue.status not in ("closed", "resolved", "in_progress"):
        issue.status = "prd_in_review"
    audit.record(db, org_id=prd.org_id, actor_type=created_by_type, actor_id=created_by, action="prd.version_created",
                 entity_type="prd", entity_id=prd.id, issue_id=prd.issue_id,
                 details={"version": version.version, "conflicts_opened": len(opened)})
    if opened:
        managers = _members(db, prd.org_id, ("product_manager", "admin"))
        notify(db, org_id=prd.org_id, user_ids=managers, kind="conflict_detected", issue_id=prd.issue_id,
               title=f"{len(opened)} requirement conflict(s) on '{prd.title}'",
               body="Agreed requirements were protected. A PM decision is needed.")
    return version, opened


def _members(db: Session, org_id, roles) -> list[uuid.UUID]:
    return list(db.scalars(select(Membership.user_id).where(Membership.org_id == org_id, Membership.role.in_(roles))))


def get_prd(db: Session, p: Principal, prd_id: uuid.UUID, *, for_update: bool = False) -> Prd:
    q = select(Prd).where(Prd.id == prd_id, Prd.org_id == p.org_id)
    prd = db.scalar(q.with_for_update() if for_update else q)
    if prd is None:
        raise NotFound("PRD not found")
    if not p.can("issues:read_all"):
        issue = db.get(Issue, prd.issue_id)
        if issue.requester_id != p.user_id:
            raise NotFound("PRD not found")
    return prd


def version_of(db: Session, prd: Prd, version: int | None = None) -> PrdVersion:
    v = db.scalar(select(PrdVersion).where(PrdVersion.prd_id == prd.id,
                                           PrdVersion.version == (version or prd.current_version)))
    if v is None:
        raise NotFound(f"Version {version} not found")
    return v


# ------------------------------------------------------------------ feedback and revision

def add_feedback(db: Session, p: Principal, prd: Prd, *, body: str, requirement_key: str | None) -> PrdFeedback:
    p.require("prds:feedback")
    if requirement_key and requirement_key not in keyed_items(version_of(db, prd).content):
        raise InvalidState(f"{requirement_key} is not a requirement in the current version")
    fb = PrdFeedback(org_id=prd.org_id, prd_id=prd.id, version=prd.current_version, author_id=p.user_id,
                     requirement_key=requirement_key, body=body.strip())
    db.add(fb)
    db.flush()
    notify(db, org_id=prd.org_id, user_ids=[u for u in _members(db, prd.org_id, ("product_manager",))
                                            if u != p.user_id],
           kind="prd_feedback", issue_id=prd.issue_id, title=f"New feedback on '{prd.title}'", body=body[:200])
    audit.record(db, org_id=prd.org_id, actor_id=p.user_id, action="prd.feedback_added", entity_type="prd",
                 entity_id=prd.id, issue_id=prd.issue_id, details={"requirement_key": requirement_key})
    return fb


def request_revision(db: Session, p: Principal, prd: Prd, note: str | None) -> str:
    from app.services.jobs import enqueue
    p.require("prds:manage")
    key = f"prd_revise:{prd.id}:v{prd.current_version}"
    enqueue(db, kind="prd_revise", payload={"prd_id": str(prd.id), "requested_by": str(p.user_id), "note": note},
            idempotency_key=key, org_id=prd.org_id)
    audit.record(db, org_id=prd.org_id, actor_id=p.user_id, action="prd.revision_requested", entity_type="prd",
                 entity_id=prd.id, issue_id=prd.issue_id, details={"note": note})
    return key


# ------------------------------------------------------------------ sign-off

def submit_for_signoff(db: Session, p: Principal, prd: Prd) -> Approval:
    p.require("prds:manage")
    open_conflicts = db.scalar(select(func.count()).select_from(Conflict).where(Conflict.prd_id == prd.id,
                                                                                Conflict.status == "open"))
    if open_conflicts:
        raise InvalidState(f"Resolve the {open_conflicts} open conflict(s) before requesting sign-off")
    v = version_of(db, prd)
    if prd.approved_version == v.version:
        raise InvalidState("This version is already approved")
    prd.status = "in_review"
    issue = db.get(Issue, prd.issue_id)
    return approvals.request_approval(db, issue=issue, org_id=prd.org_id, kind="prd_signoff", subject_type="prd_version",
                                      subject_id=v.id, summary=f"Sign off PRD '{prd.title}' v{v.version}",
                                      requested_by_type="user", requested_by=p.user_id)


@approvals.register_effect("prd_signoff")
def on_signoff(db: Session, approval: Approval, p: Principal, approved: bool) -> None:
    v = db.get(PrdVersion, approval.subject_id)
    prd = db.scalar(select(Prd).where(Prd.id == v.prd_id).with_for_update())
    if not approved:
        prd.status = "draft"
        if approval.decision_note:
            db.add(PrdFeedback(org_id=prd.org_id, prd_id=prd.id, version=v.version, author_id=p.user_id,
                               body=f"Sign-off rejected: {approval.decision_note}"))
        return
    if v.version != prd.current_version:
        raise InvalidState(f"v{v.version} is no longer the current version (v{prd.current_version}); "
                           "submit the current version instead")
    now = datetime.now(UTC)
    prd.status, prd.approved_version, prd.updated_at = "approved", v.version, now
    v.approved_by, v.approved_at = p.user_id, now
    agreed = {d.requirement_key: d for d in db.scalars(select(PrdDecision).where(
        PrdDecision.prd_id == prd.id, PrdDecision.status == "agreed"))}
    for key, (section, item) in keyed_items(v.content).items():
        if key not in agreed:  # the guard guarantees existing agreed items are unchanged in this version
            db.add(PrdDecision(org_id=prd.org_id, prd_id=prd.id, requirement_key=key, statement=item_text(section, item),
                               source="prd_approval", source_version=v.version, decided_by=p.user_id))
    db.execute(update(PrdFeedback).where(PrdFeedback.prd_id == prd.id, PrdFeedback.status == "open",
                                         PrdFeedback.version < v.version).values(status="incorporated"))
    tickets = generate_tickets(db, prd, v)
    issue = db.get(Issue, prd.issue_id, with_for_update=True)
    issue.status = "planned"
    key = issue_key(db, issue)
    notify(db, org_id=prd.org_id, user_ids=[issue.requester_id, issue.owner_id], kind="prd_approved",
           issue_id=issue.id, title=f"{key}: PRD v{v.version} approved",
           body=f"{len(tickets)} engineering ticket(s) created from the approved version.")
    db.add(Message(org_id=prd.org_id, issue_id=issue.id, author_type="system",
                   content=f"PRD v{v.version} was approved by {p.display_name}. {len(tickets)} engineering ticket(s) "
                           f"were created and linked to this version.",
                   metadata_={"event": "prd_approved", "prd_version": v.version}))


def _next_ticket_number(db: Session, org_id) -> int:
    return db.execute(update(Organization).where(Organization.id == org_id)
                      .values(next_ticket_number=Organization.next_ticket_number + 1)
                      .returning(Organization.next_ticket_number - 1)).scalar_one()


def generate_tickets(db: Session, prd: Prd, v: PrdVersion) -> list[Ticket]:
    """One ticket per functional requirement of the approved version, with its acceptance criteria.

    Deterministic on purpose: tickets must trace exactly to approved requirements. Idempotent per version.
    """
    existing = db.scalars(select(Ticket).where(Ticket.prd_id == prd.id, Ticket.prd_version == v.version)).all()
    if existing:
        return list(existing)
    org = db.get(Organization, prd.org_id)
    content = v.content
    nfr = [f"{n['key']}: {n['statement']}" for n in content.get("non_functional_requirements", [])]
    created = []
    for fr in content.get("functional_requirements", []):
        acs = [a for a in content.get("acceptance_criteria", []) if fr["key"] in a.get("requirement_keys", [])]
        description = "\n".join([
            fr["statement"], "", f"Priority: {fr.get('priority', 'unspecified')}",
            f"Why: {fr.get('rationale') or 'see PRD'}", "",
            *(["Non-functional requirements that apply:", *[f"- {x}" for x in nfr], ""] if nfr else []),
            f"Source: PRD '{prd.title}' v{v.version} ({fr['key']}).",
        ])
        t = Ticket(org_id=prd.org_id, issue_id=prd.issue_id, prd_id=prd.id, prd_version=v.version,
                   key=f"{org.issue_prefix}-T{_next_ticket_number(db, prd.org_id)}",
                   title=f"{fr['key']}: {fr['statement'][:110]}", description=description,
                   acceptance_criteria=[{"key": a["key"], "criterion": a["criterion"]} for a in acs],
                   requirement_keys=[fr["key"], *[a["key"] for a in acs]])
        db.add(t)
        created.append(t)
    db.flush()
    return created


# ------------------------------------------------------------------ conflicts

def resolve_conflict(db: Session, p: Principal, conflict_id: uuid.UUID, *, resolution: str,
                     chosen_statement: str | None) -> Conflict:
    p.require("conflicts:resolve")
    c = db.scalar(select(Conflict).where(Conflict.id == conflict_id, Conflict.org_id == p.org_id).with_for_update())
    if c is None:
        raise NotFound("Conflict not found")
    if c.status != "open":
        raise InvalidState("Conflict is already resolved")
    prd = db.scalar(select(Prd).where(Prd.id == c.prd_id).with_for_update())
    now = datetime.now(UTC)
    c.status, c.resolution, c.resolved_by, c.resolved_at = "resolved", resolution, p.user_id, now
    if c.requirement_key and chosen_statement:
        db.execute(update(PrdDecision).where(PrdDecision.prd_id == prd.id, PrdDecision.requirement_key == c.requirement_key,
                                             PrdDecision.status == "agreed").values(status="superseded"))
        content = copy.deepcopy(version_of(db, prd).content)
        items = keyed_items(content)
        if c.requirement_key in items:
            section, item = items[c.requirement_key]
            item["criterion" if section == "acceptance_criteria" else "statement"] = chosen_statement
        else:
            section = ("acceptance_criteria" if c.requirement_key.startswith("AC") else "non_functional_requirements"
                       if c.requirement_key.startswith("NFR") else "functional_requirements")
            field = "criterion" if section == "acceptance_criteria" else "statement"
            content.setdefault(section, []).append({"key": c.requirement_key, field: chosen_statement})
        db.flush()
        new_version = PrdVersion(org_id=prd.org_id, prd_id=prd.id, version=prd.current_version + 1, content=content,
                                 change_summary=f"{c.requirement_key} set by conflict resolution ({p.display_name}): "
                                                f"{resolution[:200]}",
                                 based_on_version=prd.current_version, created_by_type="user", created_by=p.user_id)
        db.add(new_version)
        prd.current_version, prd.status, prd.updated_at = new_version.version, "draft", now
        db.add(PrdDecision(org_id=prd.org_id, prd_id=prd.id, requirement_key=c.requirement_key,
                           statement=chosen_statement, source="conflict_resolution",
                           source_version=new_version.version, decided_by=p.user_id))
    audit.record(db, org_id=p.org_id, actor_id=p.user_id, action="conflict.resolved", entity_type="conflict",
                 entity_id=c.id, issue_id=prd.issue_id,
                 details={"requirement_key": c.requirement_key, "resolution": resolution,
                          "chosen_statement": chosen_statement})
    return c


# ------------------------------------------------------------------ comparison

def diff_versions(a: dict, b: dict) -> dict:
    """Section-by-section comparison. Keyed requirements are matched by key, so renumbering is visible."""
    out: dict = {"text": {}, "keyed": {}, "lists": {}}
    for s in TEXT_SECTIONS:
        if (a.get(s) or "") != (b.get(s) or ""):
            out["text"][s] = {"before": a.get(s), "after": b.get(s)}
    ps_a, ps_b = a.get("proposed_solution") or {}, b.get("proposed_solution") or {}
    if ps_a != ps_b:
        out["text"]["proposed_solution"] = {"before": ps_a, "after": ps_b}
    for s in KEYED_SECTIONS:
        ia = {i["key"]: i for i in a.get(s, [])}
        ib = {i["key"]: i for i in b.get(s, [])}
        changes = []
        for k in sorted(set(ia) | set(ib), key=lambda x: (len(x), x)):
            if k not in ia:
                changes.append({"key": k, "change": "added", "after": ib[k]})
            elif k not in ib:
                changes.append({"key": k, "change": "removed", "before": ia[k]})
            elif ia[k] != ib[k]:
                changes.append({"key": k, "change": "changed", "before": ia[k], "after": ib[k]})
        if changes:
            out["keyed"][s] = changes
    for s in LIST_SECTIONS:
        la, lb = a.get(s) or [], b.get(s) or []
        if la != lb:
            out["lists"][s] = {"added": [x for x in lb if x not in la], "removed": [x for x in la if x not in lb]}
    return out


# ------------------------------------------------------------------ tickets

def update_ticket(db: Session, p: Principal, ticket_id: uuid.UUID, *, status: str | None,
                  assignee_id: uuid.UUID | None) -> Ticket:
    p.require("tickets:update")
    t = db.scalar(select(Ticket).where(Ticket.id == ticket_id, Ticket.org_id == p.org_id).with_for_update())
    if t is None:
        raise NotFound("Ticket not found")
    issue = db.get(Issue, t.issue_id, with_for_update=True)
    if assignee_id is not None:
        if db.get(Membership, (assignee_id, p.org_id)) is None:
            raise InvalidState("Assignee is not a member of this organisation")
        t.assignee_id = assignee_id
    if status is not None and status != t.status:
        if status in ("in_progress", "done"):
            deps = db.scalars(select(Ticket).where(Ticket.org_id == p.org_id, Ticket.key.in_(t.depends_on or []))).all()
            waiting = [d.key for d in deps if d.status != "done"]
            if waiting:
                raise InvalidState(f"Blocked by unfinished dependencies: {', '.join(waiting)}")
        previous, t.status = t.status, status
        if status == "blocked":
            followups.schedule(db, issue, "blocked_ticket", f"Ticket {t.key} is blocked.",
                               target_user_id=t.assignee_id or issue.owner_id, subject_id=t.id)
        elif previous == "blocked":
            followups.cancel(db, issue.id, ["blocked_ticket"], subject_id=t.id)
        notify(db, org_id=p.org_id, user_ids=[issue.requester_id], kind="progress", issue_id=issue.id,
               title=f"{t.key} is now {status.replace('_', ' ')}", body=t.title)
        db.flush()
        siblings = db.scalars(select(Ticket.status).where(Ticket.issue_id == issue.id, Ticket.prd_id == t.prd_id,
                                                          Ticket.prd_version == t.prd_version)).all()
        if status == "in_progress" and issue.status == "planned":
            issue.status = "in_progress"
        if siblings and all(s == "done" for s in siblings) and issue.status not in ("resolved", "closed"):
            _transition(db, issue, "resolved", actor=p)
    t.updated_at = datetime.now(UTC)
    audit.record(db, org_id=p.org_id, actor_id=p.user_id, action="ticket.updated", entity_type="ticket",
                 entity_id=t.id, issue_id=issue.id, details={"status": t.status,
                                                             "assignee_id": str(t.assignee_id) if t.assignee_id else None})
    return t
