from sqlalchemy import select, text

from app.db import session_scope
from app.models import AgentRun, AgentState, Job, KnowledgeDocument, Message


def test_create_issue_initialises_memory_audit_and_agent_run(api, make_issue):
    issue = make_issue("riya", description="Collection numbers are not matching between dashboard and finance.")
    assert issue["key"] == "NW-1" and issue["status"] == "open" and issue["agent_status"] == "queued"
    with session_scope() as db:
        assert db.get(AgentState, issue["id"]).state["facts"] == []
        assert db.scalar(select(Message).where(Message.issue_id == issue["id"])).author_type == "user"
        run = db.scalar(select(AgentRun).where(AgentRun.issue_id == issue["id"]))
        assert run.trigger == "issue_created" and run.status == "queued"
        assert db.scalar(select(Job).where(Job.idempotency_key == f"agent_run:{run.id}")) is not None
    events = api.as_("sam").get("/audit", params={"issue_id": issue["id"]}).json()["items"]
    assert [e["action"] for e in events] == ["issue.created"]
    assert make_issue("dana")["key"] == "NW-2"


def test_messages_reuse_a_queued_run_instead_of_stacking(api, make_issue):
    issue = make_issue("riya")
    for text_ in ("It's the total collected for yesterday", "Finance says it is too high"):
        r = api.as_("riya").post(f"/issues/{issue['id']}/messages", json={"content": text_})
        assert r.status_code == 202
    with session_scope() as db:
        runs = db.scalars(select(AgentRun).where(AgentRun.issue_id == issue["id"])).all()
        assert len(runs) == 1
    msgs = api.as_("riya").get(f"/issues/{issue['id']}/messages").json()["items"]
    assert len(msgs) == 3


def test_validation_errors_use_the_error_envelope(api):
    r = api.as_("riya").post("/issues", json={"description": ""})
    body = r.json()
    assert r.status_code == 422 and body["error"]["code"] == "validation_error"
    assert body["error"]["request_id"] and body["error"]["details"]["errors"]


def test_resolution_validation_closes_and_remembers(api, make_issue):
    issue = make_issue("riya")
    assert api.as_("arjun").patch(f"/issues/{issue['id']}", json={"status": "resolved"}).status_code == 200
    notes = api.as_("riya").get("/notifications").json()["items"]
    assert any(n["kind"] == "validation_request" for n in notes)
    # only the requester may validate
    assert api.as_("arjun").post(f"/issues/{issue['id']}/validate", json={"resolved": True}).status_code == 403
    r = api.as_("riya").post(f"/issues/{issue['id']}/validate", json={"resolved": True, "comment": "Numbers match"})
    assert r.json()["status"] == "closed"
    with session_scope() as db:
        doc = db.scalar(select(KnowledgeDocument).where(KnowledgeDocument.issue_id == issue["id"]))
        assert doc.doc_type == "resolved_issue" and doc.embedding is not None


def test_unsuccessful_resolution_reopens_and_restarts_agent(api, make_issue):
    issue = make_issue("riya")
    api.as_("arjun").patch(f"/issues/{issue['id']}", json={"status": "resolved"})
    r = api.as_("riya").post(f"/issues/{issue['id']}/validate",
                             json={"resolved": False, "comment": "Still off by the reversed payments"})
    body = r.json()
    assert body["status"] == "open" and body["reopen_count"] == 1
    with session_scope() as db:
        triggers = [r.trigger for r in db.scalars(select(AgentRun).where(AgentRun.issue_id == issue["id"]))]
    assert "reopen" in triggers or len(triggers) == 1  # coalesced into the queued run if still queued
    actions = [e["action"] for e in api.as_("sam").get("/audit", params={"issue_id": issue["id"]}).json()["items"]]
    assert "issue.reopened" in actions


def test_invalid_transitions_are_rejected(api, make_issue):
    issue = make_issue("riya")
    assert api.as_("riya").post(f"/issues/{issue['id']}/validate", json={"resolved": True}).status_code == 422
    assert api.as_("riya").post(f"/issues/{issue['id']}/reopen", json={"reason": "why not"}).status_code == 422
    r = api.as_("arjun").patch(f"/issues/{issue['id']}", json={"status": "awaiting_approval"})
    assert r.status_code == 422  # workflow-only status
    api.as_("arjun").patch(f"/issues/{issue['id']}", json={"status": "closed"})
    r = api.as_("riya").post(f"/issues/{issue['id']}/messages", json={"content": "hello?"})
    assert r.status_code == 422


def test_human_classification_override_is_recorded_everywhere(api, make_issue):
    issue = make_issue("riya", description="Agents cannot call customers after 7 PM, please fix")
    r = api.as_("arjun").post(f"/issues/{issue['id']}/classification",
                              json={"label": "configuration", "reason": "Calling window is policy BR-CALL-001"})
    assert r.status_code == 200 and r.json()["source"] == "human"
    ws = api.as_("arjun").get(f"/issues/{issue['id']}/workspace").json()
    assert ws["issue"]["classification"] == "configuration"
    assert ws["classifications"][-1]["confidence_calibrated"] is False
    # a second, different correction becomes knowledge for future decisions
    api.as_("meera").post(f"/issues/{issue['id']}/classification",
                          json={"label": "enhancement", "reason": "Business wants an exception workflow"})
    with session_scope() as db:
        docs = db.scalars(select(KnowledgeDocument).where(KnowledgeDocument.doc_type == "decision_feedback")).all()
        assert len(docs) == 1 and "enhancement" in docs[0].content


def test_audit_log_is_append_only(make_issue):
    make_issue("riya")
    import pytest
    from sqlalchemy.exc import DBAPIError
    with pytest.raises(DBAPIError):
        with session_scope() as db:
            db.execute(text("UPDATE audit_events SET action='tampered'"))
    with pytest.raises(DBAPIError):
        with session_scope() as db:
            db.execute(text("DELETE FROM audit_events"))


def test_workspace_and_timeline_shapes(api, make_issue):
    issue = make_issue("riya")
    ws = api.as_("riya").get(f"/issues/{issue['id']}/workspace").json()
    assert set(ws) >= {"issue", "case_file", "messages", "classifications", "evidence", "tool_executions",
                       "patches", "approvals", "runs", "followups", "prd"}
    tl = api.as_("riya").get(f"/issues/{issue['id']}/timeline").json()["items"]
    assert {e["type"] for e in tl} >= {"message", "audit"}
