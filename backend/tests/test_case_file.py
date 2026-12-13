from app.agent.case_file import is_redundant_question, merge_outcome, new_case_file


def test_redundant_questions_are_suppressed_even_after_answered():
    case = new_case_file()
    case, rep = merge_outcome(case, {"new_questions": [
        {"question": "Which date's numbers look incorrect on the dashboard?", "why_it_matters": "scope"}]},
        valid_evidence=set())
    assert rep["added_questions"] == ["Q1"]
    case, rep = merge_outcome(case, {"answered_question_ids": ["Q1"], "new_questions": [
        {"question": "Which date are the dashboard numbers incorrect for?", "why_it_matters": "x"},
        {"question": "Which metric is wrong: total collected or count?", "why_it_matters": "y"}]},
        valid_evidence=set())
    assert rep["answered"] == ["Q1"]
    assert len(rep["suppressed_questions"]) == 1 and rep["suppressed_questions"][0]["duplicate_of"] == "Q1"
    assert [q["id"] for q in case["questions"]] == ["Q1", "Q2"]
    assert case["counters"]["suppressed_questions"] == 1
    assert is_redundant_question(case, "which metric is wrong total collected or count") is not None


def test_ungrounded_evidence_references_are_stripped():
    case, rep = merge_outcome(new_case_file(), {
        "new_facts": [{"statement": "Dashboard total includes reversed payments", "source": "E7"},
                      {"statement": "User says yesterday was wrong", "source": "user"}],
        "root_cause": {"hypothesis": "summary() sums REVERSED rows", "evidence_ids": ["E1", "E9"], "status": "suspected"},
    }, valid_evidence={"E1"})
    assert set(rep["ungrounded_refs"]) == {"E7", "E9"}
    assert case["facts"][0]["source"] == "unverified"
    assert case["root_cause"]["evidence_ids"] == ["E1"]


def test_duplicate_facts_and_assumption_updates():
    case, _ = merge_outcome(new_case_file(), {"new_facts": [{"statement": "Issue started on 10 Dec", "source": "user"}],
                                             "assumptions": [{"statement": "The user means total collected", "status": "unverified"}]},
                            valid_evidence=set())
    case, _ = merge_outcome(case, {"new_facts": [{"statement": "Issue started on 10 Dec.", "source": "user"}],
                                   "assumptions": [{"statement": "The user means total collected", "status": "confirmed"}]},
                            valid_evidence=set())
    assert len(case["facts"]) == 1
    assert case["assumptions"][0]["status"] == "confirmed"
