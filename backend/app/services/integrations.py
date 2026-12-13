"""Live integration checks: is each external dependency actually reachable and usable, not merely configured?

States: not_configured (no settings), configured (settings present, check not possible), verified (a real call
succeeded), unavailable (a real call failed; `detail` says why). Checks are cheap reads: no tokens are spent,
nothing is written. Results are cached briefly so page loads do not hammer the providers. Details never contain
credentials.
"""
import os
import threading
import time
from datetime import UTC, datetime

import httpx
from sqlalchemy import text

from app.config import Settings, get_settings
from app.db import session_scope

CACHE_S = 60
_cache: dict = {}
_lock = threading.Lock()


def _result(state: str, detail: str, **extra) -> dict:
    return {"state": state, "detail": detail, **extra}


def check_database() -> dict:
    try:
        with session_scope() as db:
            n = db.execute(text("SELECT count(*) FROM schema_migrations")).scalar_one()
        return _result("verified", f"{n} migrations applied")
    except Exception as exc:  # report, don't hide
        return _result("unavailable", f"database error: {exc.__class__.__name__}")


def check_claude(s: Settings, transport: httpx.BaseTransport | None = None) -> dict:
    if not s.anthropic_api_key:
        return _result("not_configured", "ANTHROPIC_API_KEY is not set; agent runs fail with an explicit error")
    base = os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/")
    models = {}
    try:
        with httpx.Client(base_url=base, timeout=8, transport=transport, headers={
                "x-api-key": s.anthropic_api_key, "anthropic-version": "2023-06-01"}) as c:
            for role, model in (("routine", s.anthropic_model), ("hard", s.anthropic_model_hard)):
                r = c.get(f"/v1/models/{model}")
                if r.status_code in (401, 403):
                    return _result("unavailable", f"the API key was rejected (HTTP {r.status_code})")
                models[role] = {"id": model, "available": r.status_code == 200, "http": r.status_code}
    except httpx.HTTPError as exc:
        return _result("unavailable", f"cannot reach the Claude API: {exc.__class__.__name__}")
    missing = [f"{m['id']} ({role})" for role, m in models.items() if not m["available"]]
    if missing:
        return _result("unavailable", f"model not available to this key: {', '.join(missing)}", models=models)
    return _result("verified", f"key accepted; {s.anthropic_model} and {s.anthropic_model_hard} available",
                   models=models)


GEMINI_BASE = "https://generativelanguage.googleapis.com"


def check_gemini(s: Settings, transport: httpx.BaseTransport | None = None) -> dict:
    """Model metadata lookups only: no generation request, so no free-tier quota is spent."""
    if not s.gemini_api_key:
        return _result("not_configured", "GEMINI_API_KEY is not set; agent runs fail with an explicit error",
                       provider="gemini")
    models = {}
    try:
        with httpx.Client(base_url=GEMINI_BASE, timeout=8, transport=transport,
                          headers={"x-goog-api-key": s.gemini_api_key}) as c:
            for role, model in (("routine", s.routine_model), ("hard", s.hard_model)):
                if role == "hard" and model == s.routine_model:
                    models[role] = models["routine"]
                    continue
                r = c.get(f"/v1beta/models/{model}")
                if r.status_code in (401, 403) or (r.status_code == 400 and "API key" in r.text):
                    return _result("unavailable", f"the API key was rejected (HTTP {r.status_code})",
                                   provider="gemini")
                models[role] = {"id": model, "available": r.status_code == 200, "http": r.status_code}
    except httpx.HTTPError as exc:
        return _result("unavailable", f"cannot reach the Gemini API: {exc.__class__.__name__}", provider="gemini")
    missing = sorted({f"{m['id']} ({role})" for role, m in models.items() if not m["available"]})
    if missing:
        return _result("unavailable", f"model not available to this key: {', '.join(missing)}", models=models,
                       provider="gemini")
    names = s.routine_model if s.routine_model == s.hard_model else f"{s.routine_model} and {s.hard_model}"
    return _result("verified", f"key accepted; {names} available", models=models, provider="gemini")


GROQ_BASE = "https://api.groq.com"


def check_groq(s: Settings, transport: httpx.BaseTransport | None = None) -> dict:
    """Model metadata lookups only (GET /models/{id}): no completion, so no tokens are spent."""
    if not s.groq_api_key:
        return _result("not_configured", "GROQ_API_KEY is not set; agent runs fail with an explicit error",
                       provider="groq")
    wanted = [("routine", s.routine_model), ("hard", s.hard_model)]
    if s.groq_fallback_model:
        wanted.append(("fallback", s.groq_fallback_model))
    models: dict = {}
    try:
        with httpx.Client(base_url=GROQ_BASE, timeout=8, transport=transport,
                          headers={"Authorization": f"Bearer {s.groq_api_key}"}) as c:
            for role, model in wanted:
                if seen := next((v for v in models.values() if v["id"] == model), None):
                    models[role] = seen
                    continue
                r = c.get(f"/openai/v1/models/{model}")
                if r.status_code in (401, 403):
                    return _result("unavailable", f"the API key was rejected (HTTP {r.status_code})", provider="groq")
                models[role] = {"id": model, "available": r.status_code == 200, "http": r.status_code}
    except httpx.HTTPError as exc:
        return _result("unavailable", f"cannot reach the Groq API: {exc.__class__.__name__}", provider="groq")
    missing = sorted({f"{m['id']} ({role})" for role, m in models.items() if not m["available"]})
    if missing:
        return _result("unavailable", f"model not available to this key: {', '.join(missing)}", models=models,
                       provider="groq")
    names = ", ".join(sorted({m["id"] for m in models.values()}))
    return _result("verified", f"key accepted; {names} available", models=models, provider="groq")


