"""The deterministic policy gate between the model and the tools (DECISION_LOG D5).

The model can ask for anything. This module decides, from database state and configuration only,
whether the call may run. Nothing in a prompt, retrieved document or model output can change the
outcome of these checks.
"""
import json
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from app.tools.registry import REGISTRY, ToolContext, load_all

# What the agent may do on behalf of whoever triggered the run. External writes are never delegated:
# they require an explicit approval bound to the subject (checked separately below).
DELEGATION: dict[str | None, set[str]] = {
    "requester": {"read", "sandbox", "state_change"},
    "engineer": {"read", "sandbox", "state_change"},
    "product_manager": {"read", "sandbox", "state_change"},
    "admin": {"read", "sandbox", "state_change"},
    None: {"read", "state_change"},  # system-triggered runs (follow-ups): no code execution
}
EXECUTION_TOOLS = {"apply_patch_to_isolated_workspace", "run_test_suite"}


@dataclass
class Budget:
    max_tool_calls: int
    tool_calls: int = 0


@dataclass
class Decision:
    allowed: bool
    reason: str | None = None
    args: BaseModel | None = None
    rule: str | None = None

    @classmethod
    def deny(cls, rule: str, reason: str) -> "Decision":
        return cls(False, reason, None, rule)


def canonical(name: str, raw: Any) -> str:
    return f"{name}:{json.dumps(raw, sort_keys=True, default=str)}"


def authorize(ctx: ToolContext, name: str, raw_input: Any, budget: Budget) -> Decision:
    load_all()
    # 1. known tool
    spec = REGISTRY.get(name)
    if spec is None:
        return Decision.deny("unknown_tool", f"There is no tool named '{name}'. Available: {', '.join(sorted(REGISTRY))}")

    # 2. schema
    try:
        args = spec.input_model.model_validate(raw_input if isinstance(raw_input, dict) else {})
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:5])
        return Decision.deny("invalid_arguments", f"Invalid arguments for {name}: {problems}")

    # 3. capability (organisation settings + environment)
    if spec.risk == "sandbox":
        if not ctx.org_settings.get("autonomous_patching", True):
            return Decision.deny("capability", "Autonomous patching is disabled for this organisation. "
                                               "Escalate with your findings instead.")
        if name in EXECUTION_TOOLS and ctx.settings.sandbox_mode == "disabled":
            return Decision.deny("capability", "Patch execution is disabled in this environment because safe "
                                               "isolation is unavailable. Escalate with the proposed patch.")
    if spec.risk == "external_write" and not ctx.org_settings.get("github_enabled", False):
        return Decision.deny("capability", "GitHub integration is disabled for this organisation.")

    # 4. delegation
    if spec.risk != "external_write" and spec.risk not in DELEGATION.get(ctx.actor_role, set()):
        return Decision.deny("delegation", f"Runs triggered by role '{ctx.actor_role}' may not use {spec.risk} tools.")

    # 5. approval binding for external writes
    if spec.risk == "external_write":
        from app.tools.action_tools import approved_pr_approval
        from app.tools.patch_tools import _load_patch
        from app.tools.registry import ToolError
        try:
            patch = _load_patch(ctx, args.patch_id)
        except ToolError as exc:
            return Decision.deny("approval_binding", str(exc))
        approval = approved_pr_approval(ctx, patch)
        if approval is None:
            return Decision.deny("approval_binding", "Opening a pull request requires an APPROVED create_pull_request "
                                                     "approval for this exact patch. Request approval and wait.")
        from app.models import Membership
        member = ctx.db.get(Membership, (approval.decided_by, ctx.org_id))
        if member is None or member.role not in approval.required_roles:
            return Decision.deny("approval_binding", "The approval was not decided by a user who currently holds a "
                                                     "required role.")

    # 6. budgets
    if budget.tool_calls >= budget.max_tool_calls:
        return Decision.deny("budget", f"Tool-call budget for this run ({budget.max_tool_calls}) is exhausted. "
                                       "Conclude with what you have.")
    if name == "propose_code_patch" and args.purpose == "fix":
        from app.tools.patch_tools import fix_attempts
        if fix_attempts(ctx) >= ctx.settings.agent_max_patch_attempts:
            return Decision.deny("budget", f"Fix attempt budget ({ctx.settings.agent_max_patch_attempts}) for this issue "
                                           "is exhausted. Escalate with a complete investigation report.")

    # 7. loop guard
    if canonical(name, raw_input) in ctx.executed_calls:
        return Decision.deny("loop_guard", "This exact call was already executed in this run. Use the earlier result "
                                           "or try a different approach.")
    return Decision(True, args=args)
