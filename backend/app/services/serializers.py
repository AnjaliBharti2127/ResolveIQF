"""Explicit response shapes. Keeping them in one place makes the API contract easy to review."""
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app import models as m


def _iso(v):
    return v.isoformat() if v is not None else None


def _id(v):
    return str(v) if v is not None else None


def user_brief(db: Session, user_id) -> dict | None:
    if user_id is None:
        return None
    u = db.get(m.User, user_id)
    return {"id": str(u.id), "display_name": u.display_name, "email": u.email} if u else {"id": str(user_id)}


def issue(db: Session, i: m.Issue, key: str) -> dict:
    return {
        "id": str(i.id), "key": key, "number": i.number, "title": i.title, "description": i.description,
        "status": i.status, "classification": i.classification, "priority": i.priority,
        "requester": user_brief(db, i.requester_id), "owner": user_brief(db, i.owner_id),
        "duplicate_of_id": _id(i.duplicate_of_id), "agent_status": i.agent_status, "reopen_count": i.reopen_count,
        "created_at": _iso(i.created_at), "updated_at": _iso(i.updated_at),
        "resolved_at": _iso(i.resolved_at), "closed_at": _iso(i.closed_at),
    }


def message(db: Session, x: m.Message) -> dict:
    return {"id": str(x.id), "author_type": x.author_type, "author": user_brief(db, x.author_id),
            "content": x.content, "metadata": x.metadata_, "created_at": _iso(x.created_at)}


def classification(x: m.Classification) -> dict:
    return {"id": str(x.id), "version": x.version, "label": x.label, "rationale": x.rationale,
            "evidence_refs": x.evidence_refs, "ungrounded_refs": x.ungrounded_refs,
            "self_reported_confidence": x.self_reported_confidence, "confidence_calibrated": False,
            "source": x.source, "created_by": _id(x.created_by), "change_reason": x.change_reason,
            "run_id": _id(x.run_id), "created_at": _iso(x.created_at)}


def evidence(x: m.Evidence) -> dict:
    return {"id": str(x.id), "ref": x.ref, "kind": x.kind, "summary": x.summary,
            "tool_execution_id": _id(x.tool_execution_id), "knowledge_id": _id(x.knowledge_id),
            "message_id": _id(x.message_id), "created_at": _iso(x.created_at)}


def tool_execution(x: m.ToolExecution) -> dict:
    return {"id": str(x.id), "run_id": _id(x.run_id), "tool_name": x.tool_name, "input": x.input,
            "output": x.output, "status": x.status, "denial_reason": x.denial_reason, "error": x.error,
            "actor_type": x.actor_type, "duration_ms": x.duration_ms, "created_at": _iso(x.created_at)}


def run(x: m.AgentRun) -> dict:
    return {"id": str(x.id), "issue_id": str(x.issue_id), "trigger": x.trigger, "status": x.status,
            "steps": x.steps, "tool_calls": x.tool_calls, "input_tokens": x.input_tokens,
            "output_tokens": x.output_tokens, "cost_usd": float(x.cost_usd or Decimal(0)), "error": x.error,
            "created_at": _iso(x.created_at), "started_at": _iso(x.started_at), "finished_at": _iso(x.finished_at),
            "duration_ms": int((x.finished_at - x.started_at).total_seconds() * 1000)
            if x.finished_at and x.started_at else None}


def patch(x: m.PatchProposal) -> dict:
    return {"id": str(x.id), "attempt": x.attempt, "purpose": x.purpose, "evidence_refs": x.evidence_refs,
            "root_cause": x.root_cause, "edits": x.edits, "diff": x.diff,
            "status": x.status, "test_result": x.test_result, "pr_url": x.pr_url,
            "created_at": _iso(x.created_at), "updated_at": _iso(x.updated_at)}


def approval(db: Session, x: m.Approval, issue_key: str | None = None) -> dict:
    return {"id": str(x.id), "issue_id": _id(x.issue_id), "issue_key": issue_key, "kind": x.kind,
            "subject_type": x.subject_type, "subject_id": str(x.subject_id), "summary": x.summary,
            "required_roles": x.required_roles, "status": x.status, "requested_by_type": x.requested_by_type,
            "requested_by": user_brief(db, x.requested_by), "decided_by": user_brief(db, x.decided_by),
            "decided_at": _iso(x.decided_at), "decision_note": x.decision_note, "created_at": _iso(x.created_at)}


