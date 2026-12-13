"""Read-only investigation tools against the CollectionOps sandbox.

All of them operate on real sandbox artefacts: the JSON-lines log file, the running app (in-process,
read-only database handle), the SQLite database and the source tree.
"""
import json
import re
import sqlite3
import sys
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from app.config import REPO_ROOT
from app.tools.registry import ToolContext, ToolError, ToolResult, ToolSpec, register

SANDBOX_ROOT = REPO_ROOT / "sandbox" / "collectionops"
LOG_FILE = SANDBOX_ROOT / "logs" / "app.log"
DB_FILE = SANDBOX_ROOT / "data" / "collectionops.db"
READABLE_DIRS = ("collectionops/", "tests/")
READABLE_SUFFIXES = (".py", ".json", ".ini")
_build_lock = threading.Lock()


def _import_sandbox():
    if str(SANDBOX_ROOT) not in sys.path:
        sys.path.insert(0, str(SANDBOX_ROOT))


def ensure_sandbox_data() -> Path:
    """The demo DB is generated deterministically (not committed). Build it on first use."""
    with _build_lock:
        if not DB_FILE.exists():
            _import_sandbox()
            from collectionops.seed import build_database
            build_database(DB_FILE)
    return DB_FILE


def _trim(value, limit: int = 6000):
    text = json.dumps(value, default=str)
    if len(text) <= limit:
        return value
    return {"truncated": True, "preview": text[:limit]}


# ---------------------------------------------------------------- logs
class LogSearch(BaseModel):
    text: str | None = Field(None, description="Case-insensitive substring to match anywhere in the log line")
    level: Literal["ERROR", "WARNING", "INFO"] | None = None
    service: str | None = Field(None, description="e.g. dashboard, reconciliation, dialer, messaging, worklist")
    event: str | None = Field(None, description="Exact event name, e.g. reconciliation_mismatch")
    since: str | None = Field(None, description="ISO timestamp lower bound (UTC)")
    until: str | None = Field(None, description="ISO timestamp upper bound (UTC)")
    limit: int = Field(30, ge=1, le=50)


def search_application_logs(ctx: ToolContext, args: LogSearch) -> ToolResult:
    if not LOG_FILE.exists():
        raise ToolError("Application log file not found")
    matches, counts, scanned = [], {}, 0
    needle = args.text.lower() if args.text else None
    for line in LOG_FILE.open():
        scanned += 1
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if args.level and rec.get("level") != args.level:
            continue
        if args.service and rec.get("service") != args.service:
            continue
        if args.event and rec.get("event") != args.event:
            continue
        if args.since and rec.get("ts", "") < args.since:
            continue
        if args.until and rec.get("ts", "") > args.until:
            continue
        if needle and needle not in line.lower():
            continue
        counts[rec.get("event")] = counts.get(rec.get("event"), 0) + 1
        matches.append(rec)
    shown = matches[-args.limit:]
    summary = f"Log search {args.model_dump(exclude_none=True, exclude={'limit'})}: {len(matches)} matching lines"
    if counts:
        summary += " (" + ", ".join(f"{k}×{v}" for k, v in sorted(counts.items(), key=lambda x: -x[1])[:5]) + ")"
    return ToolResult({"total_matches": len(matches), "lines_scanned": scanned, "counts_by_event": counts,
                       "lines": shown, "note": "most recent matches shown" if len(matches) > len(shown) else None},
                      summary)


register(ToolSpec(
    name="search_application_logs",
    description="Search CollectionOps application logs (JSON lines: ts, level, service, event, fields). "
                "Use to find errors, warnings, reconciliation results, blocked calls and message failures.",
    input_model=LogSearch, risk="read", handler=search_application_logs, timeout_s=10))


# ---------------------------------------------------------------- API
API_ALLOWLIST = {
    "/api/health": set(),
    "/api/dashboard/summary": {"date"},
    "/api/dashboard/by-agent": {"date"},
    "/api/agents/productivity": {"date"},
    "/api/transactions": {"date", "status", "limit"},
    "/api/calls/eligibility": {"customer_id", "at"},
    "/api/messages/delivery": {"date"},
}


class QueryParam(BaseModel):
    name: str
    value: str


class ApiInspect(BaseModel):
    path: Literal[tuple(API_ALLOWLIST)] = Field(description="GET endpoint to call")  # type: ignore[valid-type]
    params: list[QueryParam] = Field(default_factory=list, description="Query parameters")


