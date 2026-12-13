"""Sandbox explorer for staff: browse CollectionOps code, logs, data and run its baseline tests."""
import json
import time

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app import audit
from app.auth import Principal
from app.config import get_settings
from app.db import get_db
from app.errors import InvalidState, NotFound, ServiceUnavailable
from app.models import ToolExecution
from app.routers.deps import rate_limited_principal as principal
from app.tools import sandbox_tools as st
from app.tools.registry import ToolError
from app.tools.runner_client import get_runner

router = APIRouter(prefix="/sandbox", tags=["sandbox"])


@router.get("/tree")
def tree(p: Principal = Depends(principal)):
    p.require("sandbox:read")
    files = [f.relative_to(st.SANDBOX_ROOT).as_posix() for f in st._source_files()]
    return {"files": files, "docs": ["DEFECTS.md", "README.md"],
            "note": "DEFECTS.md is visible to staff here but is excluded from the agent's tools."}


@router.get("/file")
def file(path: str, p: Principal = Depends(principal)):
    p.require("sandbox:read")
    if path in ("DEFECTS.md", "README.md"):
        return {"path": path, "content": (st.SANDBOX_ROOT / path).read_text()}
    try:
        target = st._confined(path)
    except ToolError as exc:
        raise NotFound(str(exc)) from exc
    if not target.is_file():
        raise NotFound("File not found")
    return {"path": path, "content": target.read_text()}


@router.get("/logs")
def logs(level: str | None = None, service: str | None = None, text: str | None = None, limit: int = 200,
         p: Principal = Depends(principal)):
    p.require("sandbox:read")
    lines = []
    for raw in st.LOG_FILE.open():
        rec = json.loads(raw)
        if (level and rec["level"] != level) or (service and rec["service"] != service) or \
                (text and text.lower() not in raw.lower()):
            continue
        lines.append(rec)
    return {"total": len(lines), "items": lines[-min(limit, 500):]}


class Sql(BaseModel):
    sql: str = Field(max_length=2000)


@router.post("/query")
def query(body: Sql, p: Principal = Depends(principal)):
    p.require("sandbox:read")
    try:
        return st.run_readonly_sql(body.sql)
    except ToolError as exc:
        raise InvalidState(str(exc)) from exc


@router.post("/tests")
def run_baseline_tests(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    p.require("sandbox:run")
    started = time.perf_counter()
    try:
        runner = get_runner(get_settings())
        ws = runner.create_workspace(None)
        result = runner.run_tests(ws["workspace_id"], None)
    except ToolError as exc:
        raise ServiceUnavailable(str(exc)) from exc
    db.add(ToolExecution(org_id=p.org_id, tool_name="run_test_suite", input={"baseline": True}, status="succeeded",
                         output={k: result[k] for k in ("passed", "total", "failed", "errors", "duration_ms", "isolation")},
                         actor_type="user", actor_id=p.user_id, duration_ms=int((time.perf_counter() - started) * 1000)))
    audit.record(db, org_id=p.org_id, actor_id=p.user_id, action="sandbox.tests_run", entity_type="sandbox",
                 details={"passed": result["passed"], "total": result["total"]})
    db.commit()
    return result
