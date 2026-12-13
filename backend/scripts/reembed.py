"""Recompute stored embeddings with the current embedder. Idempotent; run after changing app/embeddings.py.

    python -m scripts.reembed        (seed runs this too)
"""
from sqlalchemy import select

from app.db import session_scope
from app.embeddings import embed
from app.models import Issue, KnowledgeDocument


def reembed() -> dict:
    counts = {"knowledge": 0, "issues": 0}
    with session_scope() as db:
        for doc in db.scalars(select(KnowledgeDocument)):
            doc.embedding = embed(f"{doc.title}\n{doc.content}")
            counts["knowledge"] += 1
        for issue in db.scalars(select(Issue)):
            issue.embedding = embed(f"{issue.title or ''}\n{issue.description}")
            counts["issues"] += 1
    return counts


if __name__ == "__main__":
    print("re-embedded", reembed())
