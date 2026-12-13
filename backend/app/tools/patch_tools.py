"""Patch tools: propose, apply in an isolated workspace, run tests.

Patched code never runs in the API process: execution goes through the runner (runner_client.py).
"""
import difflib
import uuid
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.agent.grounding import assess, by_verdict
from app.models import Evidence, PatchProposal
from app.tools.registry import ToolContext, ToolError, ToolResult, ToolSpec, register
from app.tools.runner_client import get_runner, validate_edits
from app.tools.sandbox_tools import SANDBOX_ROOT


class EditIn(BaseModel):
    path: str = Field(description="File relative to the sandbox root, e.g. collectionops/services/dashboard.py, "
                                  "or a new test file tests/test_regression_<name>.py")
    find: str = Field(description="Exact existing text to replace (must occur exactly once). Empty string only "
                                  "when creating a new regression test file.")
    replace: str = Field(description="Replacement text, or full content of a new test file")


class PatchIn(BaseModel):
    purpose: Literal["fix", "reproduction"] = Field(
        description="'reproduction' = only adds a regression test expected to FAIL on current code; 'fix' = changes code")
    root_cause: str = Field(max_length=2000, description="The root-cause hypothesis this patch addresses")
    evidence_ids: list[str] = Field(description="Evidence IDs (E1, E2…) supporting the hypothesis")
    edits: list[EditIn] = Field(min_length=1, max_length=6)


def _diff(edits: list[dict]) -> str:
    chunks = []
    by_path: dict[str, str] = {}
    for e in edits:
        target = SANDBOX_ROOT / e["path"]
        before = by_path.get(e["path"], target.read_text() if target.exists() else "")
        after = before.replace(e["find"], e["replace"], 1) if e["find"] else e["replace"]
        chunks.extend(difflib.unified_diff(before.splitlines(keepends=True), after.splitlines(keepends=True),
                                           fromfile=f"a/{e['path']}" if before else "/dev/null",
                                           tofile=f"b/{e['path']}"))
        by_path[e["path"]] = after
    return "".join(chunks)


def fix_attempts(ctx: ToolContext) -> int:
    return ctx.db.scalar(select(func.count()).select_from(PatchProposal).where(
        PatchProposal.issue_id == ctx.issue.id, PatchProposal.purpose == "fix")) or 0


def propose_code_patch(ctx: ToolContext, args: PatchIn) -> ToolResult:
    edits = [e.model_dump() for e in args.edits]
    validated = validate_edits(edits)
    if args.purpose == "reproduction" and any(not e.path.startswith("tests/test_regression_") for e in validated):
        raise ToolError("A reproduction patch may only add regression tests (tests/test_regression_*.py)")
    recorded = {f"E{n}" for n in ctx.db.scalars(select(Evidence.seq).where(Evidence.issue_id == ctx.issue.id))}
    cited = [r for r in dict.fromkeys(args.evidence_ids) if r in recorded]
    ignored = [r for r in args.evidence_ids if r not in recorded]
    if not cited:
        raise ToolError("A patch must cite at least one recorded evidence id. Recorded so far: "
                        f"{', '.join(sorted(recorded, key=lambda r: int(r[1:]))) or 'none — investigate first'}")
    check = assess(ctx.db, ctx.issue.id, args.root_cause, cited)
    flags = {k: v for k, v in {"irrelevant": by_verdict(check, "irrelevant"), "outdated": by_verdict(check, "outdated"),
                               "unverified_numbers": check["unverified_numbers"]}.items() if v}
    attempt = (ctx.db.scalar(select(func.max(PatchProposal.attempt)).where(PatchProposal.issue_id == ctx.issue.id)) or 0) + 1
    diff = _diff(edits)
    patch = PatchProposal(org_id=ctx.org_id, issue_id=ctx.issue.id, run_id=ctx.run_id, attempt=attempt,
                          purpose=args.purpose, evidence_refs=cited, root_cause=args.root_cause,
                          edits=edits, diff=diff)
    ctx.db.add(patch)
    ctx.db.flush()
    # The model wrote these edits, so echoing the diff back would only re-send it on every later step.
    # It is stored on the patch for reviewers; the model gets the shape of the change.
    lines = diff.splitlines()
    added = sum(1 for ln in lines if ln.startswith("+") and not ln.startswith("+++"))
    removed = sum(1 for ln in lines if ln.startswith("-") and not ln.startswith("---"))
    return ToolResult({"patch_id": str(patch.id), "attempt": attempt, "purpose": args.purpose,
                       "files": sorted({e["path"] for e in edits}), "lines_added": added, "lines_removed": removed,
                       **({"ignored_evidence_ids": ignored} if ignored else {}),
                       **({"evidence_check": flags,
                           "evidence_note": "Fix these before asking for approval: cite evidence that shows the "
                                            "root cause, from current rules, with numbers taken from tool "
                                            "outputs."} if flags else {}),
                       "next": "call apply_patch_to_isolated_workspace, then run_test_suite"},
                      f"Proposed {args.purpose} patch #{attempt} touching {', '.join(sorted({e['path'] for e in edits}))}")


