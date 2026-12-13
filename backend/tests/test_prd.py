"""PRD lifecycle: drafting, feedback, revision, agreed-decision protection, conflicts, sign-off, tickets."""
import copy
import uuid

from sqlalchemy import func, select

from app.agent.scripted import classification, final, prd_reply, sample_prd
from app.db import session_scope
from app.jobs.worker import run_pending
from app.models import (
    AuditEvent,
    Conflict,
    Followup,
    Issue,
    Job,
    LlmCall,
    Message,
    Prd,
    PrdDecision,
    PrdFeedback,
    PrdVersion,
    Ticket,
)


def drain():
    run_pending(max_jobs=20)


def prd_row():
    with session_scope() as db:
        prd = db.scalar(select(Prd))
        db.expunge(prd)
        return prd


def drafted(agent, make_issue, content=None):
    """An enhancement request the agent understood well enough to draft, with PRD v1 written."""
    agent(final(message_to_user="I understand the problem; I'll draft a proposal.",
                classification=classification("enhancement", "Improves agent productivity reporting"),
                next_action="draft_prd", decision_summary="Problem, users and metric are clear."),
          prd_reply(content))
    issue = make_issue("dana", "We need AI to improve agent productivity.")
    drain()
    return issue


def approve_current(api):
    prd = prd_row()
    r = api.as_("meera").post(f"/prds/{prd.id}/submit")
    assert r.status_code == 200, r.text
    r = api.as_("meera").post(f"/approvals/{r.json()['id']}/decision", json={"approve": True})
    assert r.status_code == 200, r.text
    return prd_row()


def test_agent_drafts_prd_once_even_if_job_reruns(agent, make_issue, api):
    issue = drafted(agent, make_issue)
    prd = prd_row()
    assert prd.current_version == 1 and prd.status == "draft"
    with session_scope() as db:
        assert db.get(Issue, uuid.UUID(issue["id"])).status == "prd_in_review"
        assert db.scalar(select(LlmCall).where(LlmCall.purpose == "prd_draft")) is not None
        msg = db.scalar(select(Message).where(Message.metadata_["event"].astext == "prd_version"))
        assert msg.author_type == "agent" and msg.metadata_["version"] == 1
        job = db.scalar(select(Job).where(Job.kind == "prd_draft"))
        payload = dict(job.payload)
    from app.agent.prd import draft_job
    agent()  # an empty script: any model call would fail the test
    draft_job(payload, None)
    assert prd_row().current_version == 1

    body = api.as_("dana").get(f"/prds/{prd.id}").json()
    assert body["version"]["content"]["functional_requirements"][0]["key"] == "FR-1"
    assert api.as_("riya").get(f"/prds/{prd.id}").status_code == 404  # another requester's issue


def test_feedback_drives_a_revision(agent, make_issue, api):
    drafted(agent, make_issue)
    prd = prd_row()
    r = api.as_("dana").post(f"/prds/{prd.id}/feedback", json={"body": "30 days is too short; use 45.",
                                                               "requirement_key": "FR-1"})
    assert r.status_code == 201
    fb_id = r.json()["id"]
    assert api.as_("dana").post(f"/prds/{prd.id}/feedback", json={"body": "x y", "requirement_key": "FR-9"}).status_code == 422
    assert api.as_("dana").post(f"/prds/{prd.id}/revise", json={}).status_code == 403

    v2 = sample_prd()
    v2["functional_requirements"][0]["statement"] = "Show contact rate per agent for their first 45 days"
    llm = agent(prd_reply(v2, change_summary="FR-1 extended to 45 days per Dana's feedback",
                          feedback_resolutions=[{"feedback_id": fb_id, "status": "incorporated", "note": "done"}]))
    assert api.as_("meera").post(f"/prds/{prd.id}/revise", json={"note": "Address feedback"}).status_code == 202
    assert api.as_("meera").post(f"/prds/{prd.id}/revise", json={}).status_code == 202  # same version: one job
    drain()
    assert len(llm.calls) == 1
    briefing = llm.calls[0]["messages"][0]["content"]
    assert f"feedback_id={fb_id}" in briefing and "Dana" in briefing and "Address feedback" in briefing
    assert prd_row().current_version == 2
    with session_scope() as db:
        assert db.get(PrdFeedback, uuid.UUID(fb_id)).status == "incorporated"
    diff = api.as_("meera").get(f"/prds/{prd.id}/compare", params={"from_version": 1, "to_version": 2}).json()["diff"]
    assert diff["keyed"]["functional_requirements"][0]["key"] == "FR-1"
    assert diff["keyed"]["functional_requirements"][0]["change"] == "changed"


