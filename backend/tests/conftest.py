"""Test setup: a real Postgres database (resolveiq_test), migrated from scratch once per session.

Tests run against the same SQL and the same app as production; only the database
name, auth mode and worker thread differ.
"""
import os

os.environ.update({
    "ENVIRONMENT": "test",
    "DATABASE_URL": os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://postgres:postgres@localhost:5432/resolveiq_test"),
    "AUTH_MODE": "dev",
    "WORKER_ENABLED": "false",
    "AI_PROVIDER": "groq",
    "GROQ_API_KEY": "",          # tests never call a real model: agent runs use ScriptedLLM
    "GROQ_MODEL": "openai/gpt-oss-120b",
    "GROQ_MODEL_HARD": "",
    "GROQ_FALLBACK_MODEL": "",
    "GEMINI_API_KEY": "",
    "GEMINI_MODEL": "gemini-3.8-flash",
    "GEMINI_MODEL_HARD": "",
    "ANTHROPIC_API_KEY": "",
    "RESOLVEIQ_GITHUB_TOKEN": "",
    "GITHUB_REPO": "",
    "RATE_LIMIT_PER_MINUTE": "10000",
    "SANDBOX_MODE": "local",
})

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db import get_engine, psycopg_conninfo, session_scope

DYNAMIC_TABLES = ["audit_events", "ai_feedback", "followups", "notifications", "tickets", "conflicts",
                  "prd_feedback", "prd_decisions", "prd_versions", "prds", "approvals", "patch_proposals",
                  "classifications", "evidence", "tool_executions", "llm_calls", "agent_runs", "agent_state",
                  "messages", "issues", "jobs"]


@pytest.fixture(scope="session", autouse=True)
def _database():
    from scripts.migrate import migrate
    from scripts.seed import main as seed_main
    with psycopg.connect(psycopg_conninfo(), autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    migrate(psycopg_conninfo(), verbose=False)
    seed_main()
    yield
    get_engine().dispose()


@pytest.fixture(autouse=True)
def _clean():
    yield
    with session_scope() as db:
        # audit_events is append-only by trigger; tests may bypass it for cleanup only.
        db.execute(text("ALTER TABLE audit_events DISABLE TRIGGER audit_events_no_update"))
        db.execute(text("DELETE FROM knowledge_documents WHERE metadata->>'seed_file' IS NULL"))
        for table in DYNAMIC_TABLES:  # DELETE, not TRUNCATE CASCADE: that would also wipe the seeded knowledge
            db.execute(text(f"DELETE FROM {table}"))
        db.execute(text("ALTER TABLE audit_events ENABLE TRIGGER audit_events_no_update"))
        db.execute(text("UPDATE knowledge_documents SET status='current' WHERE metadata->>'seed_file' <> 'br-call-001-v1.md'"))
        db.execute(text("UPDATE users SET auth_subject = NULL"))
        db.execute(text("UPDATE organizations SET next_issue_number=1, next_ticket_number=1, "
                        "settings='{\"autonomous_patching\": true, \"github_enabled\": false, \"sample_data\": true}'::jsonb"))
        db.execute(text("""UPDATE memberships m SET role = CASE split_part(u.email,'@',1)
            WHEN 'arjun' THEN 'engineer' WHEN 'meera' THEN 'product_manager' WHEN 'sam' THEN 'admin'
            WHEN 'gina' THEN 'admin' ELSE 'requester' END FROM users u WHERE u.id = m.user_id"""))


@pytest.fixture(scope="session")
def app():
    from app.main import create_app
    return create_app()


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c


class Api:
    """Small helper: client.as_('arjun').get(...) with a valid dev token."""

    def __init__(self, client):
        self.client = client
        self._tokens: dict[str, str] = {}

    def token(self, who: str) -> str:
        if who not in self._tokens:
            r = self.client.post("/api/v1/auth/dev-login", json={"email": f"{who}@demo.resolveiq.dev"})
            assert r.status_code == 200, r.text
            self._tokens[who] = r.json()["access_token"]
        return self._tokens[who]

    def as_(self, who: str):
        headers = {"Authorization": f"Bearer {self.token(who)}"}
        c = self.client

        class _Bound:
            def get(self, url, **kw):
                return c.get(f"/api/v1{url}", headers=headers, **kw)

            def post(self, url, json=None, **kw):
                return c.post(f"/api/v1{url}", headers=headers, json=json, **kw)

            def patch(self, url, json=None, **kw):
                return c.patch(f"/api/v1{url}", headers=headers, json=json, **kw)
        return _Bound()


@pytest.fixture
def api(client):
    return Api(client)


@pytest.fixture
def make_issue(api):
    def _make(who="riya", description="The collection dashboard is showing incorrect numbers.", title=None):
        r = api.as_(who).post("/issues", json={"description": description, "title": title})
        assert r.status_code == 201, r.text
        return r.json()
    return _make


@pytest.fixture
def agent():
    """Swap Claude for a scripted model: agent(step1, step2, ...) -> the ScriptedLLM (inspect .calls)."""
    from app.agent.llm import ScriptedLLM, set_llm_factory
    holder = {}

    def use(*script):
        holder["llm"] = ScriptedLLM(list(script))
        set_llm_factory(lambda settings: holder["llm"])
        return holder["llm"]
    yield use
    set_llm_factory(None)
