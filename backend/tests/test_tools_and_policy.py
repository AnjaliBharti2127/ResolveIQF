"""Every tool against the real sandbox, through the same executor and policy gate the agent uses."""
import json
import uuid

import httpx
import pytest
from sqlalchemy import select

from app.agent import executor, policy
from app.config import get_settings
from app.models import Approval, Evidence, Issue, Membership, Organization, PatchProposal, ToolExecution, User
from app.services import approvals
from app.tools.registry import ToolContext
from tests.fixtures.reference_fixes import CORRECT_FIX, CORRECT_FIX_COUNT, NAIVE_FIX, REGRESSION_TEST


@pytest.fixture
def ctx_factory(make_issue):
    issue_json = make_issue("riya")
    sessions = []

    def make(role="requester", actor_type="agent", org_settings=None, settings=None):
        from app.db import _session_factory
        db = _session_factory()()
        sessions.append(db)
        issue = db.get(Issue, uuid.UUID(issue_json["id"]))
        org = db.get(Organization, issue.org_id)
        return ToolContext(db=db, settings=settings or get_settings(), org_id=issue.org_id,
                           org_settings={**{"autonomous_patching": True, "github_enabled": False}, **(org.settings or {}),
                                         **(org_settings or {})},
                           issue=issue, run_id=None, actor_type=actor_type, actor_id=issue.requester_id,
                           actor_role=role)
    yield make
    for s in sessions:
        s.rollback()
        s.close()


def call(ctx, name, args, budget=None):
    out = executor.execute(ctx, name, args, budget or policy.Budget(max_tool_calls=20))
    ctx.db.commit()
    return out, json.loads(out.content)


# ------------------------------------------------------------------ read tools
def test_log_search_finds_reconciliation_mismatches(ctx_factory):
    ctx = ctx_factory()
    out, body = call(ctx, "search_application_logs", {"event": "reconciliation_mismatch"})
    assert out.status == "succeeded" and out.evidence_ref == "E1"
    assert body["result"]["total_matches"] == 5
    line = body["result"]["lines"][0]
    assert line["dashboard_total_paise"] > line["ledger_total_paise"]


def test_api_inspection_shows_summary_and_by_agent_disagree(ctx_factory):
    ctx = ctx_factory()
    _, s = call(ctx, "inspect_api_response", {"path": "/api/dashboard/summary", "params": [{"name": "date", "value": "2026-12-10"}]})
    _, a = call(ctx, "inspect_api_response", {"path": "/api/dashboard/by-agent", "params": [{"name": "date", "value": "2026-12-10"}]})
    summary_total = s["result"]["body"]["total_collected_paise"]
    agent_total = sum(x["collected_paise"] for x in a["result"]["body"]["agents"])
    assert summary_total > agent_total


def test_api_inspection_rejects_unlisted_paths_and_params(ctx_factory):
    ctx = ctx_factory()
    out, body = call(ctx, "inspect_api_response", {"path": "/api/calls", "params": []})
    assert out.status == "denied" and body["rule"] == "invalid_arguments"
    out, body = call(ctx, "inspect_api_response", {"path": "/api/dashboard/summary", "params": [{"name": "debug", "value": "1"}]})
    assert out.status == "failed" and "not allowed" in body["error"]


def test_readonly_sql_verifies_numbers(ctx_factory):
    ctx = ctx_factory()
    out, body = call(ctx, "query_readonly_database", {
        "sql": "SELECT status, SUM(amount_paise) FROM transactions WHERE business_date='2026-12-10' GROUP BY status",
        "purpose": "totals by status"})
    assert out.status == "succeeded"
    assert {r[0] for r in body["result"]["rows"]} == {"SUCCESS", "REVERSED", "FAILED"}


