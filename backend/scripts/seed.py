"""Seed a demo organisation, users and the knowledge base.

Idempotent: re-running updates nothing that already exists.
Usage: python -m scripts.seed
"""
import subprocess
import sys
import uuid
from datetime import date
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import REPO_ROOT
from app.db import session_scope
from app.embeddings import embed
from app.models import KnowledgeDocument, Membership, Organization, User

KNOWLEDGE_DIR = REPO_ROOT / "sandbox" / "collectionops" / "docs" / "knowledge"
DEMO_DOMAIN = "demo.resolveiq.dev"

ORGS = [
    {"slug": "northwind", "name": "Northwind Collections", "prefix": "NW"},
    {"slug": "globex", "name": "Globex Recovery", "prefix": "GX"},
]

USERS = [
    # email local part, display name, org slug, role
    ("riya", "Riya (Collections team lead)", "northwind", "requester"),
    ("dana", "Dana (Head of Operations)", "northwind", "requester"),
    ("lee", "Lee (Compliance lead)", "northwind", "requester"),
    ("arjun", "Arjun (Engineer)", "northwind", "engineer"),
    ("meera", "Meera (Product manager)", "northwind", "product_manager"),
    ("sam", "Sam (Admin)", "northwind", "admin"),
    ("gina", "Gina (Globex admin)", "globex", "admin"),
]


def demo_user_id(local: str) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"resolveiq-demo:{local}")


def parse_doc(path: Path) -> tuple[dict, str]:
    text = path.read_text()
    if not text.startswith("---"):
        raise ValueError(f"{path.name}: missing front matter")
    _, header, body = text.split("---", 2)
    meta = {}
    for line in header.strip().splitlines():
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip().strip('"')
    return meta, body.strip()


def seed_org(db: Session, spec: dict) -> Organization:
    org = db.scalar(select(Organization).where(Organization.slug == spec["slug"]))
    if org is None:
        org = Organization(slug=spec["slug"], name=spec["name"], issue_prefix=spec["prefix"],
                           settings={"autonomous_patching": True, "github_enabled": False})
        db.add(org)
        db.flush()
    if not (org.settings or {}).get("sample_data"):
        org.settings = {**(org.settings or {}), "sample_data": True}  # shown in the UI as sample data
    return org


def seed_users(db: Session, orgs: dict[str, Organization]) -> None:
    for local, name, org_slug, role in USERS:
        uid = demo_user_id(local)
        if db.get(User, uid) is None:
            db.add(User(id=uid, email=f"{local}@{DEMO_DOMAIN}", display_name=name))
            db.flush()
        if db.get(Membership, (uid, orgs[org_slug].id)) is None:
            db.add(Membership(user_id=uid, org_id=orgs[org_slug].id, role=role))


def seed_knowledge(db: Session, org: Organization) -> int:
    created = 0
    by_key: dict[tuple[str, int], KnowledgeDocument] = {}
    for path in sorted(KNOWLEDGE_DIR.glob("*.md")):
        meta, body = parse_doc(path)
        source = f"{meta['source']} [file: sandbox/collectionops/docs/knowledge/{path.name}]"
        existing = db.scalar(select(KnowledgeDocument).where(KnowledgeDocument.org_id == org.id,
                                                             KnowledgeDocument.source == source))
        if existing is None:
            existing = KnowledgeDocument(
                org_id=org.id, doc_type=meta["doc_type"], title=meta["title"], content=body,
                rule_key=meta.get("rule_key") or None, source=source, version=int(meta.get("version", 1)),
                status=meta.get("status", "current"),
                effective_from=date.fromisoformat(meta["effective_from"]) if meta.get("effective_from") else None,
                reviewed_at=date(2026, 11, 1), embedding=embed(f"{meta['title']}\n{body}"),
                metadata_={"seed_file": path.name})
            db.add(existing)
            db.flush()
            created += 1
        if existing.rule_key:
            by_key[(existing.rule_key, existing.version)] = existing
    # Link superseding versions after all rows exist.
    for (key, version), doc in by_key.items():
        prev = by_key.get((key, version - 1))
        if prev is not None and doc.supersedes_id is None:
            doc.supersedes_id = prev.id
    return created


def ensure_sandbox_data() -> bool:
    """Build the CollectionOps database when it is missing (it is generated, so not in Git).

    The simulation is deterministic for the database. It also rewrites the log, so the committed log is put
    back afterwards: the documented evidence trail stays exactly as described in DEFECTS.md.
    """
    app_dir = Path(__file__).resolve().parents[2] / "sandbox" / "collectionops"
    db_file, log_file = app_dir / "data" / "collectionops.db", app_dir / "logs" / "app.log"
    if db_file.exists():
        return False
    saved = log_file.read_bytes() if log_file.exists() else None
    subprocess.run([sys.executable, "-m", "scripts.simulate"], cwd=app_dir, check=True, capture_output=True)
    if saved is not None:
        log_file.write_bytes(saved)
    return True


def main() -> int:
    if ensure_sandbox_data():
        print("built sandbox/collectionops/data/collectionops.db")
    with session_scope() as db:
        orgs = {spec["slug"]: seed_org(db, spec) for spec in ORGS}
        seed_users(db, orgs)
        n = seed_knowledge(db, orgs["northwind"])
    print(f"seeded orgs={len(ORGS)} users={len(USERS)} new_knowledge_docs={n}")
    from scripts.reembed import reembed
    reembed()  # stored vectors always match the current embedder
    return 0


if __name__ == "__main__":
    sys.exit(main())
