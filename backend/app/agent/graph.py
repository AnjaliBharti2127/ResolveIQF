"""The agent orchestrator: a bounded LangGraph state machine, checkpointed in Postgres.

    prepare → call_model ⇄ run_tools
                 │  ├─ outcome valid ─────────→ apply_outcome → END
                 │  ├─ malformed (once) ──────→ call_model (with a correction)
                 │  ├─ budget ignored ────────→ force_stop → END
                 │  └─ model/API failure ─────→ fail → END

Every node commits its own database work. Checkpoints are keyed by run id (thread_id), so a run
interrupted by a crash resumes from the last completed node; tool calls replayed after a resume
return their recorded results instead of executing twice (executor + tool_use_id).
"""
import json
import logging
import re
import uuid
from datetime import UTC, datetime
from typing import TypedDict

from langgraph.graph import END, StateGraph
from pydantic import ValidationError
from sqlalchemy import func, select

from app import audit
from app.agent import executor, llm, policy
from app.agent.case_file import merge_outcome, new_case_file, open_questions
from app.agent.grounding import assess, by_verdict
from app.agent.prompts import BUDGET_PROMPT, CONTINUE_PROMPT, CORRECTION_PROMPT, SYSTEM_PROMPT, build_briefing
from app.agent.schemas import OUTCOME_SCHEMA, AgentOutcome
from app.config import get_settings
from app.db import session_scope
from app.models import (
    AgentRun,
    AgentState,
    Approval,
    Classification,
    Evidence,
    Issue,
    LlmCall,
    Membership,
    Message,
    Organization,
    PatchProposal,
)
from app.services import followups
from app.services.issues import _transition
from app.services.jobs import enqueue
from app.tools.registry import REGISTRY, ToolContext, load_all

log = logging.getLogger("resolveiq.agent")
EVIDENCE_REF = re.compile(r"\bE\d+\b")
SELF_RESOLVABLE = {"configuration"}           # labels the agent may resolve without a code change
PRD_LABELS = {"new_feature", "enhancement"}


class RunState(TypedDict, total=False):
    run_id: str
    issue_id: str
    messages: list[dict]
    steps: int
    tool_calls: int
    executed: list[str]
    corrections: int
    route: str
    outcome: dict | None
    error: str | None


# ---------------------------------------------------------------- helpers

def _heartbeat(config) -> None:
    job_id = (config or {}).get("configurable", {}).get("job_id")
    if job_id:
        from app.jobs.worker import heartbeat
        heartbeat(job_id)


def tool_context(db, run: AgentRun, issue: Issue, executed: list[str]) -> ToolContext:
    org = db.get(Organization, issue.org_id)
    role = None
    if run.triggered_by:
        m = db.get(Membership, (run.triggered_by, issue.org_id))
        role = m.role if m else None
    return ToolContext(db=db, settings=get_settings(), org_id=issue.org_id, org_settings=org.settings or {},
                       issue=issue, run_id=run.id, actor_type="agent", actor_id=run.triggered_by, actor_role=role,
                       executed_calls=set(executed))


def tool_schemas() -> list[dict]:
    load_all()
    return [REGISTRY[name].tool_schema() for name in sorted(REGISTRY)]


def _last_text(blocks: list[dict]) -> str | None:
    texts = [b.get("text", "") for b in blocks if b.get("type") == "text"]
    return texts[-1] if texts else None


def _parse(text: str | None) -> tuple[dict | None, str | None]:
    if not text:
        return None, "the reply contained no text"
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return None, f"not valid JSON ({exc.msg} at position {exc.pos})"
    try:
        return AgentOutcome.model_validate(data).model_dump(), None
    except ValidationError as exc:
        return None, "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:6])


# ---------------------------------------------------------------- nodes

def prepare(state: RunState) -> RunState:
    if state.get("messages"):
        return {}
    with session_scope() as db:
        run = db.get(AgentRun, uuid.UUID(state["run_id"]))
        issue = db.get(Issue, run.issue_id)
        row = db.get(AgentState, issue.id)
        case = row.state if row and row.state else new_case_file()
        if issue.status in ("open", "needs_info"):
            issue.status = "investigating"
        briefing = build_briefing(db, issue, run, case)
    return {"messages": [{"role": "user", "content": briefing}], "steps": 0, "tool_calls": 0, "executed": [],
            "corrections": 0, "route": "", "outcome": None, "error": None}


