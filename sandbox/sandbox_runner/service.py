"""HTTP wrapper so the runner can be deployed as its own service holding no secrets.

Run: uvicorn sandbox_runner.service:app --port 8100   (from the sandbox/ directory)
Auth: shared bearer token in RUNNER_TOKEN.
"""
import hmac
import os

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from sandbox_runner import execute, patching

app = FastAPI(title="ResolveIQ sandbox runner")
TOKEN = os.environ.get("RUNNER_TOKEN", "")
ALLOW_NO_NETNS = os.environ.get("SANDBOX_ALLOW_NO_NETNS", "false").lower() == "true"


def _auth(authorization: str | None) -> None:
    if not TOKEN:
        raise HTTPException(503, "RUNNER_TOKEN not configured")
    if not authorization or not hmac.compare_digest(authorization, f"Bearer {TOKEN}"):
        raise HTTPException(401, "bad token")


class WorkspaceIn(BaseModel):
    edits: list[dict] = Field(default_factory=list)


class TestIn(BaseModel):
    selection: list[str] | None = None
    timeout_s: int = Field(default=60, le=120)


@app.get("/health")
def health():
    return {"status": "ok", "jail": execute.jail_available(), "netns": execute.netns_available(),
            "allow_no_netns": ALLOW_NO_NETNS}


@app.post("/workspaces")
def create(body: WorkspaceIn, authorization: str | None = Header(default=None)):
    _auth(authorization)
    try:
        return execute.create_workspace(body.edits or None)
    except patching.PatchRejected as exc:
        raise HTTPException(422, f"patch rejected: {exc}") from exc


@app.post("/workspaces/{ws_id}/tests")
def test(ws_id: str, body: TestIn, authorization: str | None = Header(default=None)):
    _auth(authorization)
    try:
        return execute.run_tests(ws_id, selection=body.selection, timeout_s=body.timeout_s,
                                 allow_no_netns=ALLOW_NO_NETNS)
    except execute.WorkspaceNotFound:
        raise HTTPException(404, "workspace not found or expired") from None
    except execute.IsolationUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
