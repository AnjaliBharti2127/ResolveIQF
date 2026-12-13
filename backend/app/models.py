"""ORM mirror of backend/migrations/*.sql.

The SQL files are the source of truth; tests/test_schema_drift.py fails if these
models reference a table or column the migrations do not create.
"""
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import BigInteger, Date, ForeignKey, Integer, Numeric, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))


def _fk(target: str, nullable: bool = False) -> Mapped[Any]:
    return mapped_column(UUID(as_uuid=True), ForeignKey(target), nullable=nullable)


def _created() -> Mapped[datetime]:
    return mapped_column(server_default=text("now()"))


EMBED_DIM = 256


class Organization(Base):
    __tablename__ = "organizations"
    id: Mapped[uuid.UUID] = _uuid_pk()
    name: Mapped[str] = mapped_column(Text)
    slug: Mapped[str] = mapped_column(Text, unique=True)
    issue_prefix: Mapped[str] = mapped_column(Text, server_default="RIQ")
    next_issue_number: Mapped[int] = mapped_column(Integer, server_default="1")
    next_ticket_number: Mapped[int] = mapped_column(Integer, server_default="1")
    settings: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = _created()


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    email: Mapped[str] = mapped_column(Text, unique=True)
    display_name: Mapped[str] = mapped_column(Text)
    auth_subject: Mapped[str | None] = mapped_column(Text, unique=True)
    created_at: Mapped[datetime] = _created()


class Membership(Base):
    __tablename__ = "memberships"
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), primary_key=True)
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("organizations.id"), primary_key=True)
    role: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()


class Issue(Base):
    __tablename__ = "issues"
    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    number: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="open")
    classification: Mapped[str | None] = mapped_column(Text)
    priority: Mapped[str] = mapped_column(Text, server_default="medium")
    requester_id: Mapped[uuid.UUID] = _fk("users.id")
    owner_id: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    duplicate_of_id: Mapped[uuid.UUID | None] = _fk("issues.id", nullable=True)
    agent_status: Mapped[str] = mapped_column(Text, server_default="idle")
    reopen_count: Mapped[int] = mapped_column(Integer, server_default="0")
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBED_DIM))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _created()
    resolved_at: Mapped[datetime | None]
    closed_at: Mapped[datetime | None]


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    issue_id: Mapped[uuid.UUID] = _fk("issues.id")
    author_type: Mapped[str] = mapped_column(Text)
    author_id: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    content: Mapped[str] = mapped_column(Text)
    metadata_: Mapped[dict] = mapped_column("metadata", JSONB, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = _created()


class AgentState(Base):
    __tablename__ = "agent_state"
    issue_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("issues.id"), primary_key=True)
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    state: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    version: Mapped[int] = mapped_column(Integer, server_default="1")
    updated_at: Mapped[datetime] = _created()


class AgentRun(Base):
    __tablename__ = "agent_runs"
    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    issue_id: Mapped[uuid.UUID] = _fk("issues.id")
    trigger: Mapped[str] = mapped_column(Text)
    triggered_by: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    status: Mapped[str] = mapped_column(Text, server_default="queued")
    steps: Mapped[int] = mapped_column(Integer, server_default="0")
    tool_calls: Mapped[int] = mapped_column(Integer, server_default="0")
    input_tokens: Mapped[int] = mapped_column(Integer, server_default="0")
    output_tokens: Mapped[int] = mapped_column(Integer, server_default="0")
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), server_default="0")
    outcome: Mapped[dict | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]


class LlmCall(Base):
    __tablename__ = "llm_calls"
    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    run_id: Mapped[uuid.UUID | None] = _fk("agent_runs.id", nullable=True)
    issue_id: Mapped[uuid.UUID | None] = _fk("issues.id", nullable=True)
    purpose: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(Text)
    input_tokens: Mapped[int] = mapped_column(Integer, server_default="0")
    output_tokens: Mapped[int] = mapped_column(Integer, server_default="0")
    cache_read_tokens: Mapped[int] = mapped_column(Integer, server_default="0")
    cache_write_tokens: Mapped[int] = mapped_column(Integer, server_default="0")
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), server_default="0")
    latency_ms: Mapped[int] = mapped_column(Integer, server_default="0")
    stop_reason: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()