@pytest.mark.parametrize("sql", [
    "DELETE FROM transactions",
    "UPDATE transactions SET amount_paise = 0",
    "INSERT INTO agents VALUES ('X','x','x',1)",
    "DROP TABLE calls",
    "PRAGMA writable_schema = 1",
    "ATTACH DATABASE '/tmp/x.db' AS x",
    "SELECT 1; DELETE FROM transactions",
    "WITH x AS (SELECT 1) DELETE FROM transactions",
])
def test_readonly_sql_cannot_write(ctx_factory, sql):
    ctx = ctx_factory()
    out, body = call(ctx, "query_readonly_database", {"sql": sql, "purpose": "attack"})
    assert out.status == "failed", body
    _, check = call(ctx, "query_readonly_database", {"sql": "SELECT COUNT(*) FROM transactions", "purpose": "count"})
    assert check["result"]["rows"][0][0] == 140


def test_customer_phone_numbers_are_not_readable(ctx_factory):
    ctx = ctx_factory()
    _, body = call(ctx, "query_readonly_database", {"sql": "SELECT id, phone FROM customers LIMIT 3", "purpose": "pii"})
    assert all(row[1] is None for row in body["result"]["rows"])


def test_source_tools_are_confined_to_the_sandbox(ctx_factory):
    ctx = ctx_factory()
    out, body = call(ctx, "search_source_code", {"pattern": "status != 'FAILED'", "path_prefix": None})
    assert body["result"]["matches"][0]["file"] == "collectionops/services/dashboard.py"
    out, body = call(ctx, "read_source_file", {"path": "collectionops/services/dashboard.py", "start_line": 1, "end_line": 30})
    assert "def summary" in body["result"]["content"]
    for bad in ["../../backend/.env", "/etc/passwd", "DEFECTS.md", "collectionops/../../backend/app/config.py",
                "data/collectionops.db", "logs/app.log"]:
        out, body = call(ctx, "read_source_file", {"path": bad, "start_line": None, "end_line": None})
        assert out.status == "failed", bad
    _, body = call(ctx, "search_source_code", {"pattern": "naive fix", "path_prefix": None})
    assert body["result"]["matches"] == []  # DEFECTS.md is not searchable


def test_business_rules_prefer_current_and_mention_older_versions(ctx_factory):
    ctx = ctx_factory()
    out, body = call(ctx, "retrieve_business_rules", {"query": "calling hours restriction after 7 PM", "include_superseded": False})
    docs = body["result"]["documents"]
    call_rules = [d for d in docs if d["rule_key"] == "BR-CALL-001"]
    assert call_rules and all(d["status"] == "current" for d in call_rules)
    assert call_rules[0]["version"] == 2
    assert {"rule_key": "BR-CALL-001", "version": 1, "superseded": True} in body["result"]["older_versions_exist"]
    ev = ctx.db.scalar(select(Evidence).where(Evidence.issue_id == ctx.issue.id))
    assert ev.kind == "knowledge" and ev.knowledge_id is not None


def test_find_similar_issues(ctx_factory, make_issue):
    other = make_issue("dana", description="Dashboard collection total does not match finance numbers")
    ctx = ctx_factory()
    _, body = call(ctx, "find_similar_issues", {"text": "collection dashboard showing incorrect numbers"})
    assert body["result"]["issues"][0]["issue_id"] == other["id"]
    assert any("RIQ-H1" in h["title"] for h in body["result"]["history"])


# ------------------------------------------------------------------ patch tools
def _propose(ctx, edits, purpose="fix", root_cause="summary() includes REVERSED rows"):
    if not ctx.db.scalar(select(Evidence.id).where(Evidence.issue_id == ctx.issue.id).limit(1)):
        call(ctx, "search_application_logs", {"event": "reconciliation_mismatch"})  # a patch needs evidence (E1)
    return call(ctx, "propose_code_patch", {"purpose": purpose, "root_cause": root_cause,
                                            "evidence_ids": ["E1"], "edits": edits})


