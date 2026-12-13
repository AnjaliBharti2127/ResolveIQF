"""Chooses how patched code is executed: in-process runner (dev), remote runner service, or not at all."""
import sys
from typing import Protocol

import httpx

from app.config import REPO_ROOT, Settings
from app.tools.registry import ToolError

SANDBOX_DIR = REPO_ROOT / "sandbox"


def _import_runner():
    if str(SANDBOX_DIR) not in sys.path:
        sys.path.insert(0, str(SANDBOX_DIR))
    try:
        from sandbox_runner import execute, patching
    except ImportError as exc:  # e.g. Windows: no `resource` module and no Linux namespaces. Fail closed.
        raise ToolError("Local patch testing needs Linux (user and network namespaces). On Windows run the "
                        "backend under WSL2, or use SANDBOX_MODE=remote with a Linux runner.") from exc
    return execute, patching


class Runner(Protocol):
    isolation: str

    def create_workspace(self, edits: list[dict] | None) -> dict: ...

    def run_tests(self, workspace_id: str, selection: list[str] | None) -> dict: ...


class LocalRunner:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.execute, self.patching = _import_runner()
        try:
            self.isolation = self.execute.isolation_level(settings.sandbox_allow_no_netns)
        except self.execute.IsolationUnavailable as exc:
            raise ToolError(str(exc)) from exc

    def create_workspace(self, edits):
        try:
            return self.execute.create_workspace(edits)
        except self.patching.PatchRejected as exc:
            raise ToolError(f"Patch rejected: {exc}") from exc

    def run_tests(self, workspace_id, selection):
        try:
            return self.execute.run_tests(workspace_id, selection=selection,
                                          timeout_s=self.settings.sandbox_test_timeout_s,
                                          allow_no_netns=self.settings.sandbox_allow_no_netns)
        except self.execute.WorkspaceNotFound as exc:
            raise ToolError("Workspace expired or not found; apply the patch again") from exc
        except ValueError as exc:
            raise ToolError(str(exc)) from exc


class RemoteRunner:
    isolation = "remote-service"

    def __init__(self, settings: Settings):
        if not settings.sandbox_runner_url or not settings.sandbox_runner_token:
            raise ToolError("SANDBOX_MODE=remote but SANDBOX_RUNNER_URL/SANDBOX_RUNNER_TOKEN are not configured")
        self.client = httpx.Client(base_url=settings.sandbox_runner_url.rstrip("/"), timeout=settings.sandbox_test_timeout_s + 30,
                                   headers={"Authorization": f"Bearer {settings.sandbox_runner_token}"})

    def _post(self, path: str, body: dict) -> dict:
        try:
            r = self.client.post(path, json=body)
        except httpx.HTTPError as exc:
            raise ToolError(f"Sandbox runner unreachable: {exc.__class__.__name__}") from exc
        if r.status_code >= 400:
            detail = r.json().get("detail") if r.headers.get("content-type", "").startswith("application/json") else r.text
            raise ToolError(f"Sandbox runner error {r.status_code}: {detail}")
        return r.json()

    def create_workspace(self, edits):
        return self._post("/workspaces", {"edits": edits or []})

    def run_tests(self, workspace_id, selection):
        return self._post(f"/workspaces/{workspace_id}/tests", {"selection": selection})


def get_runner(settings: Settings) -> Runner:
    if settings.sandbox_mode == "disabled":
        raise ToolError("Patch execution is disabled in this environment (SANDBOX_MODE=disabled) because safe "
                        "isolation is not available. Escalate with the proposed patch for an engineer to test.")
    if settings.sandbox_mode == "remote":
        return RemoteRunner(settings)
    return LocalRunner(settings)


def validate_edits(edits: list[dict]) -> list:
    """Validation only (no execution) - safe to run in the API process in every mode."""
    _, patching = _import_runner()
    from sandbox_runner.execute import SANDBOX_APP
    try:
        return patching.validate(edits, SANDBOX_APP)
    except patching.PatchRejected as exc:
        raise ToolError(f"Patch rejected: {exc}") from exc
