"""What happens after a human decides an approval (DECISION_LOG D21)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent import executor, policy
from app.auth import Principal
from app.config import get_settings
from app.models import Approval, Evidence, Issue, Message, Organization, PatchProposal
from app.services import prds  # noqa: F401  (registers the prd_signoff effect)
from app.services.approvals import register_effect
from app.services.issues import issue_key
from app.services.jobs import enqueue_agent_run
from app.tools.registry import ToolContext


def _pr_text(db: Session, issue: Issue, patch: PatchProposal) -> tuple[str, str]:
    key = issue_key(db, issue)
    refs = set(patch.evidence_refs or [])
    evidence = [e for e in db.scalars(select(Evidence).where(Evidence.issue_id == issue.id).order_by(Evidence.seq))
                if e.ref in refs]
    files = sorted({e["path"] for e in patch.edits})
    body = "\n".join([
        f"## {key}: {issue.title}", "", "### Root cause", patch.root_cause, "",
        "### Evidence", *([f"- {e.ref}: {e.summary}" for e in evidence] or ["- see the issue in ResolveIQ"]), "",
        "### Change", *[f"- `{f}`" for f in files], "",
        "### Diff", "```diff", patch.diff[:4000], "```",
    ])
    return f"{key}: {issue.title}"[:120], body


@register_effect("create_pull_request")
def on_pull_request_decision(db: Session, approval: Approval, p: Principal, approved: bool) -> None:
    issue = db.get(Issue, approval.issue_id, with_for_update=True)
    if not approved:
        issue.status = "investigating"
        enqueue_agent_run(db, issue, trigger="approval_decision", triggered_by=p.user_id,
                          note=f"{p.display_name} rejected the pull request for this patch. "
                               f"Reason: {approval.decision_note or 'none given'}")
        return
    patch = db.get(PatchProposal, approval.subject_id)
    org = db.get(Organization, issue.org_id)
    ctx = ToolContext(db=db, settings=get_settings(), org_id=issue.org_id, org_settings=org.settings or {},
                      issue=issue, run_id=None, actor_type="user", actor_id=p.user_id, actor_role=p.role)
    title, body = _pr_text(db, issue, patch)
    out = executor.execute(ctx, "create_github_pull_request", {"patch_id": str(patch.id), "title": title,
                                                               "body": body}, policy.Budget(max_tool_calls=1))
    if out.status == "succeeded":
        text = f"Pull request opened after approval by {p.display_name}. It still needs normal code review and " \
               "will not be merged automatically."
    else:
        text = f"{p.display_name} approved the pull request, but it could not be opened: {out.content}. " \
               "The approval stands; an admin can fix the integration and retry."
    db.add(Message(org_id=issue.org_id, issue_id=issue.id, author_type="system", content=text,
                   metadata_={"event": "pull_request", "status": out.status, "execution_id": out.execution_id}))


@register_effect("policy_exception")
def on_policy_exception_decision(db: Session, approval: Approval, p: Principal, approved: bool) -> None:
    issue = db.get(Issue, approval.issue_id, with_for_update=True)
    verdict = "approved" if approved else "rejected"
    enqueue_agent_run(db, issue, trigger="approval_decision", triggered_by=p.user_id,
                      note=f"{p.display_name} ({p.role}) {verdict} the requested policy exception. "
                           f"Note: {approval.decision_note or 'none'}")