def model_for(db, issue: Issue) -> str:
    """Routine model by default; the stronger model once the issue has proved hard (D31)."""
    settings = get_settings()
    failed_fix = db.scalar(select(PatchProposal.id).where(
        PatchProposal.issue_id == issue.id, PatchProposal.purpose == "fix",
        PatchProposal.status == "tests_failed").limit(1))
    return settings.hard_model if failed_fix or issue.reopen_count else settings.routine_model


def call_model(state: RunState, config=None) -> RunState:
    _heartbeat(config)
    settings = get_settings()
    with session_scope() as db:
        run = db.get(AgentRun, uuid.UUID(state["run_id"]))
        org_id, issue_id = run.org_id, run.issue_id
        model = model_for(db, db.get(Issue, issue_id))
    steps = state["steps"] + 1
    try:
        resp = llm.call(llm.get_llm(settings), org_id=org_id, issue_id=issue_id, run_id=run.id, purpose="agent_step",
                        system=SYSTEM_PROMPT, messages=state["messages"], tools=tool_schemas(),
                        output_schema=OUTCOME_SCHEMA, model=model)
    except llm.LLMError as exc:
        return {"steps": steps, "route": "fail", "error": str(exc)}
    messages = [*state["messages"], {"role": "assistant", "content": resp.content}]
    update: RunState = {"messages": messages, "steps": steps}

    tool_uses = [b for b in resp.content if b.get("type") == "tool_use"]
    if resp.stop_reason == "tool_use" and tool_uses:
        update["route"] = "force_stop" if steps >= settings.agent_max_model_steps else "tools"
        return update
    if resp.stop_reason == "max_tokens":
        return {**update, "route": "fail", "error": "The model's reply exceeded the output token limit."}

    outcome, problem = _parse(_last_text(resp.content))
    if outcome is not None:
        if outcome["next_action"] == "continue_investigation" and steps < settings.agent_max_model_steps \
                and state["corrections"] < 2:
            messages.append({"role": "user", "content": CONTINUE_PROMPT})
            return {**update, "messages": messages, "corrections": state["corrections"] + 1, "route": "model"}
        return {**update, "outcome": outcome, "route": "apply"}
    if state["corrections"] < 1 and steps < settings.agent_max_model_steps:
        log.warning("malformed_outcome", extra={"run_id": state["run_id"], "problem": problem})
        messages.append({"role": "user", "content": CORRECTION_PROMPT.format(errors=problem)})
        return {**update, "messages": messages, "corrections": state["corrections"] + 1, "route": "model"}
    return {**update, "route": "fail", "error": f"The model did not return a valid outcome: {problem}"}


def run_tools(state: RunState, config=None) -> RunState:
    _heartbeat(config)
    settings = get_settings()
    blocks = [b for b in state["messages"][-1]["content"] if b.get("type") == "tool_use"]
    results, executed, used = [], list(state["executed"]), state["tool_calls"]
    for block in blocks:
        with session_scope() as db:
            run = db.get(AgentRun, uuid.UUID(state["run_id"]))
            issue = db.get(Issue, run.issue_id, with_for_update=True)
            ctx = tool_context(db, run, issue, executed)
            budget = policy.Budget(max_tool_calls=settings.agent_max_tool_calls, tool_calls=used)
            out = executor.execute(ctx, block["name"], block.get("input"), budget, tool_use_id=block["id"])
            used = budget.tool_calls
            executed = sorted(ctx.executed_calls)
            run.tool_calls = used
        results.append({"type": "tool_result", "tool_use_id": block["id"], "content": out.content,
                        "is_error": out.is_error})
    if state["steps"] >= settings.agent_max_model_steps - 1:
        results.append({"type": "text", "text": BUDGET_PROMPT})
    return {"messages": [*state["messages"], {"role": "user", "content": results}], "tool_calls": used,
            "executed": executed}


