
from app.db import session_scope
from app.models import Issue
from app.services import approvals


def test_requester_sees_only_own_issues(api, make_issue):
    mine = make_issue("riya")
    other = make_issue("dana", description="Customers are not receiving WhatsApp messages.")
    ids = {i["id"] for i in api.as_("riya").get("/issues").json()["items"]}
    assert mine["id"] in ids and other["id"] not in ids
    assert api.as_("riya").get(f"/issues/{other['id']}").status_code == 404
    staff_ids = {i["id"] for i in api.as_("arjun").get("/issues").json()["items"]}
    assert {mine["id"], other["id"]} <= staff_ids


def test_cross_org_access_is_not_possible(api, make_issue):
    issue = make_issue("riya")
    assert api.as_("gina").get(f"/issues/{issue['id']}").status_code == 404
    assert api.as_("gina").get("/issues").json()["items"] == []
    assert api.as_("gina").post(f"/issues/{issue['id']}/messages", json={"content": "hi"}).status_code == 404
    knowledge = api.as_("gina").get("/knowledge").json()["items"]
    assert knowledge == []  # Northwind's documents are invisible to Globex


def test_requester_cannot_override_classification_or_read_audit(api, make_issue):
    issue = make_issue("riya")
    r = api.as_("riya").post(f"/issues/{issue['id']}/classification", json={"label": "bug", "reason": "I say so"})
    assert r.status_code == 403
    assert api.as_("riya").get("/audit").status_code == 403
    assert api.as_("riya").patch("/org/settings", json={"github_enabled": True}).status_code == 403


def _pr_approval(issue_id):
    import uuid
    with session_scope() as db:
        issue = db.get(Issue, issue_id)
        a = approvals.request_approval(db, issue=issue, org_id=issue.org_id, kind="create_pull_request",
                                       subject_type="patch_proposal", subject_id=uuid.uuid4(),
                                       summary="Open PR for fix", requested_by_type="agent")
        return str(a.id)


def test_only_engineers_and_admins_can_approve_pull_requests(api, make_issue):
    issue = make_issue("riya")
    approval_id = _pr_approval(issue["id"])
    for who in ("riya", "meera"):
        r = api.as_(who).post(f"/approvals/{approval_id}/decision", json={"approve": True})
        assert r.status_code == 403, who
    # denied attempts are audited
    events = api.as_("sam").get("/audit", params={"action": "approval.decision_denied"}).json()["items"]
    assert len(events) == 2
    r = api.as_("arjun").post(f"/approvals/{approval_id}/decision", json={"approve": False, "note": "not yet"})
    assert r.status_code == 200 and r.json()["status"] == "rejected"
    # decided approvals cannot be decided again
    assert api.as_("sam").post(f"/approvals/{approval_id}/decision", json={"approve": True}).status_code == 422


def test_approval_requests_are_idempotent(make_issue):
    import uuid
    issue = make_issue("riya")
    subject = uuid.uuid4()
    with session_scope() as db:
        i = db.get(Issue, issue["id"])
        a1 = approvals.request_approval(db, issue=i, org_id=i.org_id, kind="create_pull_request",
                                        subject_type="patch_proposal", subject_id=subject, summary="x",
                                        requested_by_type="agent")
        a2 = approvals.request_approval(db, issue=i, org_id=i.org_id, kind="create_pull_request",
                                        subject_type="patch_proposal", subject_id=subject, summary="x",
                                        requested_by_type="agent")
        assert a1.id == a2.id


def test_admin_manages_roles_but_keeps_one_admin(api):
    members = api.as_("sam").get("/org/members").json()["items"]
    riya = next(m for m in members if m["email"].startswith("riya"))
    sam = next(m for m in members if m["email"].startswith("sam"))
    r = api.as_("sam").patch(f"/org/members/{riya['id']}", json={"role": "engineer"})
    assert r.status_code == 200
    assert api.as_("riya").get("/me").json()["role"] == "engineer"  # takes effect immediately (role in DB)
    r = api.as_("sam").patch(f"/org/members/{sam['id']}", json={"role": "requester"})
    assert r.status_code == 422
    assert api.as_("arjun").patch(f"/org/members/{riya['id']}", json={"role": "admin"}).status_code == 403