def test_only_pm_or_admin_can_sign_off_and_tickets_follow_the_approved_version(agent, make_issue, api):
    issue = drafted(agent, make_issue)
    prd = prd_row()
    assert api.as_("arjun").post(f"/prds/{prd.id}/submit").status_code == 403
    approval_id = api.as_("meera").post(f"/prds/{prd.id}/submit").json()["id"]
    for who in ("dana", "arjun"):
        assert api.as_(who).post(f"/approvals/{approval_id}/decision", json={"approve": True}).status_code == 403
    assert api.as_("sam").post(f"/approvals/{approval_id}/decision", json={"approve": True}).status_code == 200
    prd = prd_row()
    assert prd.status == "approved" and prd.approved_version == 1
    with session_scope() as db:
        keys = set(db.scalars(select(PrdDecision.requirement_key).where(PrdDecision.status == "agreed")))
        assert keys == {"FR-1", "FR-2", "NFR-1", "AC-1", "AC-2"}
        tickets = db.scalars(select(Ticket).order_by(Ticket.key)).all()
        assert [(t.key, t.prd_version) for t in tickets] == [("NW-T1", 1), ("NW-T2", 1)]
        assert tickets[0].requirement_keys == ["FR-1", "AC-1"] and "NFR-1" in tickets[0].description
        assert db.get(Issue, uuid.UUID(issue["id"])).status == "planned"
        denied = db.scalars(select(AuditEvent).where(AuditEvent.action == "approval.decision_denied")).all()
        assert len(denied) == 2


def test_agreed_requirements_cannot_be_silently_changed(agent, make_issue, api):
    drafted(agent, make_issue)
    approve_current(api)
    prd = prd_row()
    proposal = sample_prd()
    proposal["functional_requirements"] = [
        {"key": "FR-1", "statement": "Show contact rate for the first 7 days only", "priority": "must",
         "rationale": "Simpler"}]  # FR-1 changed, FR-2 removed
    agent(prd_reply(proposal, change_summary="Simplified"))
    api.as_("meera").post(f"/prds/{prd.id}/revise", json={})
    drain()
    body = api.as_("meera").get(f"/prds/{prd.id}").json()
    frs = {f["key"]: f["statement"] for f in body["version"]["content"]["functional_requirements"]}
    assert frs == {"FR-1": "Show contact rate per agent for their first 30 days",
                   "FR-2": "Flag agents below 25% contact rate for 3 consecutive days"}
    conflicts = {c["requirement_key"]: c for c in body["conflicts"]}
    assert set(conflicts) == {"FR-1", "FR-2"} and all(c["detected_by"] == "guard" for c in conflicts.values())
    positions = [p["position"] for p in conflicts["FR-1"]["positions"]]
    assert positions == ["Show contact rate per agent for their first 30 days",
                         "Show contact rate for the first 7 days only"]
    assert body["prd"]["approved_version"] == 1 and body["prd"]["status"] == "draft"

    # Sign-off is blocked while conflicts are open, and only a PM/admin can resolve them.
    assert api.as_("meera").post(f"/prds/{prd.id}/submit").status_code == 422
    cid = conflicts["FR-1"]["id"]
    assert api.as_("dana").post(f"/conflicts/{cid}/resolve", json={"resolution": "x y z"}).status_code == 403
    r = api.as_("meera").post(f"/conflicts/{cid}/resolve", json={
        "resolution": "Ops confirmed a 14-day window is enough", "chosen_statement": "Show contact rate per agent "
                                                                                    "for their first 14 days"})
    assert r.status_code == 200, r.text
    api.as_("meera").post(f"/conflicts/{conflicts['FR-2']['id']}/resolve",
                          json={"resolution": "Keep the agreed alert"})
    with session_scope() as db:
        fr1 = db.scalars(select(PrdDecision).where(PrdDecision.requirement_key == "FR-1")
                         .order_by(PrdDecision.created_at)).all()
        assert [(d.status, d.source) for d in fr1] == [("superseded", "prd_approval"), ("agreed", "conflict_resolution")]
        latest = db.scalar(select(PrdVersion).order_by(PrdVersion.version.desc()).limit(1))
        assert latest.version == 3 and latest.created_by_type == "user"
        assert latest.content["functional_requirements"][0]["statement"].endswith("first 14 days")
        assert db.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.action == "conflict.resolved")) == 2
    assert api.as_("meera").post(f"/prds/{prd.id}/submit").status_code == 200


