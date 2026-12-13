import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.models import AuditEvent


def record(
    db: Session,
    *,
    org_id: uuid.UUID,
    action: str,
    entity_type: str,
    entity_id: Any = None,
    actor_type: str = "user",
    actor_id: uuid.UUID | None = None,
    issue_id: uuid.UUID | None = None,
    details: dict | None = None,
) -> None:
    """Append an audit event in the caller's transaction (so it commits or rolls back with the action)."""
    db.add(AuditEvent(
        org_id=org_id, actor_type=actor_type, actor_id=actor_id, action=action,
        entity_type=entity_type, entity_id=str(entity_id) if entity_id is not None else None,
        issue_id=issue_id, details=details or {},
    ))
