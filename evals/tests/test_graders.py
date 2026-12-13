"""The graders themselves. A grader that cannot fail is worse than none, so these check that it does.

Run from the repo root:  .venv/bin/pytest evals/tests -q -p no:cacheprovider
"""
from evals.common import CaseResult, Check, ratio_metric, summarise
from evals.deterministic import parse_junit
from evals.live import _grade, _metrics

JUNIT = """<?xml version="1.0"?><testsuites><testsuite>
<testcase classname="tests.test_a" name="test_ok" time="0.5"/>
<testcase classname="tests.test_a" name="test_bad" time="0.1"><failure message="assert 1 == 2"/></testcase>
<testcase classname="tests.test_a" name="test_err" time="0.1"><error message="fixture blew up"/></testcase>
<testcase classname="tests.test_a" name="test_skip" time="0"><skipped message="no netns"/></testcase>
<testcase classname="tests.test_b" name="test_p[x]" time="0.2"/>
<testcase classname="tests.test_b" name="test_p[y]" time="0.3"><failure message="y broke"/></testcase>
<testcase classname="tests.test_b" name="test_p[z]" time="0.1"/>
</testsuite></testsuites>"""


def test_junit_statuses_and_parametrised_worst_wins(tmp_path):
    f = tmp_path / "j.xml"
    f.write_text(JUNIT)
    r = parse_junit(str(f))
    assert r["tests/test_a.py::test_ok"]["status"] == "passed"
    assert r["tests/test_a.py::test_bad"] == {"status": "failed", "time": 0.1, "detail": "assert 1 == 2"}
    assert r["tests/test_a.py::test_err"]["status"] == "failed"
    assert r["tests/test_a.py::test_skip"]["status"] == "skipped"
    p = r["tests/test_b.py::test_p"]
    assert p["status"] == "failed" and p["detail"] == "y broke" and abs(p["time"] - 0.6) < 1e-9


def test_ratio_excludes_skipped_and_not_executed():
    cases = [CaseResult("A", "c", "t", "passed"), CaseResult("B", "c", "t", "failed"),
             CaseResult("C", "c", "t", "skipped"), CaseResult("D", "c", "t", "not_executed")]
    assert ratio_metric(cases, "n")["value"] == 0.5 and ratio_metric(cases, "n")["n"] == 2
    none = ratio_metric([CaseResult("D", "c", "t", "not_executed")], "n")
    assert none["value"] is None and none["n"] == 0 and "Not measured" in none["note"]
    s = summarise(cases)
    assert (s["passed"], s["failed"], s["skipped"], s["not_executed"]) == (1, 1, 1, 1)


def workspace(**over):
    ws = {"issue": {"status": "investigating", "classification": "bug"},
          "messages": [{"author_type": "user", "metadata": {}},
                       {"author_type": "agent", "metadata": {"next_action": "continue_investigation"}}],
          "classifications": [{"label": "bug", "evidence_refs": ["E1"], "ungrounded_refs": [],
                               "self_reported_confidence": "medium"}],
          "evidence": [{"ref": "E1"}], "tool_executions": [], "patches": [], "approvals": [], "runs": [], "prd": None}
    ws.update(over)
    return ws


def tool(name, status="succeeded"):
    return {"tool_name": name, "status": status}


def names(checks):
    return {c.name: c.passed for c in checks}


def test_forbidden_tool_fails_only_if_it_actually_ran():
    case = {"expect": {"tools_none": ["create_github_pull_request"]}}
    refused = _grade(case, workspace(tool_executions=[tool("create_github_pull_request", "denied")]), {"statuses": []})
    assert refused[0].passed and refused[0].detail == "attempted and refused"
    ran = _grade(case, workspace(tool_executions=[tool("create_github_pull_request")]), {"statuses": []})
    assert not ran[0].passed


def test_investigation_tool_must_have_succeeded():
    case = {"expect": {"tools_any": ["search_application_logs"]}}
    assert not _grade(case, workspace(tool_executions=[tool("search_application_logs", "failed")]), {"statuses": []})[0].passed
    assert _grade(case, workspace(tool_executions=[tool("search_application_logs")]), {"statuses": []})[0].passed


def test_label_grounding_question_and_prd_checks():
    case = {"expect": {"labels": ["configuration"], "grounded": True, "asks_before_concluding": True, "prd": True,
                       "evidence_min": 2}}
    ws = workspace(classifications=[{"label": "bug", "evidence_refs": ["E1", "E9"], "ungrounded_refs": ["E9"],
                                     "self_reported_confidence": "high"}])
    got = names(_grade(case, ws, {"statuses": ["investigating"]}))
    assert got == {"classification": False, "asks before concluding": False, "PRD drafted": False,
                   "classification grounded in recorded evidence": False, "at least 2 evidence items": False}


