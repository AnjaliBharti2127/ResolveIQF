"""Tools with consequences outside the agent's own reasoning: approvals, pull requests, escalation."""
import uuid
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app import audit
from app.agent.grounding import assess, sufficiency
from app.models import Approval, Evidence, Issue, Membership, Message, PatchProposal
from app.services import approvals, followups
from app.services.github import GitHub, GitHubError
from app.services.issues import issue_key
from app.services.notifications import notify
from app.tools.patch_tools import _load_patch
from app.tools.registry import ToolContext, ToolError, ToolResult, ToolSpec, register


class ApprovalIn(BaseModel):
    kind: Literal["create_pull_request", "policy_exception"]
    patch_id: str | None = Field(None, description="Required for create_pull_request")
    summary: str = Field(max_length=1500, description="What the approver is being asked to approve and why")


def request_human_approval(ctx: ToolContext, args: ApprovalIn) -> ToolResult:
    if args.kind == "create_pull_request":
        if not args.patch_id:
            raise ToolError("patch_id is required for create_pull_request approval")
        patch = _load_patch(ctx, args.patch_id)
        if patch.purpose != "fix" or patch.status != "tests_passed":
            raise ToolError(f"Only a fix patch whose tests passed can be submitted for PR approval "
                            f"(patch #{patch.attempt} is {patch.purpose}/{patch.status})")
        problems = sufficiency(assess(ctx.db, ctx.issue.id, patch.root_cause, patch.evidence_refs or []))
        if problems:
            raise ToolError("The root cause is not verified well enough to ask for a pull request: "
                            + "; ".join(problems) + ". Investigate further and propose a patch that cites it, "
                            "or escalate with what you have.")
        subject_type, subject_id = "patch_proposal", patch.id
    else:
        subject_type, subject_id = "issue", ctx.issue.id
    approval = approvals.request_approval(ctx.db, issue=ctx.issue, org_id=ctx.org_id, kind=args.kind,
                                          subject_type=subject_type, subject_id=subject_id, summary=args.summary,
                                          requested_by_type="agent")
    ctx.issue.status = "awaiting_approval"
    return ToolResult({"approval_id": str(approval.id), "status": approval.status,
                       "required_roles": approval.required_roles,
                       "note": "Execution pauses until a human with a required role decides."},
                      f"Requested {args.kind} approval ({', '.join(approval.required_roles)})")


register(ToolSpec(
    name="request_human_approval",
    description="Ask a human to approve a consequential action: opening a pull request for a tested fix "
                "(engineer/admin), or a policy exception (admin). The run stops until someone decides.",
    input_model=ApprovalIn, risk="state_change", handler=request_human_approval, produces_evidence=False))


class PrIn(BaseModel):
    patch_id: str
    title: str = Field(max_length=120)
    body: str = Field(max_length=6000, description="PR description: problem, root cause with evidence, fix, tests")


def approved_pr_approval(ctx: ToolContext, patch: PatchProposal) -> Approval | None:
    """The approval-binding rule: an approved create_pull_request approval for THIS patch, decided by a human."""
    return ctx.db.scalar(select(Approval).where(
        Approval.kind == "create_pull_request", Approval.subject_id == patch.id, Approval.status == "approved",
        Approval.decided_by.is_not(None)))


def create_github_pull_request(ctx: ToolContext, args: PrIn) -> ToolResult:
    patch = _load_patch(ctx, args.patch_id)
    if patch.status == "pr_created":
        return ToolResult({"pr_url": patch.pr_url, "already_created": True}, f"PR already exists: {patch.pr_url}")
    if approved_pr_approval(ctx, patch) is None:  # also enforced by the policy gate
        raise ToolError("No approved create_pull_request approval exists for this patch")
    if patch.status != "tests_passed":
        raise ToolError("Patch tests have not passed")
    if not ctx.org_settings.get("github_enabled"):
        raise ToolError("GitHub integration is disabled in organisation settings")
    key = issue_key(ctx.db, ctx.issue)
    prefix = ctx.settings.github_sandbox_path.strip("/")
    files = {}
    for e in patch.edits:
        files[f"{prefix}/{e['path']}"] = (lambda find, rep: (lambda old: old.replace(find, rep, 1) if find else rep))(
            e["find"], e["replace"])
    body = (f"{args.body}\n\n---\nOpened by ResolveIQ for {key} after human approval. "
            f"Tests in isolated sandbox: {patch.test_result.get('total')} run, {patch.test_result.get('failed')} failed. "
            "This PR was not merged automatically.")
    try:
        url = GitHub(ctx.settings).open_pull_request(
            branch=f"resolveiq/{key.lower()}-attempt-{patch.attempt}-{uuid.uuid4().hex[:4]}", files=files,
            title=args.title, body=body, message=f"{key}: {args.title}")
    except GitHubError as exc:
        raise ToolError(str(exc)) from exc
    patch.status, patch.pr_url, patch.updated_at = "pr_created", url, datetime.now(UTC)
    ctx.issue.status = "in_progress"
    audit.record(ctx.db, org_id=ctx.org_id, actor_type=ctx.actor_type, actor_id=ctx.actor_id,
                 action="pull_request.created", entity_type="patch_proposal", entity_id=patch.id,
                 issue_id=ctx.issue.id, details={"url": url})
    notify(ctx.db, org_id=ctx.org_id, user_ids=[ctx.issue.requester_id, ctx.issue.owner_id], kind="pr_created",
           issue_id=ctx.issue.id, title=f"Fix for {key} is in review", body=url)
    return ToolResult({"pr_url": url}, f"Opened pull request {url}")