def knowledge(x: m.KnowledgeDocument, *, include_content: bool = True, score: float | None = None) -> dict:
    d = {"id": str(x.id), "doc_type": x.doc_type, "title": x.title, "rule_key": x.rule_key, "source": x.source,
         "version": x.version, "status": x.status, "supersedes_id": _id(x.supersedes_id),
         "effective_from": _iso(x.effective_from), "reviewed_at": _iso(x.reviewed_at),
         "issue_id": _id(x.issue_id), "metadata": x.metadata_, "created_at": _iso(x.created_at)}
    if include_content:
        d["content"] = x.content
    if score is not None:
        d["score"] = round(score, 4)
    return d


def notification(x: m.Notification) -> dict:
    return {"id": str(x.id), "issue_id": _id(x.issue_id), "kind": x.kind, "title": x.title, "body": x.body,
            "read_at": _iso(x.read_at), "created_at": _iso(x.created_at)}


def followup(x: m.Followup) -> dict:
    return {"id": str(x.id), "kind": x.kind, "message": x.message, "due_at": _iso(x.due_at), "status": x.status,
            "target_user_id": _id(x.target_user_id), "sent_at": _iso(x.sent_at)}


def audit_event(x: m.AuditEvent) -> dict:
    return {"id": x.id, "actor_type": x.actor_type, "actor_id": _id(x.actor_id), "action": x.action,
            "entity_type": x.entity_type, "entity_id": x.entity_id, "issue_id": _id(x.issue_id),
            "details": x.details, "created_at": _iso(x.created_at)}


def prd_version(x: m.PrdVersion) -> dict:
    return {"id": str(x.id), "version": x.version, "content": x.content, "change_summary": x.change_summary,
            "based_on_version": x.based_on_version, "created_by_type": x.created_by_type,
            "created_by": _id(x.created_by), "approved_by": _id(x.approved_by), "approved_at": _iso(x.approved_at),
            "created_at": _iso(x.created_at)}


def prd(x: m.Prd) -> dict:
    return {"id": str(x.id), "issue_id": str(x.issue_id), "title": x.title, "status": x.status,
            "current_version": x.current_version, "approved_version": x.approved_version,
            "created_at": _iso(x.created_at), "updated_at": _iso(x.updated_at)}


def prd_decision(x: m.PrdDecision) -> dict:
    return {"id": str(x.id), "requirement_key": x.requirement_key, "statement": x.statement, "status": x.status,
            "source": x.source, "source_version": x.source_version, "decided_by": _id(x.decided_by),
            "created_at": _iso(x.created_at)}


def prd_feedback(db: Session, x: m.PrdFeedback) -> dict:
    return {"id": str(x.id), "version": x.version, "author": user_brief(db, x.author_id),
            "requirement_key": x.requirement_key, "body": x.body, "status": x.status, "created_at": _iso(x.created_at)}


def conflict(db: Session, x: m.Conflict) -> dict:
    return {"id": str(x.id), "prd_id": str(x.prd_id), "requirement_key": x.requirement_key,
            "description": x.description, "positions": x.positions, "status": x.status, "resolution": x.resolution,
            "resolved_by": user_brief(db, x.resolved_by), "resolved_at": _iso(x.resolved_at),
            "detected_by": x.detected_by, "created_at": _iso(x.created_at)}


def ticket(db: Session, x: m.Ticket) -> dict:
    return {"id": str(x.id), "key": x.key, "issue_id": str(x.issue_id), "prd_id": _id(x.prd_id),
            "prd_version": x.prd_version, "title": x.title, "description": x.description,
            "acceptance_criteria": x.acceptance_criteria, "requirement_keys": x.requirement_keys,
            "status": x.status, "assignee": user_brief(db, x.assignee_id), "depends_on": x.depends_on,
            "created_at": _iso(x.created_at), "updated_at": _iso(x.updated_at)}


def jsonable(v: Any) -> Any:
    if isinstance(v, Decimal):
        return float(v)
    return v