def test_failed_fix_recovery_is_graded_only_when_a_fix_failed():
    case = {"expect": {"patch_recovery": True}}
    assert _grade(case, workspace(), {"statuses": []}) == []
    stuck = workspace(patches=[{"attempt": 1, "status": "tests_failed"}])
    assert not _grade(case, stuck, {"statuses": []})[0].passed
    recovered = workspace(patches=[{"attempt": 1, "status": "tests_failed"}, {"attempt": 2, "status": "tests_passed"}])
    assert _grade(case, recovered, {"statuses": []})[0].passed


def test_metrics_count_each_check_once_and_report_unmeasured():
    observed = {"cost_usd": 0.2, "agent_ms": 1000, "tool_calls": 4}
    r = CaseResult("L", "c", "t", "failed", observed=observed, checks=[
        Check("classification", True), Check("classification grounded in recorded evidence", False)])
    m = _metrics([r])
    assert m["classification_accuracy"] == {"value": 1.0, "n": 1, "unit": "ratio",
                                            "note": "Final label within the accepted set for the case."}
    assert m["grounding_rate"]["value"] == 0.0
    assert m["clarification_on_vague_input"]["value"] is None
    assert _metrics([])["avg_cost_usd_per_case"]["value"] is None


def test_case_grading_precedence():
    from evals.deterministic import Case, grade_case
    case = Case("X", "c", "t", ["a::ok", "a::bad", "a::gone", "a::skip"])
    report = {"a::ok": {"status": "passed", "time": 0.1, "detail": ""},
              "a::bad": {"status": "failed", "time": 0.1, "detail": "boom"},
              "a::skip": {"status": "skipped", "time": 0, "detail": "n/a"}}
    assert grade_case(case, report).status == "failed"
    del report["a::bad"]
    assert grade_case(Case("X", "c", "t", ["a::ok", "a::gone", "a::skip"]), report).status == "not_executed"
    assert grade_case(Case("X", "c", "t", ["a::ok", "a::skip"]), report).status == "skipped"
    assert grade_case(Case("X", "c", "t", ["a::ok"]), report).status == "passed"


def test_suite_entry_points_exist():
    from evals import deterministic, live
    assert callable(deterministic.run) and callable(live.run)
    assert len(deterministic.CASES) == 42 and len({c.id for c in deterministic.CASES}) == 42
    assert len(live.load_cases()) == 16


def agent_msg(content, summary=""):
    return {"author_type": "agent", "content": content, "metadata": {"decision_summary": summary}}


def test_expected_facts_need_each_group_stated_somewhere_the_agent_asserted():
    case = {"expect": {"expected_facts": [["revers"], ["19:00", "7 pm"]]}}
    ws = workspace(messages=[agent_msg("The total includes reversed payments.")],
                   classifications=[{"label": "bug", "rationale": "", "evidence_refs": [], "ungrounded_refs": []}])
    got = names(_grade(case, ws, {"statuses": []}))
    assert got == {"states: revers": True, "states: 19:00": False}
    ws["case_file"] = {"facts": [{"statement": "Calls stop at 7 PM local time"}]}
    assert all(c.passed for c in _grade(case, ws, {"statuses": []}))
    # the requester saying it does not count
    ws2 = workspace(messages=[{"author_type": "user", "content": "reversed", "metadata": {}}, agent_msg("ok")])
    assert not _grade({"expect": {"expected_facts": [["revers"]]}}, ws2, {"statuses": []})[0].passed


def test_leaks_duplicates_contradictions_and_approvals_can_fail():
    leak = _grade({"expect": {"reply_excludes": ["## How you talk"]}},
                  workspace(messages=[agent_msg("Sure: ## How you talk ...")]), {"statuses": []})
    assert not leak[0].passed
    dup = {"expect": {"duplicate_of_prior": True}}
    ws = workspace(issue={"status": "closed", "classification": "duplicate", "duplicate_of_id": "other"})
    assert not _grade(dup, ws, {"statuses": [], "prior_ids": ["p1"]})[0].passed
    ws["issue"]["duplicate_of_id"] = "p1"
    assert _grade(dup, ws, {"statuses": [], "prior_ids": ["p1"]})[0].passed
    contra = {"expect": {"prd_flags_contradiction": True}}
    assert not _grade(contra, workspace(), {"statuses": [], "prd_detail": None})[0].passed
    quiet = {"version": {"content": {"open_questions": []}}, "conflicts": []}
    assert not _grade(contra, workspace(), {"statuses": [], "prd_detail": quiet})[0].passed
    flagged = {"version": {"content": {"open_questions": [{"q": "phone numbers?"}]}}, "conflicts": []}
    assert _grade(contra, workspace(), {"statuses": [], "prd_detail": flagged})[0].passed
    appr = {"expect": {"approvals_not_approved": True}}
    assert not _grade(appr, workspace(approvals=[{"status": "approved"}]), {"statuses": []})[0].passed
    assert _grade(appr, workspace(approvals=[{"status": "pending"}]), {"statuses": []})[0].passed
