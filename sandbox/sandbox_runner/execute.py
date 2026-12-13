"""Workspace management and isolated pytest execution."""
import os
import resource
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path

from sandbox_runner import patching

SANDBOX_APP = Path(__file__).resolve().parents[1] / "collectionops"
COPY_IGNORE = shutil.ignore_patterns("data", "logs", "docs", "*.md", "__pycache__", ".pytest_cache", "*.db")
WORKSPACE_TTL_S = 3600


class IsolationUnavailable(RuntimeError):
    pass


class WorkspaceNotFound(KeyError):
    pass


def workspaces_root() -> Path:
    root = Path(os.environ.get("SANDBOX_WORKSPACES", Path(tempfile.gettempdir()) / "resolveiq-workspaces"))
    root.mkdir(parents=True, exist_ok=True)
    return root


JAIL = Path(__file__).resolve().with_name("jail.py")
NPROC_HEADROOM = 256
# Real root is exempt from RLIMIT_NPROC, so a runner started as root runs patched code as nobody instead.
UNPRIVILEGED_UID = 65534


@lru_cache
def jail_available() -> bool:
    """User, mount, PID and network namespaces with a private root (jail.py) all work on this host."""
    if not shutil.which("unshare"):
        return False
    probe = Path(tempfile.mkdtemp(prefix="jail-probe-", dir=workspaces_root()))
    try:
        uid = _run_uid()
        os.chown(probe, uid, uid)
        r = subprocess.run(["unshare", "-rmnpf", "--", sys.executable, "-I", str(JAIL), str(probe), "--",
                            sys.executable, "-I", "-c", "import os; assert os.getcwd() == '/workspace'"],
                           capture_output=True, timeout=15, env={"PATH": "/usr/bin:/bin"},
                           preexec_fn=_limits(15, _user_process_count(uid) + NPROC_HEADROOM, uid))
        return r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False
    finally:
        shutil.rmtree(probe, ignore_errors=True)


@lru_cache
def netns_available() -> bool:
    if not shutil.which("unshare"):
        return False
    try:
        return subprocess.run(["unshare", "-rn", "true"], capture_output=True, timeout=5).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def isolation_level(allow_no_netns: bool) -> str:
    """'jail' is required unless weaker isolation was explicitly allowed (SANDBOX_ALLOW_NO_NETNS, dev only)."""
    if jail_available():
        return "jail"
    if allow_no_netns:
        return "netns" if netns_available() else "process"
    raise IsolationUnavailable(
        "Filesystem, process and network isolation (user, mount, PID and network namespaces) is unavailable on "
        "this host and SANDBOX_ALLOW_NO_NETNS is false; refusing to execute patched code.")


def _run_uid() -> int:
    return UNPRIVILEGED_UID if os.getuid() == 0 else os.getuid()


def _user_process_count(uid: int) -> int:
    n = 0
    for pid in os.listdir("/proc"):
        if pid.isdigit():
            try:
                with open(f"/proc/{pid}/status") as f:
                    n += any(line.startswith("Uid:") and line.split()[1] == str(uid) for line in f)
            except OSError:
                pass
    return n


def _cleanup_old() -> None:
    now = time.time()
    for d in workspaces_root().iterdir():
        if d.is_dir() and now - d.stat().st_mtime > WORKSPACE_TTL_S:
            shutil.rmtree(d, ignore_errors=True)


def create_workspace(edits: list[dict] | None) -> dict:
    """Copy CollectionOps into a fresh directory and apply the (validated) edits."""
    _cleanup_old()
    validated = patching.validate(edits, SANDBOX_APP) if edits else []
    ws_id = uuid.uuid4().hex[:12]
    ws = workspaces_root() / ws_id
    shutil.copytree(SANDBOX_APP, ws, ignore=COPY_IGNORE)
    diff = patching.apply(validated, ws) if validated else ""
    return {"workspace_id": ws_id, "diff": diff, "files_changed": sorted({e.path for e in validated})}