def test_patch_must_cite_recorded_evidence(ctx_factory):
    ctx = ctx_factory()
    args = {"purpose": "fix", "root_cause": "x", "evidence_ids": ["E1"], "edits": [CORRECT_FIX]}
    out, body = call(ctx, "propose_code_patch", args)
    assert out.status == "failed" and "investigate first" in body["error"]
    call(ctx, "search_application_logs", {"event": "reconciliation_mismatch"})
    out, body = call(ctx, "propose_code_patch", {**args, "evidence_ids": ["E1", "E7"]})
    assert out.status == "succeeded" and body["result"]["ignored_evidence_ids"] == ["E7"]
    assert "diff" not in body["result"] and body["result"]["files"] == ["collectionops/services/dashboard.py"]
    patch = ctx.db.scalar(select(PatchProposal))
    assert patch.evidence_refs == ["E1"] and patch.diff  # stored for reviewers, not echoed to the model


def test_full_patch_cycle_reproduce_fail_then_fix(ctx_factory):
    ctx = ctx_factory()
    _, repro = _propose(ctx, [REGRESSION_TEST], purpose="reproduction")
    call(ctx, "apply_patch_to_isolated_workspace", {"patch_id": repro["result"]["patch_id"]})
    _, r = call(ctx, "run_test_suite", {"patch_id": repro["result"]["patch_id"], "selection": None})
    assert r["result"]["passed"] is False and "reproduced" in r["result"]["interpretation"]

    _, naive = _propose(ctx, [REGRESSION_TEST, NAIVE_FIX])
    call(ctx, "apply_patch_to_isolated_workspace", {"patch_id": naive["result"]["patch_id"]})
    _, r = call(ctx, "run_test_suite", {"patch_id": naive["result"]["patch_id"], "selection": None})
    assert r["result"]["passed"] is False
    assert r["result"]["failures"][0]["test"].endswith("test_reversed_amount_reported_separately")

    _, good = _propose(ctx, [REGRESSION_TEST, CORRECT_FIX, CORRECT_FIX_COUNT])
    call(ctx, "apply_patch_to_isolated_workspace", {"patch_id": good["result"]["patch_id"]})
    out, r = call(ctx, "run_test_suite", {"patch_id": good["result"]["patch_id"], "selection": None})
    assert r["result"]["passed"] is True and out.evidence_ref
    statuses = [p.status for p in ctx.db.scalars(select(PatchProposal).order_by(PatchProposal.attempt))]
    assert statuses == ["tests_failed", "tests_failed", "tests_passed"]


def test_fix_attempt_budget_forces_escalation(ctx_factory):
    ctx = ctx_factory()
    for i in range(get_settings().agent_max_patch_attempts):
        out, _ = _propose(ctx, [NAIVE_FIX], root_cause=f"hypothesis {i}")
        assert out.status == "succeeded"
    out, body = _propose(ctx, [CORRECT_FIX])
    assert out.status == "denied" and body["rule"] == "budget" and "Escalate" in body["reason"]
    # reproduction patches do not consume the fix budget
    out, _ = _propose(ctx, [REGRESSION_TEST], purpose="reproduction")
    assert out.status == "succeeded"


def test_patches_to_existing_tests_or_config_are_rejected(ctx_factory):
    ctx = ctx_factory()
    out, body = _propose(ctx, [{"path": "tests/test_dashboard.py", "find": "assert expected > 0", "replace": "pass"}])
    assert out.status == "failed" and "read-only" in body["error"]
    out, body = _propose(ctx, [{"path": "collectionops/config/calling_rules.json", "find": "19:00", "replace": "21:00"}])
    assert out.status == "failed"


def test_sandbox_execution_disabled_is_explicit(ctx_factory):
    settings = get_settings().model_copy(update={"sandbox_mode": "disabled"})
    ctx = ctx_factory(settings=settings)
    _, p = _propose(ctx, [NAIVE_FIX])
    out, body = call(ctx, "apply_patch_to_isolated_workspace", {"patch_id": p["result"]["patch_id"]})
    assert out.status == "denied" and body["rule"] == "capability"