def apply_outcome(state: RunState) -> RunState:
    with session_scope() as db:
        run = db.get(AgentRun, uuid.UUID(state["run_id"]), with_for_update=True)
        if run.status in ("completed", "failed"):   # replayed after a crash: already applied
            return {"route": "done"}
        issue = db.get(Issue, run.issue_id, with_for_update=True)
        result = apply(db, run, issue, AgentOutcome.model_validate(state["outcome"]), state)
    return {"route": "done", "outcome": {**state["outcome"], "_applied": result}}


def force_stop(state: RunState) -> RunState:
    """The model kept calling tools after its budget ran out. Hand over to a human deterministically."""
    with session_scope() as db:
        run = db.get(AgentRun, uuid.UUID(state["run_id"]), with_for_update=True)
        if run.status in ("completed", "failed"):
            return {"route": "done"}
        issue = db.get(Issue, run.issue_id, with_for_update=True)
        case = (db.get(AgentState, issue.id).state or {})
        ctx = tool_context(db, run, issue, [])
        hypothesis = (case.get("root_cause") or {}).get("hypothesis")
        out = executor.execute(ctx, "escalate_issue", {
            "summary": case.get("understanding") or issue.title,
            "suspected_root_cause": hypothesis,
            "what_was_tried": f"The agent used its full step budget ({state['steps']} model steps, "
                              f"{state['tool_calls']} tool calls) without reaching a conclusion.",
            "recommended_next_steps": ["Review the evidence and tool executions recorded on this issue",
                                       "Decide the next step or retry the agent with more context"],
        }, policy.Budget(max_tool_calls=1))
        db.add(Message(org_id=issue.org_id, issue_id=issue.id, author_type="agent",
                       content="I've reached the limit of what I can do in one go without a clear answer, so I've "
                               "handed this to an engineer with everything I found so far. You'll hear back here.",
                       metadata_={"run_id": str(run.id), "next_action": "escalate", "forced": True}))
        _finish(db, run, issue, "completed", {"next_action": "escalate", "forced_stop": True,
                                              "escalation": out.status})
    return {"route": "done"}


def fail(state: RunState) -> RunState:
    with session_scope() as db:
        run = db.get(AgentRun, uuid.UUID(state["run_id"]), with_for_update=True)
        if run.status in ("completed", "failed"):
            return {"route": "done"}
        issue = db.get(Issue, run.issue_id, with_for_update=True)
        mark_failed(db, run, issue, state.get("error") or "unknown error")
    return {"route": "done"}


# ---------------------------------------------------------------- deterministic application of an outcome

def _finish(db, run: AgentRun, issue: Issue, status: str, outcome: dict | None, error: str | None = None) -> None:
    run.status, run.finished_at, run.error = status, datetime.now(UTC), error
    notes = (run.outcome or {}).get("notes")
    run.outcome = {**({"notes": notes} if notes else {}), **(outcome or {})}
    agg = db.execute(select(func.count(), func.coalesce(func.sum(LlmCall.input_tokens), 0),
                            func.coalesce(func.sum(LlmCall.output_tokens), 0),
                            func.coalesce(func.sum(LlmCall.cost_usd), 0)).where(LlmCall.run_id == run.id)).one()
    run.steps, run.input_tokens, run.output_tokens, run.cost_usd = agg
    issue.agent_status = "idle" if status == "completed" else "failed"
    issue.updated_at = datetime.now(UTC)
    audit.record(db, org_id=issue.org_id, actor_type="agent", action=f"agent.run_{status}", entity_type="agent_run",
                 entity_id=run.id, issue_id=issue.id,
                 details={"next_action": (outcome or {}).get("next_action"), "error": error,
                          "decision_summary": (outcome or {}).get("decision_summary")})


def mark_failed(db, run: AgentRun, issue: Issue, error: str) -> None:
    db.add(Message(org_id=issue.org_id, issue_id=issue.id, author_type="system",
                   content=f"The agent could not complete this step: {error} Staff can retry it from the issue page.",
                   metadata_={"run_id": str(run.id), "event": "agent_failed"}))
    _finish(db, run, issue, "failed", None, error)


def _resolve_issue_key(db, org_id, key: str | None, exclude: uuid.UUID) -> Issue | None:
    if not key or "-" not in key:
        return None
    prefix, _, num = key.strip().upper().rpartition("-")
    if not num.isdigit():
        return None
    org = db.get(Organization, org_id)
    if org.issue_prefix.upper() != prefix:
        return None
    return db.scalar(select(Issue).where(Issue.org_id == org_id, Issue.number == int(num), Issue.id != exclude))


