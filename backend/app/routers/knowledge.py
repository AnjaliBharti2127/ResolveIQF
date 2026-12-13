import uuid
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models as m
from app.auth import Principal
from app.db import get_db
from app.errors import NotFound
from app.routers.deps import rate_limited_principal as principal
from app.services import knowledge as svc
from app.services import serializers as ser

router = APIRouter(prefix="/knowledge", tags=["knowledge"])

DocType = Literal["business_rule", "product_doc", "resolved_issue", "prd", "runbook", "decision_feedback"]


class DocCreate(BaseModel):
    doc_type: DocType
    title: str = Field(min_length=3, max_length=200)
    content: str = Field(min_length=10, max_length=20000)
    source: str = Field(min_length=2, max_length=500, description="Where this came from: URL, owner, document path")
    rule_key: str | None = Field(default=None, max_length=50)
    effective_from: date | None = None


class DocVersion(BaseModel):
    content: str = Field(min_length=10, max_length=20000)
    title: str | None = Field(default=None, max_length=200)
    source: str = Field(min_length=2, max_length=500)
    effective_from: date | None = None


@router.get("")
def list_docs(doc_type: str | None = None, include_superseded: bool = True, p: Principal = Depends(principal),
              db: Session = Depends(get_db)):
    p.require("knowledge:read")
    q = select(m.KnowledgeDocument).where(m.KnowledgeDocument.org_id == p.org_id)
    if doc_type:
        q = q.where(m.KnowledgeDocument.doc_type.in_(doc_type.split(",")))
    if not include_superseded:
        q = q.where(m.KnowledgeDocument.status == "current")
    docs = db.scalars(q.order_by(m.KnowledgeDocument.doc_type, m.KnowledgeDocument.title,
                                 m.KnowledgeDocument.version.desc())).all()
    return {"items": [ser.knowledge(d, include_content=False) for d in docs]}


@router.get("/search")
def search(q: str, doc_type: str | None = None, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    p.require("knowledge:read")
    results = svc.search(db, p.org_id, q, doc_types=doc_type.split(",") if doc_type else None,
                         include_superseded=True, limit=10)
    return {"items": [ser.knowledge(d, score=s) for d, s in results],
            "note": "Similarity uses local lexical embeddings (word overlap), not semantic embeddings."}


@router.get("/{doc_id}")
def get_doc(doc_id: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    p.require("knowledge:read")
    doc = db.scalar(select(m.KnowledgeDocument).where(m.KnowledgeDocument.id == doc_id,
                                                      m.KnowledgeDocument.org_id == p.org_id))
    if doc is None:
        raise NotFound("Document not found")
    history = []
    cursor = doc
    while cursor.supersedes_id:
        cursor = db.get(m.KnowledgeDocument, cursor.supersedes_id)
        history.append(ser.knowledge(cursor, include_content=False))
    newer = db.scalar(select(m.KnowledgeDocument).where(m.KnowledgeDocument.supersedes_id == doc.id))
    return {**ser.knowledge(doc), "history": history, "superseded_by": str(newer.id) if newer else None}


@router.post("", status_code=status.HTTP_201_CREATED)
def create_doc(body: DocCreate, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    p.require("knowledge:manage")
    doc = svc.create(db, p, org_id=p.org_id, **body.model_dump())
    db.commit()
    return ser.knowledge(doc)


@router.post("/{doc_id}/versions", status_code=status.HTTP_201_CREATED)
def new_version(doc_id: uuid.UUID, body: DocVersion, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    p.require("knowledge:manage")
    doc = svc.new_version(db, p, doc_id, **body.model_dump())
    db.commit()
    return ser.knowledge(doc)
