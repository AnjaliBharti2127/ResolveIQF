"""Job handler that executes one agent run through the checkpointed graph.

Recovery: if the worker died mid-run, the job's lease expires, another worker claims it, and
the graph resumes from the run's last checkpoint (thread_id = run id).
"""
import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import select

from app.agent.graph import get_graph, mark_failed
from app.config import get_settings
from app.db import session_scope
from app.jobs.worker import DEAD_HOOKS, Deferred, handler
from app.models import AgentRun, Issue

log = logging.getLogger("resolveiq.agent")


def _claim_run(run_id: uuid.UUID) -> bool:
    """Mark the run running. Only one run per issue at a time; a second one waits its turn."""
    with session_scope() as db:
        run = db.get(AgentRun, run_id)
        if run is None or run.status in ("completed", "failed"):
            return False
        issue = db.get(Issue, run.issue_id, with_for_update=True)  # serialises concurrent starts per issue
        busy = db.scalar(select(AgentRun.id).where(AgentRun.issue_id == issue.id, AgentRun.status == "running",
                                                   AgentRun.id != run.id))
        if busy is not None:
            raise Deferred(15, f"run {busy} is still running for this issue")
        run.status = "running"
        run.started_at = run.started_at or datetime.now(UTC)
        issue.agent_status = "running"
    return True


@handler("agent_run")
def run_agent_job(payload: dict, job) -> None:
    run_id = uuid.UUID(payload["run_id"])
    if not _claim_run(run_id):
        return
    graph = get_graph()
    config = {"configurable": {"thread_id": str(run_id), "job_id": str(job.id) if job else None},
              "recursion_limit": 4 * get_settings().agent_max_model_steps + 10}
    snapshot = graph.get_state(config)
    if snapshot.next:
        log.info("agent_run_resumed", extra={"run_id": str(run_id), "next": list(snapshot.next)})
        graph.invoke(None, config)
    elif snapshot.values:
        _fail_if_running(run_id, "The run's graph finished without recording a result.")
    else:
        with session_scope() as db:
            issue_id = db.get(AgentRun, run_id).issue_id
        graph.invoke({"run_id": str(run_id), "issue_id": str(issue_id)}, config)


def _fail_if_running(run_id: uuid.UUID, error: str) -> None:
    with session_scope() as db:
        run = db.get(AgentRun, run_id, with_for_update=True)
        if run is not None and run.status in ("queued", "running"):
            mark_failed(db, run, db.get(Issue, run.issue_id, with_for_update=True), error)


def _on_dead(db, job) -> None:
    run = db.get(AgentRun, uuid.UUID(job.payload["run_id"]), with_for_update=True)
    if run is not None and run.status in ("queued", "running"):
        mark_failed(db, run, db.get(Issue, run.issue_id, with_for_update=True),
                    "The run failed repeatedly because of an internal error.")


DEAD_HOOKS["agent_run"] = _on_dead
