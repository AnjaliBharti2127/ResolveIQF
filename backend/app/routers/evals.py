"""Stored evaluation results (written by `python -m evals.run`). Read-only; nothing is computed here."""
import json
import re

from fastapi import APIRouter, Depends

from app.auth import Principal
from app.config import REPO_ROOT
from app.errors import NotFound
from app.routers.deps import rate_limited_principal as principal

router = APIRouter(prefix="/evals", tags=["evals"])
RESULTS_DIR = REPO_ROOT / "evals" / "results"
RUN_ID = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")


def _load(path):
    with path.open() as f:
        return json.load(f)


@router.get("")
def list_runs(p: Principal = Depends(principal)):
    p.require("metrics:read")
    runs, unreadable = [], []
    for path in sorted(RESULTS_DIR.glob("*.json"), reverse=True):
        try:
            data = _load(path)
        except (OSError, json.JSONDecodeError):
            unreadable.append(path.name)  # reported, not hidden
            continue
        runs.append({k: data.get(k) for k in ("run_id", "suite", "started_at", "finished_at", "git_commit", "model",
                                               "summary", "metrics")})
    return {"items": runs, "unreadable": unreadable}


@router.get("/{run_id}")
def get_run(run_id: str, p: Principal = Depends(principal)):
    p.require("metrics:read")
    path = RESULTS_DIR / f"{run_id}.json"
    if not RUN_ID.match(run_id) or not path.is_file():
        raise NotFound("Evaluation run not found")
    return _load(path)
