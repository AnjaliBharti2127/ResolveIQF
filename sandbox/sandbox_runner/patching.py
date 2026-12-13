"""Patch validation and application. Pure functions over a directory; no execution here."""
import difflib
import posixpath
import re
from dataclasses import dataclass
from pathlib import Path

MAX_EDITS = 6
MAX_REPLACE_CHARS = 6000
APP_PREFIX = "collectionops/"
NEW_TEST_PATTERN = re.compile(r"^tests/test_regression_[a-z0-9_]{1,60}\.py$")
FORBIDDEN_DIRS = ("collectionops/config/",)   # policy/config changes need humans, not the agent
FORBIDDEN_CODE = [
    (re.compile(r"\bimport\s+(os|subprocess|socket|shutil|ctypes|requests|urllib|httpx|pty|signal|multiprocessing)\b"), "imports a module that can reach the OS or network"),
    (re.compile(r"\bfrom\s+(os|subprocess|socket|shutil|ctypes|requests|urllib|httpx|pty|signal|multiprocessing)\b"), "imports a module that can reach the OS or network"),
    (re.compile(r"__import__|\beval\s*\(|\bexec\s*\(|\bcompile\s*\(|\bglobals\s*\(|\bbuiltins\b|\bopen\s*\("), "uses dynamic code execution or file access"),
]


class PatchRejected(ValueError):
    pass


@dataclass
class Edit:
    path: str
    find: str
    replace: str


def _normalise(path: str) -> str:
    if not path or path.startswith(("/", "\\")) or "\\" in path or "\x00" in path:
        raise PatchRejected(f"invalid path {path!r}")
    norm = posixpath.normpath(path)
    if norm.startswith("..") or norm != path:
        raise PatchRejected(f"path traversal or non-canonical path rejected: {path!r}")
    return norm


def validate(edits: list[dict], root: Path) -> list[Edit]:
    if not edits:
        raise PatchRejected("patch has no edits")
    if len(edits) > MAX_EDITS:
        raise PatchRejected(f"too many edits ({len(edits)} > {MAX_EDITS})")
    out = []
    for raw in edits:
        e = Edit(path=_normalise(raw["path"]), find=raw.get("find", ""), replace=raw["replace"])
        if len(e.replace) > MAX_REPLACE_CHARS:
            raise PatchRejected(f"{e.path}: replacement too large")
        target = root / e.path
        is_new_test = NEW_TEST_PATTERN.match(e.path) is not None
        if is_new_test:
            if target.exists() and e.find == "":
                raise PatchRejected(f"{e.path} already exists; use find/replace to change it")
        elif not (e.path.startswith(APP_PREFIX) and e.path.endswith(".py")):
            raise PatchRejected(f"{e.path}: only application code under collectionops/ or new regression tests "
                                "(tests/test_regression_*.py) may be changed; existing tests are read-only")
        if any(e.path.startswith(d) for d in FORBIDDEN_DIRS):
            raise PatchRejected(f"{e.path}: configuration changes require human review, not an agent patch")
        for pattern, why in FORBIDDEN_CODE:
            if pattern.search(e.replace) and not pattern.search(e.find):
                raise PatchRejected(f"{e.path}: replacement {why}")
        if e.find:
            if not target.is_file():
                raise PatchRejected(f"{e.path} does not exist")
            count = target.read_text().count(e.find)
            if count != 1:
                raise PatchRejected(f"{e.path}: 'find' text must occur exactly once (found {count} times)")
        elif not is_new_test:
            raise PatchRejected(f"{e.path}: 'find' is required when editing an existing file")
        out.append(e)
    return out


def apply(edits: list[Edit], root: Path) -> str:
    """Apply edits under root and return a unified diff (paths relative to root)."""
    originals: dict[str, str] = {}
    for e in edits:
        target = root / e.path
        before = target.read_text() if target.exists() else ""
        originals.setdefault(e.path, before)
        after = before.replace(e.find, e.replace, 1) if e.find else e.replace
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(after)
    chunks = []
    for path, before in originals.items():
        after = (root / path).read_text()
        chunks.extend(difflib.unified_diff(before.splitlines(keepends=True), after.splitlines(keepends=True),
                                           fromfile=f"a/{path}" if before else "/dev/null", tofile=f"b/{path}"))
    return "".join(chunks)