class ToolExecution(Base):
    __tablename__ = "tool_executions"
    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    issue_id: Mapped[uuid.UUID | None] = _fk("issues.id", nullable=True)
    run_id: Mapped[uuid.UUID | None] = _fk("agent_runs.id", nullable=True)
    tool_name: Mapped[str] = mapped_column(Text)
    input: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    output: Mapped[Any | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(Text)
    denial_reason: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    tool_use_id: Mapped[str | None] = mapped_column(Text)
    actor_type: Mapped[str] = mapped_column(Text, server_default="agent")
    actor_id: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, server_default="0")
    created_at: Mapped[datetime] = _created()


class Evidence(Base):
    __tablename__ = "evidence"
    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    issue_id: Mapped[uuid.UUID] = _fk("issues.id")
    seq: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(Text)
    tool_execution_id: Mapped[uuid.UUID | None] = _fk("tool_executions.id", nullable=True)
    knowledge_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    message_id: Mapped[uuid.UUID | None] = _fk("messages.id", nullable=True)
    summary: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()

    @property
    def ref(self) -> str:
        return f"E{self.seq}"


class Classification(Base):
    __tablename__ = "classifications"
    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    issue_id: Mapped[uuid.UUID] = _fk("issues.id")
    version: Mapped[int] = mapped_column(Integer)
    label: Mapped[str] = mapped_column(Text)
    rationale: Mapped[str] = mapped_column(Text)
    evidence_refs: Mapped[list] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    ungrounded_refs: Mapped[list] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    self_reported_confidence: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    run_id: Mapped[uuid.UUID | None] = _fk("agent_runs.id", nullable=True)
    change_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()


class PatchProposal(Base):
    __tablename__ = "patch_proposals"
    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    issue_id: Mapped[uuid.UUID] = _fk("issues.id")
    run_id: Mapped[uuid.UUID | None] = _fk("agent_runs.id", nullable=True)
    attempt: Mapped[int] = mapped_column(Integer)
    purpose: Mapped[str] = mapped_column(Text, server_default="fix")
    evidence_refs: Mapped[list] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    root_cause: Mapped[str] = mapped_column(Text)
    edits: Mapped[list] = mapped_column(JSONB)
    diff: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="proposed")
    workspace_id: Mapped[str | None] = mapped_column(Text)
    test_result: Mapped[dict | None] = mapped_column(JSONB)
    pr_url: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _created()


class Approval(Base):
    __tablename__ = "approvals"
    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    issue_id: Mapped[uuid.UUID | None] = _fk("issues.id", nullable=True)
    kind: Mapped[str] = mapped_column(Text)
    subject_type: Mapped[str] = mapped_column(Text)
    subject_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    summary: Mapped[str] = mapped_column(Text)
    required_roles: Mapped[list] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(Text, server_default="pending")
    requested_by_type: Mapped[str] = mapped_column(Text)
    requested_by: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    decided_by: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    decided_at: Mapped[datetime | None]
    decision_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()


class Prd(Base):
    __tablename__ = "prds"
    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    issue_id: Mapped[uuid.UUID] = _fk("issues.id")
    title: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="draft")
    current_version: Mapped[int] = mapped_column(Integer, server_default="0")
    approved_version: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _created()


class PrdVersion(Base):
    __tablename__ = "prd_versions"
    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    prd_id: Mapped[uuid.UUID] = _fk("prds.id")
    version: Mapped[int] = mapped_column(Integer)
    content: Mapped[dict] = mapped_column(JSONB)
    change_summary: Mapped[str] = mapped_column(Text)
    based_on_version: Mapped[int | None] = mapped_column(Integer)
    created_by_type: Mapped[str] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    approved_by: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    approved_at: Mapped[datetime | None]
    job_key: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()


class PrdDecision(Base):
    __tablename__ = "prd_decisions"
    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    prd_id: Mapped[uuid.UUID] = _fk("prds.id")
    requirement_key: Mapped[str] = mapped_column(Text)
    statement: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="agreed")
    source: Mapped[str] = mapped_column(Text)
    source_version: Mapped[int | None] = mapped_column(Integer)
    decided_by: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    created_at: Mapped[datetime] = _created()