def check_ai(s: Settings, transport: httpx.BaseTransport | None = None) -> dict:
    """The configured provider only. There is no fallback, so the other providers are not checked."""
    if s.ai_provider == "groq":
        return check_groq(s, transport)
    if s.ai_provider == "gemini":
        return check_gemini(s, transport)
    return {**check_claude(s, transport), "provider": "anthropic"}


def check_github(s: Settings, transport: httpx.BaseTransport | None = None) -> dict:
    if not (s.github_token and s.github_repo):
        return _result("not_configured", "RESOLVEIQ_GITHUB_TOKEN and GITHUB_REPO are not both set; "
                                         "approved fixes stay as reviewed diffs")
    try:
        with httpx.Client(base_url="https://api.github.com", timeout=8, transport=transport, headers={
                "Authorization": f"Bearer {s.github_token}", "Accept": "application/vnd.github+json"}) as c:
            r = c.get(f"/repos/{s.github_repo}")
            if r.status_code != 200:
                return _result("unavailable", f"repository {s.github_repo} not accessible (HTTP {r.status_code})")
            push = (r.json().get("permissions") or {}).get("push")
            b = c.get(f"/repos/{s.github_repo}/branches/{s.github_base_branch}")
            if b.status_code != 200:
                return _result("unavailable", f"base branch {s.github_base_branch} not found (HTTP {b.status_code})")
    except httpx.HTTPError as exc:
        return _result("unavailable", f"cannot reach GitHub: {exc.__class__.__name__}")
    if push is False:
        return _result("unavailable", f"the token cannot push to {s.github_repo}; pull requests would fail")
    return _result("verified", f"{s.github_repo} reachable, base branch {s.github_base_branch} exists")


def check_sandbox(s: Settings, transport: httpx.BaseTransport | None = None) -> dict:
    if s.sandbox_mode == "disabled":
        return _result("not_configured", "patch testing is switched off on this server")
    if s.sandbox_mode == "local":
        from app.tools.registry import ToolError
        from app.tools.runner_client import LocalRunner
        try:
            level = LocalRunner(s).isolation
        except ToolError as exc:
            return _result("unavailable", str(exc))
        state = "verified" if level == "jail" else "unavailable"
        return _result(state, f"local runner, isolation: {level}", isolation=level)
    try:
        with httpx.Client(timeout=8, transport=transport) as c:
            h = c.get(s.sandbox_runner_url.rstrip("/") + "/health").json()
    except (httpx.HTTPError, ValueError) as exc:
        return _result("unavailable", f"cannot reach the runner: {exc.__class__.__name__}")
    if h.get("jail"):
        return _result("verified", "remote runner reachable, isolation: jail", isolation="jail")
    weaker = "netns" if h.get("netns") else "process"
    if h.get("allow_no_netns"):
        return _result("unavailable", f"remote runner reachable but only {weaker} isolation is available",
                       isolation=weaker)
    return _result("unavailable", "remote runner reachable but refuses to run patches: no jail isolation")


def check_auth(s: Settings, transport: httpx.BaseTransport | None = None) -> dict:
    if s.auth_mode == "dev":
        return _result("configured", "development sign-in (seeded users); not for production")
    if s.supabase_jwt_secret and not s.supabase_url:
        return _result("configured", "Supabase tokens verified with a shared secret; no endpoint to check")
    try:
        with httpx.Client(timeout=8, transport=transport) as c:
            r = c.get(s.supabase_url.rstrip("/") + "/auth/v1/.well-known/jwks.json")
        if r.status_code == 200 and r.json().get("keys") is not None:
            return _result("verified", "Supabase signing keys reachable")
        return _result("unavailable", f"Supabase JWKS returned HTTP {r.status_code}")
    except (httpx.HTTPError, ValueError) as exc:
        return _result("unavailable", f"cannot reach Supabase: {exc.__class__.__name__}")


def check_all(refresh: bool = False) -> dict:
    with _lock:
        if not refresh and _cache and time.monotonic() - _cache["at"] < CACHE_S:
            return _cache["value"]
    s = get_settings()
    value = {"checked_at": datetime.now(UTC).isoformat(),
             "integrations": {"database": check_database(), "ai": check_ai(s), "github": check_github(s),
                              "sandbox": check_sandbox(s), "auth": check_auth(s)}}
    with _lock:
        _cache.update(at=time.monotonic(), value=value)
    return value