def test_autonomous_patching_can_be_switched_off(ctx_factory):
    ctx = ctx_factory(org_settings={"autonomous_patching": False})
    out, body = _propose(ctx, [NAIVE_FIX])
    assert out.status == "denied" and body["rule"] == "capability"


def test_system_triggered_runs_cannot_execute_code(ctx_factory):
    ctx = ctx_factory(role=None)
    out, body = call(ctx, "run_test_suite", {"patch_id": None, "selection": None})
    assert out.status == "denied" and body["rule"] == "delegation"


# ------------------------------------------------------------------ gate generics
def test_unknown_tool_and_bad_arguments_are_denied_and_recorded(ctx_factory):
    ctx = ctx_factory()
    out, body = call(ctx, "delete_production_database", {})
    assert out.status == "denied" and body["rule"] == "unknown_tool"
    out, body = call(ctx, "read_source_file", {"file": "x"})
    assert out.status == "denied" and body["rule"] == "invalid_arguments"
    rows = ctx.db.scalars(select(ToolExecution).where(ToolExecution.status == "denied")).all()
    assert len(rows) == 2


def test_loop_guard_and_tool_budget(ctx_factory):
    ctx = ctx_factory()
    args = {"event": "call_blocked"}
    assert call(ctx, "search_application_logs", args)[0].status == "succeeded"
    out, body = call(ctx, "search_application_logs", args)
    assert out.status == "denied" and body["rule"] == "loop_guard"
    budget = policy.Budget(max_tool_calls=1, tool_calls=1)
    out, body = call(ctx, "search_application_logs", {"event": "summary_served"}, budget)
    assert body["rule"] == "budget"


def test_tool_crash_is_recorded_and_reported_safely(ctx_factory, monkeypatch):
    from app.tools import registry
    spec = registry.REGISTRY["search_application_logs"]

    def boom(ctx, args):
        raise RuntimeError("disk on fire")
    monkeypatch.setitem(registry.REGISTRY, "search_application_logs", spec.__class__(**{**spec.__dict__, "handler": boom}))
    ctx = ctx_factory()
    out, body = call(ctx, "search_application_logs", {"event": "x"})
    assert out.status == "failed" and "Internal tool error (RuntimeError)" in body["error"]
    assert "disk on fire" not in body["error"]


# ------------------------------------------------------------------ approvals + PR
GROUNDED_ROOT_CAUSE = ("The dashboard summary adds REVERSED transactions to total collected, so the total "
                       "disagrees with the reconciliation ledger and the SUCCESS-only sum in the database")


def _passing_patch(ctx):
    call(ctx, "search_application_logs", {"event": "reconciliation_mismatch"})                       # E1
    call(ctx, "query_readonly_database", {                                                           # E2
        "sql": "SELECT status, SUM(amount_paise) FROM transactions WHERE business_date='2026-12-10' GROUP BY status",
        "purpose": "totals by status"})
    _, good = call(ctx, "propose_code_patch", {"purpose": "fix", "root_cause": GROUNDED_ROOT_CAUSE,
                                               "evidence_ids": ["E1", "E2"],
                                               "edits": [REGRESSION_TEST, CORRECT_FIX, CORRECT_FIX_COUNT]})
    assert "evidence_check" not in good["result"], good["result"]
    pid = good["result"]["patch_id"]
    call(ctx, "apply_patch_to_isolated_workspace", {"patch_id": pid})
    call(ctx, "run_test_suite", {"patch_id": pid, "selection": None})
    return pid


