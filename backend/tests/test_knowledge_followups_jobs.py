from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from app.db import session_scope
from app.jobs import worker
from app.models import Followup, Issue, Job, KnowledgeDocument, Notification
from app.services import followups, jobs, knowledge


def test_knowledge_versioning_keeps_history(api):
    docs = api.as_("arjun").get("/knowledge", params={"doc_type": "business_rule"}).json()["items"]
    current = next(d for d in docs if d["rule_key"] == "BR-CALL-001" and d["status"] == "current")
    assert current["version"] == 2 and current["supersedes_id"]
    r = api.as_("arjun").post(f"/knowledge/{current['id']}/versions",
                              json={"content": "Calls allowed 09:00-20:00 customer local time.", "source": "CP-2026-11"})
    assert r.status_code == 201 and r.json()["version"] == 3
    detail = api.as_("arjun").get(f"/knowledge/{r.json()['id']}").json()
    assert [h["version"] for h in detail["history"]] == [2, 1]
    assert api.as_("arjun").get(f"/knowledge/{current['id']}").json()["superseded_by"] == r.json()["id"]
    # superseding a superseded version is refused
    assert api.as_("arjun").post(f"/knowledge/{current['id']}/versions",
                                 json={"content": "x" * 20, "source": "y"}).status_code == 422
    assert api.as_("riya").post("/knowledge", json={"doc_type": "runbook", "title": "abc", "content": "x" * 20,
                                                    "source": "me"}).status_code == 403


def test_search_prefers_relevant_current_documents(api):
    items = api.as_("riya").get("/knowledge/search", params={"q": "calling window after 7 PM customers"}).json()["items"]
    assert items[0]["rule_key"] == "BR-CALL-001"
    statuses = {i["status"] for i in items if i["rule_key"] == "BR-CALL-001"}
    assert "superseded" in statuses  # search API shows both, labelled; agent retrieval filters (tested later)


def test_conflicting_current_rules_are_flagged():
    with session_scope() as db:
        org_id = db.scalar(select(KnowledgeDocument.org_id).limit(1))
        dup = knowledge.create(db, None, org_id=org_id, doc_type="business_rule", title="Calling window (ops wiki)",
                               content="Calls allowed until 21:00.", source="ops wiki", rule_key="BR-CALL-001")
        docs = db.scalars(select(KnowledgeDocument).where(KnowledgeDocument.rule_key == "BR-CALL-001")).all()
        warnings = knowledge.conflicting_current_rules(docs)
        assert warnings and warnings[0]["rule_key"] == "BR-CALL-001"
        assert str(dup.id) in {d["id"] for d in warnings[0]["documents"]}


def test_followups_are_idempotent_and_sent_once(make_issue):
    issue = make_issue("riya")
    with session_scope() as db:
        i = db.get(Issue, issue["id"])
        followups.schedule(db, i, "awaiting_info", "Still need the date", target_user_id=i.requester_id,
                           delay=timedelta(seconds=-1))
        followups.schedule(db, i, "awaiting_info", "Still need the date", target_user_id=i.requester_id,
                           delay=timedelta(seconds=-1))
    with session_scope() as db:
        assert len(db.scalars(select(Followup)).all()) == 1
    assert worker.run_pending(max_jobs=0)["followups_sent"] == 1
    assert worker.run_pending(max_jobs=0)["followups_sent"] == 0
    with session_scope() as db:
        assert db.scalar(select(Notification).where(Notification.kind == "followup:awaiting_info")) is not None


def test_job_enqueue_is_idempotent_and_failures_are_retried_then_dead():
    calls = []

    @worker.handler("test_flaky")
    def flaky(payload, job):
        calls.append(job.attempts)
        raise RuntimeError("boom")

    with session_scope() as db:
        jobs.enqueue(db, kind="test_flaky", payload={}, idempotency_key="k1", max_attempts=2)
        jobs.enqueue(db, kind="test_flaky", payload={}, idempotency_key="k1", max_attempts=2)
    worker.run_pending(max_jobs=1)
    with session_scope() as db:
        job = db.scalar(select(Job).where(Job.idempotency_key == "k1"))
        assert job.status == "queued" and job.attempts == 1 and "boom" in job.last_error
        job.run_at = datetime.now(UTC) - timedelta(seconds=1)
    worker.run_pending(max_jobs=1)
    with session_scope() as db:
        job = db.scalar(select(Job).where(Job.idempotency_key == "k1"))
        assert job.status == "dead" and job.attempts == 2
    assert calls == [1, 2]


def test_abandoned_running_job_is_reclaimed_after_lease_expiry():
    done = []

    @worker.handler("test_ok")
    def ok(payload, job):
        done.append(payload["n"])

    with session_scope() as db:
        jobs.enqueue(db, kind="test_ok", payload={"n": 1}, idempotency_key="lease-test")
        db.flush()
        # simulate a worker that claimed it and then died
        db.execute(update(Job).where(Job.idempotency_key == "lease-test").values(
            status="running", attempts=1, locked_by="dead-worker", locked_until=datetime.now(UTC) - timedelta(seconds=5)))
    worker.run_pending(max_jobs=1)
    assert done == [1]
    with session_scope() as db:
        assert db.scalar(select(Job.status).where(Job.idempotency_key == "lease-test")) == "succeeded"