@lru_cache
def _sandbox_client():
    _import_sandbox()
    from fastapi.testclient import TestClient

    from collectionops.app import create_app
    return TestClient(create_app(ensure_sandbox_data(), log_path=None, readonly=True))


def inspect_api_response(ctx: ToolContext, args: ApiInspect) -> ToolResult:
    allowed = API_ALLOWLIST[args.path]
    params = {}
    for p in args.params:
        if p.name not in allowed:
            raise ToolError(f"Parameter '{p.name}' is not allowed for {args.path}; allowed: {sorted(allowed)}")
        params[p.name] = p.value
    started = time.perf_counter()
    response = _sandbox_client().get(args.path, params=params)
    elapsed = int((time.perf_counter() - started) * 1000)
    try:
        body = response.json()
    except ValueError:
        body = response.text[:2000]
    summary = f"GET {args.path} {params or ''} → HTTP {response.status_code}"
    if isinstance(body, dict):
        scalars = {k: v for k, v in body.items() if isinstance(v, (int, float, str, bool)) and k != "currency"}
        if scalars:
            summary += " " + json.dumps(scalars)[:300]
    return ToolResult({"status_code": response.status_code, "elapsed_ms": elapsed, "body": _trim(body)}, summary)


register(ToolSpec(
    name="inspect_api_response",
    description="Call a read-only CollectionOps REST endpoint and return the real response. Endpoints: "
                + ", ".join(f"{k} (params: {', '.join(sorted(v)) or 'none'})" for k, v in API_ALLOWLIST.items())
                + ". Dates are YYYY-MM-DD business dates; demo data covers 2026-12-07..2026-12-11.",
    input_model=ApiInspect, risk="read", handler=inspect_api_response, timeout_s=15))


# ---------------------------------------------------------------- read-only SQL
READABLE_COLUMNS = {
    "agents": None,  # None = all columns
    "transactions": None,
    "calls": None,
    "message_deliveries": None,
    "customers": {"id", "name", "timezone", "days_past_due", "outstanding_paise", "whatsapp_opt_out"},
    "sqlite_master": None,
}
DB_SCHEMA_HINT = ("agents(id, name, team, active); customers(id, name, timezone, days_past_due, outstanding_paise, "
                  "whatsapp_opt_out) [phone is not readable]; transactions(id, customer_id, agent_id, amount_paise, "
                  "status SUCCESS|REVERSED|FAILED, received_at UTC ISO, business_date YYYY-MM-DD IST, channel); "
                  "calls(id, agent_id, customer_id, started_at, business_date, disposition, handle_seconds, setup_ms); "
                  "message_deliveries(id, customer_id, template, sent_at, business_date, status)")


class SqlQuery(BaseModel):
    sql: str = Field(max_length=2000, description="A single SELECT statement (SQLite dialect)")
    purpose: str = Field(max_length=300, description="What this query is meant to verify")


def _authorizer(action, arg1, arg2, dbname, source):
    if action == sqlite3.SQLITE_SELECT:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ:
        table, column = arg1, arg2
        if table not in READABLE_COLUMNS:
            return sqlite3.SQLITE_DENY
        cols = READABLE_COLUMNS[table]
        return sqlite3.SQLITE_OK if cols is None or column in cols else sqlite3.SQLITE_IGNORE  # → NULL
    if action == sqlite3.SQLITE_FUNCTION:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY  # INSERT, UPDATE, DELETE, PRAGMA, ATTACH, CREATE, ...


def run_readonly_sql(sql: str, *, max_rows: int = 100, max_ms: int = 2000) -> dict:
    statement = sql.strip().rstrip(";")
    if ";" in statement:
        raise ToolError("Only a single statement is allowed")
    conn = sqlite3.connect(f"file:{ensure_sandbox_data()}?mode=ro", uri=True)
    try:
        conn.execute("PRAGMA query_only = ON")
        conn.set_authorizer(_authorizer)
        deadline = time.monotonic() + max_ms / 1000
        conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10_000)
        try:
            cur = conn.execute(statement)
            rows = cur.fetchmany(max_rows + 1)
        except sqlite3.DatabaseError as exc:
            msg = str(exc)
            if "not authorized" in msg:
                msg = "not authorized: only SELECT on approved tables is permitted"
            elif "interrupted" in msg:
                msg = f"query exceeded {max_ms} ms and was aborted"
            raise ToolError(f"SQL error: {msg}") from exc
        columns = [d[0] for d in cur.description or []]
        return {"columns": columns, "rows": [list(r) for r in rows[:max_rows]], "row_count": min(len(rows), max_rows),
                "truncated": len(rows) > max_rows}
    finally:
        conn.close()