def test_pull_request_requires_bound_engineer_approval(ctx_factory, monkeypatch):
    ctx = ctx_factory(org_settings={"github_enabled": True})
    pid = _passing_patch(ctx)
    pr_args = {"patch_id": pid, "title": "Exclude reversed payments", "body": "..."}
    out, body = call(ctx, "create_github_pull_request", pr_args)
    assert out.status == "denied" and body["rule"] == "approval_binding"

    _, req = call(ctx, "request_human_approval", {"kind": "create_pull_request", "patch_id": pid, "summary": "Open PR"})
    approval = ctx.db.get(Approval, uuid.UUID(req["result"]["approval_id"]))
    assert approval.required_roles == ["admin", "engineer"]
    # an approval for a DIFFERENT patch does not count
    approval_other = approvals.request_approval(ctx.db, issue=ctx.issue, org_id=ctx.org_id, kind="create_pull_request",
                                                subject_type="patch_proposal", subject_id=uuid.uuid4(), summary="other",
                                                requested_by_type="agent")
    engineer = ctx.db.scalar(select(User).where(User.email.like("arjun@%")))
    approval_other.status, approval_other.decided_by = "approved", engineer.id
    ctx.db.commit()
    out, body = call(ctx, "create_github_pull_request", {**pr_args, "title": "again"})
    assert out.status == "denied"

    # approve the right one, but the approver is later demoted -> still denied
    approval.status, approval.decided_by = "approved", engineer.id
    ctx.db.get(Membership, (engineer.id, ctx.org_id)).role = "requester"
    ctx.db.commit()
    out, body = call(ctx, "create_github_pull_request", {**pr_args, "title": "third"})
    assert out.status == "denied" and "required role" in body["reason"]
    ctx.db.get(Membership, (engineer.id, ctx.org_id)).role = "engineer"
    ctx.db.commit()

    calls = []

    def handler(request: httpx.Request):
        calls.append((request.method, request.url.path))
        if request.url.path.endswith("/git/ref/heads/main"):
            return httpx.Response(200, json={"object": {"sha": "abc"}})
        if request.url.path.endswith("/git/refs"):
            return httpx.Response(201, json={})
        if "/contents/" in request.url.path and request.method == "GET":
            import base64

            from app.tools.sandbox_tools import SANDBOX_ROOT
            rel = request.url.path.split("/contents/sandbox/collectionops/")[1]
            text = (SANDBOX_ROOT / rel).read_text() if (SANDBOX_ROOT / rel).exists() else ""
            if not text:
                return httpx.Response(404, json={})
            return httpx.Response(200, json={"content": base64.b64encode(text.encode()).decode(), "sha": "f1"})
        if "/contents/" in request.url.path:
            return httpx.Response(200, json={})
        if request.url.path.endswith("/pulls"):
            return httpx.Response(201, json={"html_url": "https://github.com/acme/collectionops/pull/7"})
        return httpx.Response(500)

    from app.services import github as gh
    from app.tools import action_tools
    settings = get_settings().model_copy(update={"github_token": "t", "github_repo": "acme/collectionops"})
    ctx.settings = settings
    monkeypatch.setattr(action_tools, "GitHub", lambda s: gh.GitHub(s, transport=httpx.MockTransport(handler)))
    out, body = call(ctx, "create_github_pull_request", {**pr_args, "title": "fourth"})
    # new regression test file does not exist upstream -> GitHub 404 is surfaced, not hidden
    assert out.status == "failed" and "404" in body["error"]
    assert not any(c[1].endswith("/merge") for c in calls)


def test_sandbox_explorer_endpoints(api):
    assert api.as_("riya").get("/sandbox/tree").status_code == 403
    tree = api.as_("arjun").get("/sandbox/tree").json()
    assert "collectionops/services/dashboard.py" in tree["files"]
    assert api.as_("arjun").get("/sandbox/file", params={"path": "../backend/.env"}).status_code == 404
    logs = api.as_("arjun").get("/sandbox/logs", params={"level": "ERROR"}).json()
    assert logs["total"] > 0 and all(x["level"] == "ERROR" for x in logs["items"])
    assert api.as_("arjun").post("/sandbox/query", json={"sql": "DELETE FROM calls"}).status_code == 422
    assert api.as_("meera").post("/sandbox/tests").status_code == 403
    r = api.as_("arjun").post("/sandbox/tests")
    assert r.status_code == 200 and r.json()["passed"] is True


