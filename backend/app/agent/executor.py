"""Executes one tool call: policy gate → handler (in a savepoint) → tool_executions + evidence rows.

Every call is recorded, including denied and failed ones. The returned payload is what the model sees.
"""
import json
import logging
import time
from dataclasses import dataclass

from sqlalchemy import func, select

from app.agent import policy
from app.models import Evidence, ToolExecution
from app.tools.registry import REGISTRY, ToolContext, ToolError

log = logging.getLogger("resolveiq.tools")
MAX_OUTPUT_CHARS = 12000


@dataclass
class CallOutcome:
    content: str          # JSON text returned to the model as tool_result content
    is_error: bool
    status: str           # succeeded | failed | denied | timeout
    evidence_ref: str | None
    execution_id: str


def _next_seq(ctx: ToolContext) -> int:
    return (ctx.db.scalar(select(func.max(Evidence.seq)).where(Evidence.issue_id == ctx.issue.id)) or 0) + 1


def _jsonable(output):
    text = json.dumps(output, default=str)
    if len(text) > MAX_OUTPUT_CHARS:
        return {"truncated": True, "preview": text[:MAX_OUTPUT_CHARS]}
    return json.loads(text)


def _replay(ctx: ToolContext, record: ToolExecution, budget: policy.Budget) -> CallOutcome:
    """Rebuild the outcome of a call that already ran (the run resumed from an earlier checkpoint)."""
    if record.status == "denied":
        rule, _, reason = (record.denial_reason or "").partition("] ")
        return CallOutcome(json.dumps({"denied": True, "rule": rule.strip("["), "reason": reason}), True, "denied",
                           None, str(record.id))
    budget.tool_calls += 1
    ctx.executed_calls.add(policy.canonical(record.tool_name, record.input))
    if record.status != "succeeded":
        return CallOutcome(json.dumps({"error": record.error, "status": record.status}), True, record.status, None,
                           str(record.id))
    ev = ctx.db.scalar(select(Evidence).where(Evidence.tool_execution_id == record.id))
    summary = ev.summary if ev else ""
    payload = {"evidence_id": ev.ref if ev else None, "summary": summary, "result": record.output}
    return CallOutcome(json.dumps(payload, default=str), False, "succeeded", ev.ref if ev else None, str(record.id))


def execute(ctx: ToolContext, name: str, raw_input, budget: policy.Budget, tool_use_id: str | None = None) -> CallOutcome:
    if tool_use_id and ctx.run_id:
        done = ctx.db.scalar(select(ToolExecution).where(ToolExecution.run_id == ctx.run_id,
                                                         ToolExecution.tool_use_id == tool_use_id))
        if done is not None:
            log.info("tool_replayed", extra={"tool": name, "tool_use_id": tool_use_id})
            return _replay(ctx, done, budget)
    started = time.perf_counter()
    decision = policy.authorize(ctx, name, raw_input, budget)
    record = ToolExecution(org_id=ctx.org_id, issue_id=ctx.issue.id, run_id=ctx.run_id, tool_name=name,
                           input=raw_input if isinstance(raw_input, dict) else {"raw": str(raw_input)},
                           tool_use_id=tool_use_id,
                           actor_type=ctx.actor_type, actor_id=ctx.actor_id if ctx.actor_type == "user" else None)
    if not decision.allowed:
        record.status, record.denial_reason = "denied", f"[{decision.rule}] {decision.reason}"
        record.duration_ms = int((time.perf_counter() - started) * 1000)
        ctx.db.add(record)
        ctx.db.flush()
        log.info("tool_denied", extra={"tool": name, "rule": decision.rule})
        return CallOutcome(json.dumps({"denied": True, "rule": decision.rule, "reason": decision.reason}),
                           True, "denied", None, str(record.id))

    budget.tool_calls += 1
    ctx.executed_calls.add(policy.canonical(name, raw_input))
    spec = REGISTRY[name]
    evidence_ref = None
    try:
        with ctx.db.begin_nested():  # a failing tool must not leave partial writes behind
            result = spec.handler(ctx, decision.args)
        record.status, record.output = "succeeded", _jsonable(result.output)
    except ToolError as exc:
        record.status, record.error = "failed", str(exc)
    except TimeoutError as exc:
        record.status, record.error = "timeout", f"Timed out: {exc}"
    except Exception as exc:  # unexpected: log with traceback, surface a safe message to the model
        log.exception("tool_crashed", extra={"tool": name})
        record.status, record.error = "failed", f"Internal tool error ({exc.__class__.__name__}). It has been logged."
    record.duration_ms = int((time.perf_counter() - started) * 1000)
    ctx.db.add(record)
    ctx.db.flush()

    if record.status != "succeeded":
        return CallOutcome(json.dumps({"error": record.error, "status": record.status}), True, record.status, None,
                           str(record.id))
    if spec.produces_evidence:
        ev = Evidence(org_id=ctx.org_id, issue_id=ctx.issue.id, seq=_next_seq(ctx), kind=result.evidence_kind,
                      tool_execution_id=record.id, knowledge_id=result.knowledge_id, summary=result.summary[:1000])
        ctx.db.add(ev)
        ctx.db.flush()
        evidence_ref = ev.ref
    payload = {"evidence_id": evidence_ref, "summary": result.summary, "result": record.output}
    return CallOutcome(json.dumps(payload, default=str), False, "succeeded", evidence_ref, str(record.id))