def query_readonly_database(ctx: ToolContext, args: SqlQuery) -> ToolResult:
    result = run_readonly_sql(args.sql)
    preview = result["rows"][:3]
    return ToolResult({**result, "purpose": args.purpose},
                      f"SQL ({args.purpose}): {result['row_count']} rows; first rows {json.dumps(preview, default=str)[:300]}")


register(ToolSpec(
    name="query_readonly_database",
    description="Run one read-only SELECT against the CollectionOps database to verify numbers or records. "
                f"Schema: {DB_SCHEMA_HINT}. Writes, PRAGMA and ATTACH are rejected by the database engine.",
    input_model=SqlQuery, risk="read", handler=query_readonly_database, timeout_s=10))


# ---------------------------------------------------------------- source code
def _confined(path: str) -> Path:
    if not path or path.startswith("/") or ".." in Path(path).parts or "\\" in path:
        raise ToolError(f"Path not allowed: {path!r}")
    if not (path.startswith(READABLE_DIRS) or path == "pytest.ini") or not path.endswith(READABLE_SUFFIXES):
        raise ToolError(f"Path not allowed: {path!r}. Readable: {READABLE_DIRS} files ending in {READABLE_SUFFIXES}")
    target = (SANDBOX_ROOT / path).resolve()
    if SANDBOX_ROOT.resolve() not in target.parents:
        raise ToolError(f"Path escapes the sandbox: {path!r}")
    return target


def _source_files():
    for d in READABLE_DIRS:
        for p in sorted((SANDBOX_ROOT / d).rglob("*")):
            if p.is_file() and p.suffix in READABLE_SUFFIXES and "__pycache__" not in p.parts:
                yield p


class CodeSearch(BaseModel):
    pattern: str = Field(max_length=200, description="Regular expression (Python syntax) or plain text")
    path_prefix: str | None = Field(None, description="Limit to files under this prefix, e.g. collectionops/services/")


def search_source_code(ctx: ToolContext, args: CodeSearch) -> ToolResult:
    try:
        rx = re.compile(args.pattern, re.IGNORECASE)
    except re.error:
        rx = re.compile(re.escape(args.pattern), re.IGNORECASE)
    hits = []
    for p in _source_files():
        rel = p.relative_to(SANDBOX_ROOT).as_posix()
        if args.path_prefix and not rel.startswith(args.path_prefix):
            continue
        for n, line in enumerate(p.read_text().splitlines(), 1):
            if rx.search(line):
                hits.append({"file": rel, "line": n, "text": line.strip()[:200]})
                if len(hits) >= 40:
                    break
    files = sorted({h["file"] for h in hits})
    return ToolResult({"matches": hits, "truncated": len(hits) >= 40},
                      f"Code search /{args.pattern}/: {len(hits)} matches in {', '.join(files[:5]) or 'no files'}")


register(ToolSpec(
    name="search_source_code",
    description="Search the CollectionOps source (collectionops/ and tests/) for a pattern. Returns file:line matches.",
    input_model=CodeSearch, risk="read", handler=search_source_code, timeout_s=10))


class FileRead(BaseModel):
    path: str = Field(description="Relative path, e.g. collectionops/services/dashboard.py")
    start_line: int | None = Field(None, ge=1)
    end_line: int | None = Field(None, ge=1)


def read_source_file(ctx: ToolContext, args: FileRead) -> ToolResult:
    target = _confined(args.path)
    if not target.is_file():
        raise ToolError(f"File not found: {args.path}")
    lines = target.read_text().splitlines()
    start = (args.start_line or 1) - 1
    end = min(args.end_line or len(lines), start + 300)
    numbered = "\n".join(f"{i + 1:4d}  {lines[i]}" for i in range(start, min(end, len(lines))))
    return ToolResult({"path": args.path, "total_lines": len(lines), "start_line": start + 1, "content": numbered},
                      f"Read {args.path} lines {start + 1}-{min(end, len(lines))} of {len(lines)}")


register(ToolSpec(
    name="read_source_file",
    description="Read a CollectionOps source, config or test file with line numbers (max 300 lines per call).",
    input_model=FileRead, risk="read", handler=read_source_file, timeout_s=5))