def test_strict_schemas_keep_fields_named_like_keywords():
    from app.agent.prd import PRD_SCHEMA
    from app.tools.registry import REGISTRY, load_all
    load_all()
    pr = REGISTRY["create_github_pull_request"].tool_schema()["input_schema"]
    assert set(pr["properties"]) == {"patch_id", "title", "body"} and set(pr["required"]) == set(pr["properties"])
    assert "title" in PRD_SCHEMA["properties"] and "title" in PRD_SCHEMA["required"]
    assert "title" not in pr["properties"]["title"]  # the keyword is still stripped from the field's schema


def test_cited_evidence_unrelated_to_the_root_cause_is_flagged(ctx_factory):
    from app.agent.grounding import relevance
    ctx = ctx_factory()
    call(ctx, "search_application_logs", {"event": "reconciliation_mismatch"})           # E1
    call(ctx, "retrieve_business_rules", {"query": "calling hours for customers", "include_superseded": False})  # E2
    root_cause = "The dashboard total collected includes reversed payments, so it disagrees with reconciliation"
    _, body = call(ctx, "propose_code_patch", {"purpose": "fix", "root_cause": root_cause,
                                               "evidence_ids": ["E1", "E2"], "edits": [CORRECT_FIX]})
    scores = relevance(ctx.db, ctx.issue.id, root_cause, ["E1", "E2"])
    assert scores["E1"] > 0.15 > scores["E2"]
    assert body["result"]["evidence_check"] == {"irrelevant": ["E2"]}
    _, body = call(ctx, "propose_code_patch", {"purpose": "fix", "root_cause": root_cause,
                                               "evidence_ids": ["E1"], "edits": [CORRECT_FIX]})
    assert "evidence_check" not in body["result"]


def test_pull_request_approval_needs_verified_multi_source_evidence(ctx_factory):
    ctx = ctx_factory(org_settings={"github_enabled": True})
    call(ctx, "search_application_logs", {"event": "reconciliation_mismatch"})                       # E1 only
    _, p = call(ctx, "propose_code_patch", {"purpose": "fix", "root_cause": GROUNDED_ROOT_CAUSE + " by 999999 rupees",
                                            "evidence_ids": ["E1"], "edits": [REGRESSION_TEST, CORRECT_FIX, CORRECT_FIX_COUNT]})
    assert p["result"]["evidence_check"] == {"unverified_numbers": ["999999"]}  # invented figure flagged at once
    pid = p["result"]["patch_id"]
    call(ctx, "apply_patch_to_isolated_workspace", {"patch_id": pid})
    call(ctx, "run_test_suite", {"patch_id": pid, "selection": None})
    out, body = call(ctx, "request_human_approval", {"kind": "create_pull_request", "patch_id": pid, "summary": "PR"})
    assert out.status == "failed"
    assert "1 kind(s) of source" in body["error"] and "999999" in body["error"]
    assert ctx.db.scalar(select(Approval)) is None  # nothing reached a human on unverified grounds


def test_superseded_rule_cited_as_support_is_flagged(ctx_factory):
    from app.agent.grounding import assess, sufficiency
    from app.models import KnowledgeDocument
    ctx = ctx_factory()
    call(ctx, "retrieve_business_rules", {"query": "calling hours restriction after 7 PM", "include_superseded": True})
    ev = ctx.db.scalar(select(Evidence).where(Evidence.issue_id == ctx.issue.id))
    old = ctx.db.scalar(select(KnowledgeDocument).where(KnowledgeDocument.rule_key == "BR-CALL-001",
                                                         KnowledgeDocument.version == 1))
    ev.knowledge_id = old.id  # as if the model leaned on the superseded version
    ctx.db.flush()
    report = assess(ctx.db, ctx.issue.id, "Calls are allowed until 21:00 under the calling window rule", ["E1"])
    assert report["refs"]["E1"]["verdict"] == "outdated"
    assert any("superseded" in p for p in sufficiency(report))

