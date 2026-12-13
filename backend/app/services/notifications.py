import uuid
from collections.abc import Iterable

from sqlalchemy.orm import Session

from app.models import Notification


def notify(db: Session, *, org_id: uuid.UUID, user_ids: Iterable[uuid.UUID | None], kind: str, title: str,
           body: str, issue_id: uuid.UUID | None = None) -> int:
    count = 0
    for uid in {u for u in user_ids if u}:
        db.add(Notification(org_id=org_id, user_id=uid, issue_id=issue_id, kind=kind, title=title, body=body))
        count += 1
    return count