class PrdFeedback(Base):
    __tablename__ = "prd_feedback"
    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    prd_id: Mapped[uuid.UUID] = _fk("prds.id")
    version: Mapped[int] = mapped_column(Integer)
    author_id: Mapped[uuid.UUID] = _fk("users.id")
    requirement_key: Mapped[str | None] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="open")
    created_at: Mapped[datetime] = _created()


class Conflict(Base):
    __tablename__ = "conflicts"
    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    prd_id: Mapped[uuid.UUID] = _fk("prds.id")
    requirement_key: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    positions: Mapped[list] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(Text, server_default="open")
    resolution: Mapped[str | None] = mapped_column(Text)
    resolved_by: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    resolved_at: Mapped[datetime | None]
    detected_by: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()


class Ticket(Base):
    __tablename__ = "tickets"
    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    issue_id: Mapped[uuid.UUID] = _fk("issues.id")
    prd_id: Mapped[uuid.UUID | None] = _fk("prds.id", nullable=True)
    prd_version: Mapped[int | None] = mapped_column(Integer)
    key: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    acceptance_criteria: Mapped[list] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    requirement_keys: Mapped[list] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    status: Mapped[str] = mapped_column(Text, server_default="todo")
    assignee_id: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    depends_on: Mapped[list] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _created()


class KnowledgeDocument(Base):
    __tablename__ = "knowledge_documents"
    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    doc_type: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)
    rule_key: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, server_default="1")
    status: Mapped[str] = mapped_column(Text, server_default="current")
    supersedes_id: Mapped[uuid.UUID | None] = _fk("knowledge_documents.id", nullable=True)
    effective_from: Mapped[date | None] = mapped_column(Date)
    reviewed_at: Mapped[date | None] = mapped_column(Date)
    issue_id: Mapped[uuid.UUID | None] = _fk("issues.id", nullable=True)
    created_by: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    metadata_: Mapped[dict] = mapped_column("metadata", JSONB, server_default=text("'{}'::jsonb"))
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBED_DIM))
    created_at: Mapped[datetime] = _created()


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    user_id: Mapped[uuid.UUID] = _fk("users.id")
    issue_id: Mapped[uuid.UUID | None] = _fk("issues.id", nullable=True)
    kind: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    read_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = _created()


class Followup(Base):
    __tablename__ = "followups"
    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    issue_id: Mapped[uuid.UUID] = _fk("issues.id")
    kind: Mapped[str] = mapped_column(Text)
    subject_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    target_user_id: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    message: Mapped[str] = mapped_column(Text)
    due_at: Mapped[datetime]
    status: Mapped[str] = mapped_column(Text, server_default="scheduled")
    attempts: Mapped[int] = mapped_column(Integer, server_default="0")
    sent_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = _created()


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID | None] = _fk("organizations.id", nullable=True)
    kind: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    idempotency_key: Mapped[str] = mapped_column(Text, unique=True)
    status: Mapped[str] = mapped_column(Text, server_default="queued")
    attempts: Mapped[int] = mapped_column(Integer, server_default="0")
    max_attempts: Mapped[int] = mapped_column(Integer, server_default="3")
    run_at: Mapped[datetime] = _created()
    locked_by: Mapped[str | None] = mapped_column(Text)
    locked_until: Mapped[datetime | None]
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _created()


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    actor_type: Mapped[str] = mapped_column(Text)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    action: Mapped[str] = mapped_column(Text)
    entity_type: Mapped[str] = mapped_column(Text)
    entity_id: Mapped[str | None] = mapped_column(Text)
    issue_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    details: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = _created()


class AiFeedback(Base):
    __tablename__ = "ai_feedback"
    id: Mapped[uuid.UUID] = _uuid_pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    issue_id: Mapped[uuid.UUID] = _fk("issues.id")
    target_type: Mapped[str] = mapped_column(Text)
    target_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    rating: Mapped[str] = mapped_column(Text)
    comment: Mapped[str | None] = mapped_column(Text)
    corrected_label: Mapped[str | None] = mapped_column(Text)
    user_id: Mapped[uuid.UUID] = _fk("users.id")
    created_at: Mapped[datetime] = _created()