register(ToolSpec(
    name="create_github_pull_request",
    description="Open a GitHub pull request for a tested fix. Requires an APPROVED create_pull_request approval "
                "for that patch from an engineer or admin. Never merges.",
    input_model=PrIn, risk="external_write", handler=create_github_pull_request, timeout_s=60))


class EscalateIn(BaseModel):
    summary: str = Field(max_length=2000, description="What is known, in plain language")
    suspected_root_cause: str | None = Field(None, max_length=1500)
    what_was_tried: str = Field(max_length=2000)
    recommended_next_steps: list[str] = Field(max_length=8)


def _pick_engineer(ctx: ToolContext):
    open_load = (select(Issue.owner_id, func.count().label("n")).where(
        Issue.org_id == ctx.org_id, Issue.status.notin_(["closed", "resolved"])).group_by(Issue.owner_id).subquery())
    row = ctx.db.execute(select(Membership.user_id).outerjoin(open_load, open_load.c.owner_id == Membership.user_id)
                         .where(Membership.org_id == ctx.org_id, Membership.role == "engineer")
                         .order_by(func.coalesce(open_load.c.n, 0), Membership.created_at).limit(1)).first()
    return row[0] if row else None


def escalate_issue(ctx: ToolContext, args: EscalateIn) -> ToolResult:
    issue = ctx.issue
    key = issue_key(ctx.db, issue)
    evidence = ctx.db.scalars(select(Evidence).where(Evidence.issue_id == issue.id).order_by(Evidence.seq)).all()
    patches = ctx.db.scalars(select(PatchProposal).where(PatchProposal.issue_id == issue.id)
                             .order_by(PatchProposal.attempt)).all()
    lines = [f"## Escalation report for {key}", "", f"**Summary.** {args.summary}"]
    if args.suspected_root_cause:
        lines.append(f"\n**Suspected root cause.** {args.suspected_root_cause}")
    lines.append(f"\n**What was tried.** {args.what_was_tried}")
    if patches:
        lines.append("\n**Patch attempts**")
        for p in patches:
            tr = p.test_result or {}
            failed = ", ".join(f["test"] for f in tr.get("failures", [])[:3])
            lines.append(f"- #{p.attempt} ({p.purpose}, {p.status}): {p.root_cause[:200]}"
                         + (f" — failing: {failed}" if failed else ""))
    lines.append("\n**Evidence**")
    lines += [f"- {e.ref}: {e.summary}" for e in evidence[-15:]] or ["- none collected"]
    lines.append("\n**Recommended next steps**")
    lines += [f"- {s}" for s in args.recommended_next_steps]
    report = "\n".join(lines)

    owner = issue.owner_id or _pick_engineer(ctx)
    issue.owner_id, issue.status, issue.updated_at = owner, "escalated", datetime.now(UTC)
    ctx.db.add(Message(org_id=ctx.org_id, issue_id=issue.id, author_type="system", content=report,
                       metadata_={"event": "escalation_report"}))
    notify(ctx.db, org_id=ctx.org_id, user_ids=[owner, issue.requester_id], kind="escalated", issue_id=issue.id,
           title=f"{key} escalated to engineering", body=args.summary[:300])
    if owner is None:
        followups.schedule(ctx.db, issue, "escalation_unowned", f"{key} was escalated but no engineer is available",
                           target_user_id=None)
    audit.record(ctx.db, org_id=ctx.org_id, actor_type="agent", action="issue.escalated", entity_type="issue",
                 entity_id=issue.id, issue_id=issue.id, details={"owner_id": str(owner) if owner else None,
                                                                 "patch_attempts": len(patches)})
    return ToolResult({"status": "escalated", "owner_id": str(owner) if owner else None, "report": report},
                      f"Escalated {key} to {'an engineer' if owner else 'the engineering queue (no owner)'}",
                      )


register(ToolSpec(
    name="escalate_issue",
    description="Hand the issue to an engineer with a complete investigation report (evidence, patch attempts, test "
                "failures, recommended next steps). Use when you cannot resolve it safely yourself.",
    input_model=EscalateIn, risk="state_change", handler=escalate_issue, produces_evidence=False))