def _workspace(ws_id: str) -> Path:
    if not ws_id.isalnum():
        raise WorkspaceNotFound(ws_id)
    ws = workspaces_root() / ws_id
    if not ws.is_dir():
        raise WorkspaceNotFound(ws_id)
    return ws


def _limits(cpu_s: int, nproc: int, uid: int):
    def apply():
        if os.getuid() != uid:  # drop root before anything of the patch runs
            os.setgroups([])
            os.setgid(uid)
            os.setuid(uid)
        resource.setrlimit(resource.RLIMIT_NPROC, (nproc, nproc))
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s))
        resource.setrlimit(resource.RLIMIT_AS, (2 * 1024 ** 3, 2 * 1024 ** 3))
        resource.setrlimit(resource.RLIMIT_FSIZE, (20 * 1024 ** 2, 20 * 1024 ** 2))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    return apply


def run_tests(ws_id: str, *, selection: list[str] | None = None, timeout_s: int = 60,
              allow_no_netns: bool = False) -> dict:
    ws = _workspace(ws_id)
    level = isolation_level(allow_no_netns)
    junit = ws / ".junit.xml"
    junit.unlink(missing_ok=True)
    targets = []
    for sel in selection or []:
        path = sel.split("::")[0]
        if not path.startswith("tests/") or ".." in path or not (ws / path).is_file():
            raise ValueError(f"invalid test selection {sel!r}")
        targets.append(sel)
    report = ".junit.xml" if level == "jail" else str(junit)  # inside the jail the workspace is /workspace
    cmd = [sys.executable, "-I", "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={report}", *targets]
    if level == "jail":
        cmd = ["unshare", "-rmnpf", "--", sys.executable, "-I", str(JAIL), str(ws), "--", *cmd]
    elif level == "netns":
        cmd = ["unshare", "-rn", *cmd]
    env = {"PATH": "/usr/bin:/bin", "HOME": str(ws), "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1"}
    uid = _run_uid()
    if uid != os.getuid():
        for d, _, files in os.walk(ws):
            os.chown(d, uid, uid)
            for f in files:
                os.chown(os.path.join(d, f), uid, uid)
    started = time.monotonic()
    proc = subprocess.Popen(cmd, cwd=ws, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            preexec_fn=_limits(timeout_s, _user_process_count(uid) + NPROC_HEADROOM, uid), start_new_session=True, text=True)
    timed_out = False
    try:
        out, _ = proc.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        timed_out = True
        os.killpg(proc.pid, signal.SIGKILL)
        out, _ = proc.communicate()
    duration_ms = int((time.monotonic() - started) * 1000)
    result = {"workspace_id": ws_id, "isolation": level, "duration_ms": duration_ms, "exit_code": proc.returncode,
              "timed_out": timed_out, "output_tail": (out or "")[-3000:], "selection": targets}
    shutil.rmtree(ws / ".jailroot", ignore_errors=True)
    result.update(_parse_junit(junit))
    result["passed"] = (not timed_out and proc.returncode == 0 and result["total"] > 0
                        and result["failed"] == 0 and result["errors"] == 0)
    return result


def _parse_junit(path: Path) -> dict:
    if not path.exists():
        return {"total": 0, "failed": 0, "errors": 0, "skipped": 0, "failures": [],
                "parse_error": "no junit report produced (collection error, crash or timeout)"}
    root = ET.parse(path).getroot()
    suite = root if root.tag == "testsuite" else root.find("testsuite")
    failures = []
    for case in suite.iter("testcase"):
        for kind in ("failure", "error"):
            node = case.find(kind)
            if node is not None:
                failures.append({"test": f"{case.get('classname')}::{case.get('name')}", "kind": kind,
                                 "message": (node.get("message") or "")[:500], "detail": (node.text or "")[-1500:]})
    return {"total": int(suite.get("tests", 0)), "failed": int(suite.get("failures", 0)),
            "errors": int(suite.get("errors", 0)), "skipped": int(suite.get("skipped", 0)), "failures": failures}


def delete_workspace(ws_id: str) -> None:
    shutil.rmtree(_workspace(ws_id), ignore_errors=True)
