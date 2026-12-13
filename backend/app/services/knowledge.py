"""Knowledge base with provenance, versioning and similarity search."""
import uuid
from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.auth import Principal
from app.embeddings import embed
from app.errors import InvalidState, NotFound
from app.models import Issue, KnowledgeDocument


def create(db: Session, p: Principal | None, *, org_id: uuid.UUID, doc_type: str, title: str, content: str,
           source: str, rule_key: str | None = None, effective_from: date | None = None,
           status: str = "current", metadata: dict | None = None) -> KnowledgeDocument:
    doc = KnowledgeDocument(org_id=org_id, doc_type=doc_type, title=title, content=content, source=source,
                            rule_key=rule_key, effective_from=effective_from, status=status,
                            reviewed_at=datetime.now(UTC).date(), created_by=p.user_id if p else None,
                            metadata_=metadata or {}, embedding=embed(f"{title}\n{content}"))
    db.add(doc)
    db.flush()
    if p:
        audit.record(db, org_id=org_id, actor_id=p.user_id, action="knowledge.created", entity_type="knowledge",
                     entity_id=doc.id, details={"title": title, "doc_type": doc_type})
    return doc


def new_version(db: Session, p: Principal, doc_id: uuid.UUID, *, content: str, title: str | None,
                source: str, effective_from: date | None) -> KnowledgeDocument:
    """Supersede a document. The old version is kept (status=superseded) for provenance."""
    old = db.scalar(select(KnowledgeDocument).where(KnowledgeDocument.id == doc_id,
                                                    KnowledgeDocument.org_id == p.org_id).with_for_update())
    if old is None:
        raise NotFound("Document not found")
    if old.status != "current":
        raise InvalidState("Only the current version of a document can be superseded")
    old.status = "superseded"
    new = KnowledgeDocument(org_id=old.org_id, doc_type=old.doc_type, title=title or old.title, content=content,
                            rule_key=old.rule_key, source=source, version=old.version + 1, status="current",
                            supersedes_id=old.id, effective_from=effective_from, reviewed_at=datetime.now(UTC).date(),
                            created_by=p.user_id, metadata_={"previous_version_id": str(old.id)},
                            embedding=embed(f"{title or old.title}\n{content}"))
    db.add(new)
    db.flush()
    audit.record(db, org_id=p.org_id, actor_id=p.user_id, action="knowledge.superseded", entity_type="knowledge",
                 entity_id=new.id, details={"supersedes": str(old.id), "version": new.version})
    return new


def search(db: Session, org_id: uuid.UUID, query: str, *, doc_types: list[str] | None = None,
           include_superseded: bool = False, limit: int = 5) -> list[tuple[KnowledgeDocument, float]]:
    vec = embed(query)
    if vec is None:
        return []
    distance = KnowledgeDocument.embedding.cosine_distance(vec)
    stmt = select(KnowledgeDocument, distance).where(KnowledgeDocument.org_id == org_id,
                                                     KnowledgeDocument.embedding.is_not(None))
    if doc_types:
        stmt = stmt.where(KnowledgeDocument.doc_type.in_(doc_types))
    if not include_superseded:
        stmt = stmt.where(KnowledgeDocument.status == "current")
    rows = db.execute(stmt.order_by(distance).limit(limit)).all()
    return [(doc, 1.0 - float(dist)) for doc, dist in rows]


def similar_issues(db: Session, org_id: uuid.UUID, text: str, *, exclude_id: uuid.UUID | None = None,
                   limit: int = 5) -> list[tuple[Issue, float]]:
    vec = embed(text)
    if vec is None:
        return []
    distance = Issue.embedding.cosine_distance(vec)
    stmt = select(Issue, distance).where(Issue.org_id == org_id, Issue.embedding.is_not(None))
    if exclude_id:
        stmt = stmt.where(Issue.id != exclude_id, Issue.duplicate_of_id.is_distinct_from(exclude_id))
    rows = db.execute(stmt.order_by(distance).limit(limit)).all()
    return [(i, 1.0 - float(d)) for i, d in rows]


def conflicting_current_rules(docs: list[KnowledgeDocument]) -> list[dict]:
    """Two *current* documents sharing a rule_key with different content is a data problem a human must settle."""
    by_key: dict[str, list[KnowledgeDocument]] = {}
    for d in docs:
        if d.rule_key and d.status == "current":
            by_key.setdefault(d.rule_key, []).append(d)
    warnings = []
    for key, group in by_key.items():
        if len({g.content.strip() for g in group}) > 1:
            warnings.append({"rule_key": key, "documents": [{"id": str(g.id), "title": g.title,
                                                             "version": g.version, "source": g.source} for g in group],
                             "message": f"Multiple current documents define {key} differently; human confirmation required."})
    return warnings
