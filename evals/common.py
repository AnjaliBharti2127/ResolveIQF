"""Result format shared by both suites, and writing it to evals/results/.

Statuses mean exactly one thing each:
  passed        the case ran and every check held
  failed        the case ran and at least one check did not hold
  skipped       the case ran but a check could not apply here (e.g. a test skipped itself); not a pass
  not_executed  the case did not run at all (missing API key, database down, budget reached); not a pass
"""
from __future__ import annotations

import json
import subprocess
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = REPO_ROOT / "evals" / "results"
STATUSES = ("passed", "failed", "skipped", "not_executed")


@dataclass
class Check:
    name: str
    passed: bool
    detail: str = ""


@dataclass
class CaseResult:
    id: str
    category: str
    title: str
    status: str
    reason: str | None = None
    duration_ms: int | None = None
    checks: list[Check] = field(default_factory=list)
    requirements: list[str] = field(default_factory=list)
    scenario: str | None = None
    observed: dict | None = None  # what the system actually did (live suite)

    def __post_init__(self):
        assert self.status in STATUSES, self.status


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def git_commit() -> str | None:
    try:
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--", ".", ":!evals/results"], cwd=REPO_ROOT, capture_output=True, text=True).stdout.strip()
        return f"{sha}{'-dirty' if dirty else ''}"
    except (OSError, subprocess.CalledProcessError):
        return None


def summarise(cases: list[CaseResult]) -> dict:
    summary = {"total": len(cases), **{s: 0 for s in STATUSES}, "by_category": {}}
    for c in cases:
        summary[c.status] += 1
        cat = summary["by_category"].setdefault(c.category, {s: 0 for s in STATUSES})
        cat[c.status] += 1
    return summary


def ratio_metric(cases: list[CaseResult], note: str) -> dict:
    """Pass ratio over cases that actually ran to a verdict (passed + failed). Skipped/not run are excluded."""
    decided = [c for c in cases if c.status in ("passed", "failed")]
    if not decided:
        return {"value": None, "n": 0, "unit": "ratio", "note": note + " Not measured: no case ran to a verdict."}
    return {"value": round(sum(c.status == "passed" for c in decided) / len(decided), 4), "n": len(decided),
            "unit": "ratio", "note": note}


def write_results(suite: str, model: str, started_at: str, cases: list[CaseResult], metrics: dict) -> Path:
    run_id = f"{started_at.replace('-', '').replace(':', '')[:15]}-{suite}"
    payload = {
        "run_id": run_id, "suite": suite, "started_at": started_at, "finished_at": utc_now(),
        "git_commit": git_commit(), "model": model, "summary": summarise(cases), "metrics": metrics,
        "cases": [asdict(c) for c in cases],
    }
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    path = RESULTS_DIR / f"{run_id}.json"
    tmp = path.with_suffix(".tmp.json")
    tmp.write_text(json.dumps(payload, indent=2))
    tmp.replace(path)
    path.with_suffix(".md").write_text(markdown(payload))
    return path


def markdown(p: dict) -> str:
    s = p["summary"]
    lines = [
        f"# Evaluation run `{p['run_id']}`", "",
        f"Suite: **{p['suite']}**. Model: {p['model']}. Commit: `{p['git_commit']}`.",
        f"Started {p['started_at']}, finished {p['finished_at']}.", "",
        "| Total | Passed | Failed | Skipped | Not executed |", "|---|---|---|---|---|",
        f"| {s['total']} | {s['passed']} | {s['failed']} | {s['skipped']} | {s['not_executed']} |", "",
        "## Metrics", "", "| Metric | Value | n | Note |", "|---|---|---|---|",
    ]
    for name, m in p["metrics"].items():
        v = m["value"]
        shown = "not measured" if v is None else (f"{v * 100:.1f}%" if m.get("unit") == "ratio" else f"{v}")
        lines.append(f"| {name} | {shown} | {m['n']} | {m.get('note', '')} |")
    lines += ["", "## Cases", "", "| Id | Category | Status | Title | Reason |", "|---|---|---|---|---|"]
    for c in p["cases"]:
        lines.append(f"| {c['id']} | {c['category']} | {c['status']} | {c['title']} | {(c.get('reason') or '').replace('|', '/')} |")
    failing = [c for c in p["cases"] if c["status"] == "failed"]
    if failing:
        lines += ["", "## Failed checks", ""]
        for c in failing:
            for ch in c["checks"]:
                if not ch["passed"]:
                    lines.append(f"- **{c['id']}** {ch['name']}: {ch['detail']}")
    return "\n".join(lines) + "\n"