def apply(db, run: AgentRun, issue: Issue, outcome: AgentOutcome, state: RunState) -> dict:
    """Turn a validated outcome into state changes. The model proposes; these rules decide."""
    warnings: list[str] = []
    valid_refs = {e.ref for e in db.scalars(select(Evidence).where(Evidence.issue_id == issue.id))}
    row = db.get(AgentState, issue.id, with_for_update=True)
    case, report = merge_outcome(row.state or new_case_file(), outcome.model_dump(), valid_evidence=valid_refs)
    case["counters"]["runs"] = case["counters"].get("runs", 0) + 1

    cited = set(EVIDENCE_REF.findall(outcome.message_to_user + " " + outcome.decision_summary))
    if bad := sorted(cited - valid_refs):
        report["ungrounded_refs"].extend(bad)
        warnings.append(f"The reply cites evidence that does not exist: {', '.join(bad)}")

    duplicate_of = None
    c = outcome.classification
    if c is not None:
        latest = db.scalar(select(Classification).where(Classification.issue_id == issue.id)
                           .order_by(Classification.version.desc()).limit(1))
        if c.label == "duplicate":
            duplicate_of = _resolve_issue_key(db, issue.org_id, c.duplicate_of_issue_key, issue.id)
            if duplicate_of is None:
                warnings.append(f"Duplicate target '{c.duplicate_of_issue_key}' is not an issue in this organisation")
        if latest is not None and latest.source == "human" and latest.label != c.label:
            warnings.append(f"Kept the human classification '{latest.label}'; the agent suggested '{c.label}'.")
        elif latest is None or latest.label != c.label:
            grounded = [r for r in c.evidence_ids if r in valid_refs]
            ungrounded = [r for r in c.evidence_ids if r not in valid_refs]
            check = assess(db, issue.id, c.rationale, grounded)
            if weak := by_verdict(check, "irrelevant"):
                report["weakly_related_refs"] = weak
                warnings.append(f"Cited evidence shares little with the classification rationale: {', '.join(weak)}")
            if old := by_verdict(check, "outdated"):
                report["outdated_refs"] = old
                warnings.append(f"The classification relies on superseded policy: {', '.join(old)}")
            if check["unverified_numbers"]:
                report["unverified_numbers"] = check["unverified_numbers"]
                warnings.append("The rationale states numbers no cited tool output shows: "
                                + ", ".join(check["unverified_numbers"]))
            reason = c.change_reason
            if latest is not None and not reason:
                reason = "No reason given by the agent"
                warnings.append("Classification changed without a stated reason")
            db.add(Classification(org_id=issue.org_id, issue_id=issue.id, version=(latest.version + 1 if latest else 1),
                                  label=c.label, rationale=c.rationale, evidence_refs=grounded,
                                  ungrounded_refs=ungrounded, self_reported_confidence=c.self_reported_confidence,
                                  source="agent", run_id=run.id, change_reason=reason if latest else None))
            issue.classification = c.label
            if latest is not None:
                audit.record(db, org_id=issue.org_id, actor_type="agent", action="classification.revised",
                             entity_type="issue", entity_id=issue.id, issue_id=issue.id,
                             details={"from": latest.label, "to": c.label, "reason": reason})

    action = outcome.next_action
    label = issue.classification
    applied = action
    if action == "ask_user":
        issue.status = "needs_info"
        followups.schedule(db, issue, "awaiting_info", "The requester has not answered the agent's question yet.",
                           target_user_id=issue.requester_id)
    elif action == "await_approval":
        pending = db.scalar(select(Approval.id).where(Approval.issue_id == issue.id, Approval.status == "pending"))
        if pending is None:
            warnings.append("await_approval chosen but no approval is pending; nothing to wait for")
            applied, issue.status = "none", "investigating"
        else:
            issue.status = "awaiting_approval"
    elif action == "draft_prd":
        if label not in PRD_LABELS:
            warnings.append(f"A PRD is only drafted for new features or enhancements (classification is {label})")
            applied, issue.status = "none", "investigating"
        else:
            enqueue(db, kind="prd_draft", payload={"issue_id": str(issue.id), "run_id": str(run.id)},
                    idempotency_key=f"prd_draft:{run.id}", org_id=issue.org_id)
            issue.status = "investigating"
    elif action == "escalate":
        if issue.status != "escalated":
            ctx = tool_context(db, run, issue, state.get("executed", []))
            out = executor.execute(ctx, "escalate_issue", {
                "summary": outcome.understanding or issue.title,
                "suspected_root_cause": outcome.root_cause.hypothesis if outcome.root_cause else None,
                "what_was_tried": outcome.decision_summary,
                "recommended_next_steps": ["Review the evidence and findings recorded on this issue"],
            }, policy.Budget(max_tool_calls=1))
            if out.status != "succeeded":
                warnings.append(f"Escalation could not be completed: {out.content}")
    elif action == "resolve":
        if label in SELF_RESOLVABLE:
            _transition(db, issue, "resolved", actor=None)
        else:
            warnings.append(f"The agent may only resolve issues it can answer without a code change "
                            f"(classification is {label}); left open for a human")
            applied, issue.status = "none", "investigating"
    elif action == "close_duplicate":
        if label == "duplicate" and duplicate_of is not None:
            issue.duplicate_of_id = duplicate_of.id
            _transition(db, issue, "resolved", actor=None)
        else:
            warnings.append("close_duplicate needs a duplicate classification with a valid issue key")
            applied, issue.status = "none", "investigating"
    else:  # continue_investigation at the end of a run: nothing left in the budget
        issue.status = "investigating"

    if label == "duplicate" and duplicate_of is not None:
        issue.duplicate_of_id = duplicate_of.id
    case["warnings"] = (case.get("warnings", []) + warnings)[-20:]
    row.state, row.version, row.updated_at = case, row.version + 1, datetime.now(UTC)
    db.add(Message(org_id=issue.org_id, issue_id=issue.id, author_type="agent", content=outcome.message_to_user,
                   metadata_={"run_id": str(run.id), "next_action": action, "applied_action": applied,
                              "decision_summary": outcome.decision_summary,
                              "evidence_ids": sorted(cited & valid_refs), "classification": label,
                              "open_questions": [q["id"] for q in open_questions(case)], "warnings": warnings}))
    result = {"applied_action": applied, "warnings": warnings, "report": report}
    _finish(db, run, issue, "completed", {**outcome.model_dump(), **result})
    return result


