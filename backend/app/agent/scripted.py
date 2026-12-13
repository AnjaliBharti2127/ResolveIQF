"""Builders for scripted model responses (deterministic tests and the deterministic eval suite).

These produce the provider-neutral block shapes every model adapter returns, so the graph code path is identical.
"""
import itertools
import json

from app.agent.llm import LLMResponse, ScriptedLLM, Usage

_ids = itertools.count(1)


def tool_call(name: str, input: dict, *more: tuple[str, dict]) -> LLMResponse:
    calls = [(name, input), *more]
    blocks = [{"type": "tool_use", "id": f"toolu_{next(_ids):06d}", "name": n, "input": i} for n, i in calls]
    return LLMResponse(blocks, "tool_use", "scripted", Usage(1000, 100))


def outcome(**fields) -> dict:
    base = {"message_to_user": "", "understanding": "", "new_facts": [], "answered_question_ids": [],
            "dropped_question_ids": [], "new_questions": [], "assumptions": [], "classification": None,
            "root_cause": None, "next_action": "ask_user", "decision_summary": ""}
    unknown = set(fields) - set(base)
    if unknown:
        raise KeyError(f"unknown outcome fields: {unknown}")
    return {**base, **fields}


def final(**fields) -> LLMResponse:
    return LLMResponse([{"type": "text", "text": json.dumps(outcome(**fields))}], "end_turn", "scripted",
                       Usage(1500, 300))


def raw_text(text: str) -> LLMResponse:
    return LLMResponse([{"type": "text", "text": text}], "end_turn", "scripted", Usage(1000, 50))


def classification(label: str, rationale: str = "", evidence_ids=(), confidence: str = "medium",
                   change_reason: str | None = None, duplicate_of: str | None = None) -> dict:
    return {"label": label, "rationale": rationale or f"Classified as {label}", "evidence_ids": list(evidence_ids),
            "self_reported_confidence": confidence, "change_reason": change_reason,
            "duplicate_of_issue_key": duplicate_of}


def sample_prd(**overrides) -> dict:
    """A complete, schema-valid PRD body for scripted PRD replies."""
    content = {
        "executive_summary": "Help team leads see and act on contact-rate gaps for new agents.",
        "problem_statement": "Team leads cannot tell which new agents are below the contact-rate target.",
        "target_users": [{"segment": "Collections team leads", "needs": "Spot struggling agents early"}],
        "business_objectives": ["Shorten new-agent ramp-up"],
        "existing_workflow": "Leads export the productivity report weekly and compare by hand.",
        "proposed_solution": {"summary": "Add a ramp-up view to agent productivity.", "alternatives": [
            {"option": "AI coaching assistant", "pros": "Personalised", "cons": "Unproven, costly",
             "why_not_chosen": "Problem is visibility first"}]},
        "functional_requirements": [
            {"key": "FR-1", "statement": "Show contact rate per agent for their first 30 days", "priority": "must",
             "rationale": "Core visibility"},
            {"key": "FR-2", "statement": "Flag agents below 25% contact rate for 3 consecutive days",
             "priority": "should", "rationale": "Early warning"}],
        "non_functional_requirements": [
            {"key": "NFR-1", "statement": "View loads within 2 seconds for 200 agents", "priority": "must",
             "rationale": "Used during the shift"}],
        "user_stories": [{"key": "US-1", "as_a": "team lead", "i_want": "see new agents' contact rate",
                          "so_that": "I can coach them early"}],
        "acceptance_criteria": [
            {"key": "AC-1", "requirement_keys": ["FR-1"], "criterion": "Given an agent in their first 30 days, when "
             "the lead opens the view, then daily contact rate is shown"},
            {"key": "AC-2", "requirement_keys": ["FR-2"], "criterion": "Given 3 days below 25%, when the view loads, "
             "then the agent is flagged"}],
        "success_metrics": [{"metric": "Median days to reach 30% contact rate",
                             "baseline": "Unknown – to be measured before launch", "target": "20% faster",
                             "measurement": "Productivity data, monthly"}],
        "dependencies": ["Agent start dates in the HR feed"],
        "risks_and_edge_cases": [{"description": "Agents with no calls on a day", "mitigation": "Show as no data"}],
        "open_questions": [{"question": "What is today's ramp-up time?", "owner": "Head of Operations"}],
    }
    content.update(overrides)
    return content


def prd_reply(content: dict | None = None, *, title: str = "New-agent ramp-up view", change_summary: str = "Initial draft",
              feedback_resolutions=(), conflicts=(), message: str = "I've drafted a PRD.") -> LLMResponse:
    body = {"title": title, "content": content or sample_prd(), "change_summary": change_summary,
            "feedback_resolutions": list(feedback_resolutions), "conflicts": list(conflicts),
            "message_to_stakeholders": message}
    return LLMResponse([{"type": "text", "text": json.dumps(body)}], "end_turn", "scripted", Usage(4000, 2000))


def last_tool_results(messages: list[dict]) -> list[dict]:
    """Parsed tool_result payloads from the most recent user turn (what the model just saw)."""
    content = messages[-1]["content"]
    if isinstance(content, str):
        return []
    return [json.loads(b["content"]) for b in content if b.get("type") == "tool_result"]


__all__ = ["ScriptedLLM", "tool_call", "final", "raw_text", "outcome", "classification", "last_tool_results",
           "sample_prd", "prd_reply"]