def test_model_reported_conflicts_are_recorded_not_resolved(agent, make_issue, api):
    drafted(agent, make_issue)
    prd = prd_row()
    api.as_("dana").post(f"/prds/{prd.id}/feedback", json={"body": "Alert after 2 days", "requirement_key": "FR-2"})
    api.as_("lee").post(f"/prds/{prd.id}/feedback", json={"body": "No automated flags on individuals",
                                                          "requirement_key": "FR-2"})
    agent(prd_reply(change_summary="No change to FR-2 pending a decision", conflicts=[{
        "requirement_key": "FR-2", "description": "Ops wants earlier alerts; Compliance objects to flags",
        "positions": [{"source": "Feedback from Dana", "stakeholder": "Dana", "position": "Alert after 2 days"},
                      {"source": "Feedback from Lee", "stakeholder": "Lee", "position": "No automated flags"}]}]))
    api.as_("meera").post(f"/prds/{prd.id}/revise", json={})
    drain()
    with session_scope() as db:
        c = db.scalar(select(Conflict))
        assert c.detected_by == "agent" and c.status == "open" and len(c.positions) == 2


def test_stale_version_cannot_be_signed_off(agent, make_issue, api):
    drafted(agent, make_issue)
    prd = prd_row()
    approval_id = api.as_("meera").post(f"/prds/{prd.id}/submit").json()["id"]
    agent(prd_reply(change_summary="Small wording change"))
    api.as_("meera").post(f"/prds/{prd.id}/revise", json={})
    drain()
    r = api.as_("meera").post(f"/approvals/{approval_id}/decision", json={"approve": True})
    assert r.status_code == 422
    with session_scope() as db:
        assert db.scalar(select(Prd)).approved_version is None
        assert db.scalar(select(func.count()).select_from(Ticket)) == 0


def test_tickets_progress_blockers_and_resolution(agent, make_issue, api):
    issue = drafted(agent, make_issue)
    approve_current(api)
    tickets = api.as_("arjun").get("/tickets", params={"issue_id": issue["id"]}).json()["items"]
    assert api.as_("dana").get("/tickets").status_code == 403
    with session_scope() as db:
        db.get(Ticket, uuid.UUID(tickets[1]["id"])).depends_on = [tickets[0]["key"]]
    t1, t2 = tickets[0]["id"], tickets[1]["id"]
    assert api.as_("arjun").patch(f"/tickets/{t2}", json={"status": "in_progress"}).status_code == 422  # dependency
    api.as_("arjun").patch(f"/tickets/{t1}", json={"status": "blocked"})
    ws = api.as_("arjun").get(f"/issues/{issue['id']}/workspace").json()
    kinds = {b["kind"] for b in ws["blockers"]}
    assert {"blocked_ticket", "dependency"} <= kinds
    with session_scope() as db:
        assert db.scalar(select(Followup).where(Followup.kind == "blocked_ticket")).status == "scheduled"
    api.as_("arjun").patch(f"/tickets/{t1}", json={"status": "in_progress"})
    with session_scope() as db:
        assert db.scalar(select(Followup).where(Followup.kind == "blocked_ticket")).status == "cancelled"
        assert db.get(Issue, uuid.UUID(issue["id"])).status == "in_progress"
    api.as_("arjun").patch(f"/tickets/{t1}", json={"status": "done"})
    api.as_("arjun").patch(f"/tickets/{t2}", json={"status": "done"})
    with session_scope() as db:
        assert db.get(Issue, uuid.UUID(issue["id"])).status == "resolved"
        assert db.scalar(select(Followup).where(Followup.kind == "validation_request")) is not None


def test_prd_generation_failure_is_visible(agent, make_issue):
    from app.agent.llm import LLMError
    agent(final(message_to_user="Drafting.", classification=classification("new_feature"), next_action="draft_prd",
                decision_summary="clear"), LLMError("Groq API error 503: Service unavailable"))
    issue = make_issue("dana", "We need a new export")
    drain()
    with session_scope() as db:
        assert db.scalar(select(Prd)) is None
        msg = db.scalar(select(Message).where(Message.metadata_["event"].astext == "prd_failed"))
        assert "503" in msg.content and str(msg.issue_id) == issue["id"]


def test_sample_prd_is_not_mutated_between_tests():
    a = sample_prd()
    b = copy.deepcopy(a)
    a["functional_requirements"][0]["statement"] = "changed"
    assert sample_prd() == b


def test_overview_metrics_reflect_real_rows(agent, make_issue, api):
    drafted(agent, make_issue)
    approve_current(api)
    assert api.as_("dana").get("/metrics/overview").status_code == 403
    o = api.as_("meera").get("/metrics/overview").json()
    assert {r["status"]: r["count"] for r in o["prds_by_status"]} == {"approved": 1}
    assert {r["status"]: r["count"] for r in o["tickets_by_status"]} == {"todo": 2}
    assert o["blocked_tickets"] == 0 and o["open_conflicts"] == 0 and o["agent"]["runs"] == 1