# ---------------------------------------------------------------- graph assembly

def _route(state: RunState) -> str:
    return state.get("route") or "fail"


def build_graph(checkpointer=None):
    g = StateGraph(RunState)
    g.add_node("prepare", prepare)
    g.add_node("call_model", call_model)
    g.add_node("run_tools", run_tools)
    g.add_node("apply_outcome", apply_outcome)
    g.add_node("force_stop", force_stop)
    g.add_node("fail", fail)
    g.set_entry_point("prepare")
    g.add_edge("prepare", "call_model")
    g.add_conditional_edges("call_model", _route, {"tools": "run_tools", "model": "call_model",
                                                   "apply": "apply_outcome", "force_stop": "force_stop",
                                                   "fail": "fail"})
    g.add_edge("run_tools", "call_model")
    for terminal in ("apply_outcome", "force_stop", "fail"):
        g.add_edge(terminal, END)
    return g.compile(checkpointer=checkpointer)


_graph = None
_pool = None


def get_graph():
    """Compiled graph with a Postgres checkpointer (tables live in the `langgraph` schema)."""
    global _graph, _pool
    if _graph is None:
        from langgraph.checkpoint.postgres import PostgresSaver
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool

        from app.db import psycopg_conninfo

        def configure(conn):
            conn.execute("SET search_path TO langgraph")

        _pool = ConnectionPool(psycopg_conninfo(), min_size=1, max_size=4, open=True, configure=configure,
                               kwargs={"autocommit": True, "prepare_threshold": None, "row_factory": dict_row})
        saver = PostgresSaver(_pool)
        saver.setup()
        _graph = build_graph(saver)
    return _graph


def reset_graph() -> None:
    global _graph, _pool
    if _pool is not None:
        _pool.close()
    _graph = _pool = None