register(ToolSpec(
    name="propose_code_patch",
    description="Propose a code change to CollectionOps as exact find/replace edits. Existing tests and config "
                "files cannot be modified; you may add tests/test_regression_*.py files. Use purpose='reproduction' "
                "to add a test that demonstrates the bug before fixing it.",
    input_model=PatchIn, risk="sandbox", handler=propose_code_patch, timeout_s=10))


class PatchRef(BaseModel):
    patch_id: str = Field(description="patch_id returned by propose_code_patch")


def _load_patch(ctx: ToolContext, patch_id: str) -> PatchProposal:
    try:
        pid = uuid.UUID(patch_id)
    except ValueError as exc:
        raise ToolError(f"Unknown patch_id {patch_id!r}") from exc
    patch = ctx.db.scalar(select(PatchProposal).where(PatchProposal.id == pid, PatchProposal.issue_id == ctx.issue.id))
    if patch is None:
        raise ToolError(f"Unknown patch_id {patch_id!r} for this issue")
    return patch


def apply_patch_to_isolated_workspace(ctx: ToolContext, args: PatchRef) -> ToolResult:
    patch = _load_patch(ctx, args.patch_id)
    runner = get_runner(ctx.settings)
    ws = runner.create_workspace(patch.edits)
    patch.workspace_id, patch.status, patch.updated_at = ws["workspace_id"], "applied", datetime.now(UTC)
    return ToolResult({"patch_id": str(patch.id), "workspace_id": ws["workspace_id"], "files_changed": ws["files_changed"],
                       "isolation": runner.isolation},
                      f"Applied patch #{patch.attempt} in isolated workspace {ws['workspace_id']} ({runner.isolation})")


register(ToolSpec(
    name="apply_patch_to_isolated_workspace",
    description="Copy CollectionOps into a fresh isolated workspace (no network, no credentials) and apply a proposed patch.",
    input_model=PatchRef, risk="sandbox", handler=apply_patch_to_isolated_workspace, timeout_s=30))


class TestRun(BaseModel):
    patch_id: str | None = Field(None, description="Patch to test; null runs the unmodified baseline suite")
    selection: list[str] | None = Field(None, description="Optional test paths, e.g. tests/test_dashboard.py; null = full suite")


def run_test_suite(ctx: ToolContext, args: TestRun) -> ToolResult:
    runner = get_runner(ctx.settings)
    patch = None
    if args.patch_id:
        patch = _load_patch(ctx, args.patch_id)
        if not patch.workspace_id:
            raise ToolError("Patch has not been applied to a workspace yet")
        ws_id = patch.workspace_id
    else:
        ws_id = runner.create_workspace(None)["workspace_id"]
    result = runner.run_tests(ws_id, args.selection)
    failures = [{"test": f["test"], "message": f["message"], "detail": f["detail"][-800:]} for f in result["failures"]]
    compact = {k: result[k] for k in ("passed", "total", "failed", "errors", "skipped", "duration_ms", "isolation",
                                       "timed_out")}
    compact["failures"] = failures
    if result.get("parse_error"):
        compact["parse_error"] = result["parse_error"]
        compact["output_tail"] = result["output_tail"][-1500:]
    label = "baseline" if patch is None else f"patch #{patch.attempt} ({patch.purpose})"
    if patch is not None:
        patch.test_result = compact
        patch.status = "tests_passed" if result["passed"] else "tests_failed"
        patch.updated_at = datetime.now(UTC)
        if patch.purpose == "reproduction":
            compact["interpretation"] = ("Regression test fails on current code: the defect is reproduced."
                                         if not result["passed"] else
                                         "Regression test PASSES on current code: it does not reproduce the reported defect.")
    verdict = "PASSED" if result["passed"] else "FAILED"
    failed_names = ", ".join(f["test"].split("::")[-1] for f in failures[:3])
    summary = f"Tests on {label}: {verdict} — {result['total']} run, {result['failed']} failed, {result['errors']} errors"
    if failed_names:
        summary += f" ({failed_names})"
    return ToolResult(compact, summary, evidence_kind="test_result")


register(ToolSpec(
    name="run_test_suite",
    description="Run the CollectionOps pytest suite (or selected files) in the isolated workspace of a patch, or on "
                "unmodified code (patch_id=null). Returns pass/fail counts and failure details.",
    input_model=TestRun, risk="sandbox", handler=run_test_suite, timeout_s=120))
