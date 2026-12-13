"""Model access for the agent: one call = one recorded llm_calls row.

The conversation is kept in one provider-neutral shape (role + content blocks: text, tool_use,
tool_result), which is what the graph, the checkpoints and the tests see. Each provider adapter
translates it on the way in and out. Groq is the default provider (D38, `groq_llm.py`); Gemini (D37) and
Claude are optional.
There is no fallback from one provider to the other.

Claude design notes (DECISION_LOG D15, D22):
- Opus 5.5 rejects forced tool_choice, so tools use tool_choice=auto with strict schemas, and the
  final answer is constrained by output_config.format (JSON schema).
- Thinking stays on (it cannot be disabled on this model); its content is never stored or shown.
- Refusals fall back server-side when enabled; a refusal that survives is surfaced as an error.
- A per-organisation daily spend cap is checked before every call.
"""
import base64
import logging
import random
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Protocol

from sqlalchemy import func, select

from app.config import Settings, get_settings
from app.db import session_scope
from app.models import LlmCall

log = logging.getLogger("resolveiq.llm")

# USD per million tokens: (input, output, cache_read, cache_write). Unknown models are priced as the
# configured default and flagged in the log, never silently as zero.
PRICES = {
    "claude-opus-5-5": (4.0, 20.0, 0.20, 5.0),
    "claude-opus-5": (5.0, 25.0, 0.50, 6.25),
    "claude-opus-4-8": (5.0, 25.0, 0.50, 6.25),
    "claude-sonnet-5-5": (2.0, 10.0, 0.10, 2.5),
    "claude-sonnet-5": (2.0, 10.0, 0.20, 2.5),
    "scripted": (0.0, 0.0, 0.0, 0.0),  # ScriptedLLM in tests/deterministic evals: tokens counted, nothing billed
}


class LLMError(Exception):
    """The model call failed in a way the run cannot recover from (config, budget, API, refusal)."""


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0


@dataclass
class LLMResponse:
    content: list[dict]            # assistant content blocks, ready to append to the conversation
    stop_reason: str
    model: str
    usage: Usage = field(default_factory=Usage)


class LLM(Protocol):
    def create(self, *, system: str, messages: list[dict], tools: list[dict], output_schema: dict | None,
               max_tokens: int, model: str | None = None) -> LLMResponse: ...


def cost_usd(model: str, u: Usage, default_model: str, provider: str | None = None) -> Decimal:
    if not (u.input_tokens or u.output_tokens or u.cache_read_tokens or u.cache_write_tokens):
        return Decimal(0)
    s = get_settings()
    free_priced = None
    if model.startswith("gemini"):
        free_priced = (s.gemini_free_tier, s.gemini_price_in_per_mtok, s.gemini_price_out_per_mtok)
    elif provider == "groq" or (provider is None and s.ai_provider == "groq" and not model.startswith("claude")):
        free_priced = (s.groq_free_tier, s.groq_price_in_per_mtok, s.groq_price_out_per_mtok)
    if free_priced is not None:
        free, pin, pout = free_priced
        if free:
            return Decimal(0)     # free tier: the provider does not bill these calls (tokens are still recorded)
        total = ((u.input_tokens + u.cache_read_tokens) * pin + u.output_tokens * pout) / 1_000_000
        return Decimal(str(round(total, 6)))
    price = PRICES.get(model)
    if price is None:
        log.warning("unknown_model_price", extra={"model": model})
        price = PRICES.get(default_model, PRICES["claude-opus-5-5"])
    pin, pout, pread, pwrite = price
    total = (u.input_tokens * pin + u.output_tokens * pout + u.cache_read_tokens * pread
             + u.cache_write_tokens * pwrite) / 1_000_000
    return Decimal(str(round(total, 6)))


def _echo_blocks(blocks: list[dict]) -> list[dict]:
    """Prepare a response's content for the next request in the same conversation.

    After a mid-output refusal fallback, thinking and tool_use blocks before the last `fallback`
    block must not be echoed; the fallback block itself stays where it was.
    """
    last_fb = max((i for i, b in enumerate(blocks) if b.get("type") == "fallback"), default=-1)
    if last_fb < 0:
        return blocks
    drop = {"thinking", "redacted_thinking", "tool_use"}
    return [b for i, b in enumerate(blocks) if i >= last_fb or b.get("type") not in drop]


def _strip_private(messages: list[dict]) -> list[dict]:
    """Drop adapter-private fields (keys starting with "_", e.g. Gemini thought signatures)."""
    out = []
    for m in messages:
        c = m["content"]
        if isinstance(c, list):
            c = [{k: v for k, v in b.items() if not k.startswith("_")} for b in c]
        out.append({**m, "content": c})
    return out


class AnthropicLLM:
    def __init__(self, settings: Settings):
        if not settings.anthropic_api_key:
            raise LLMError("ANTHROPIC_API_KEY is not configured, so the agent cannot run in this environment.")
        import anthropic
        self.settings = settings
        self.client = anthropic.Anthropic(api_key=settings.anthropic_api_key, timeout=settings.anthropic_timeout_s,
                                          max_retries=settings.anthropic_max_retries)

    def create(self, *, system, messages, tools, output_schema, max_tokens, model=None) -> LLMResponse:
        import anthropic
        s = self.settings
        output_config: dict = {"effort": s.anthropic_effort}
        if output_schema is not None:
            output_config["format"] = {"type": "json_schema", "schema": output_schema}
        kwargs = dict(model=model or s.anthropic_model, max_tokens=max_tokens, system=system,
                      messages=_strip_private(messages),
                      output_config=output_config, cache_control={"type": "ephemeral"})
        if tools:
            kwargs.update(tools=tools, tool_choice={"type": "auto"})
        if s.anthropic_refusal_fallback:
            kwargs.update(betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        try:
            resp = self.client.beta.messages.create(**kwargs)
        except anthropic.APIStatusError as exc:
            raise LLMError(f"Claude API returned {exc.status_code}: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:  # includes timeouts, after the SDK's own retries
            raise LLMError(f"Could not reach the Claude API: {exc.__class__.__name__}") from exc
        u = resp.usage
        usage = Usage(u.input_tokens or 0, u.output_tokens or 0, u.cache_read_input_tokens or 0,
                      u.cache_creation_input_tokens or 0)
        blocks = [b.model_dump(mode="json", by_alias=True, exclude_none=True) for b in resp.content]
        return LLMResponse(_echo_blocks(blocks), resp.stop_reason or "end_turn", resp.model, usage)


# ---------------------------------------------------------------- Gemini (default provider, D37)

_REFUSAL_FINISH = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION", "IMAGE_SAFETY"}


def _text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return str(content)


def _sig(block: dict) -> dict:
    raw = block.get("_gemini_sig")
    return {"thought_signature": base64.b64decode(raw)} if raw else {}


def to_gemini_contents(messages: list[dict]) -> list:
    """Neutral conversation -> Gemini contents. Thinking blocks from another provider are dropped."""
    from google.genai import types
    names: dict[str, str] = {}
    contents = []
    for m in messages:
        role = "model" if m["role"] == "assistant" else "user"
        blocks = m["content"] if isinstance(m["content"], list) else [{"type": "text", "text": m["content"]}]
        parts = []
        for b in blocks:
            kind = b.get("type")
            if kind == "text" and b.get("text"):
                parts.append(types.Part(text=b["text"], **_sig(b)))
            elif kind == "tool_use":
                names[b["id"]] = b["name"]
                parts.append(types.Part(function_call=types.FunctionCall(id=b["id"], name=b["name"],
                                                                         args=b.get("input") or {}), **_sig(b)))
            elif kind == "tool_result":
                key = "error" if b.get("is_error") else "result"
                parts.append(types.Part(function_response=types.FunctionResponse(
                    id=b["tool_use_id"], name=names.get(b["tool_use_id"], "tool"),
                    response={key: _text_of(b.get("content"))})))
        if parts:
            contents.append(types.Content(role=role, parts=parts))
    return contents


def from_gemini_response(resp) -> tuple[list[dict], str]:
    """Gemini response -> neutral blocks and a stop reason. Thought parts are never kept."""
    if not resp.candidates:
        if resp.prompt_feedback and resp.prompt_feedback.block_reason:
            return [], "refusal"
        return [], "end_turn"
    cand = resp.candidates[0]
    blocks: list[dict] = []
    for part in (cand.content.parts if cand.content and cand.content.parts else []):
        if part.thought:
            continue
        sig = {"_gemini_sig": base64.b64encode(part.thought_signature).decode()} if part.thought_signature else {}
        if part.function_call:
            fc = part.function_call
            blocks.append({"type": "tool_use", "id": fc.id or f"gm_{uuid.uuid4().hex[:16]}", "name": fc.name,
                           "input": dict(fc.args or {}), **sig})
        elif part.text:
            blocks.append({"type": "text", "text": part.text, **sig})
    finish = str(cand.finish_reason.value if hasattr(cand.finish_reason, "value") else cand.finish_reason or "")
    if any(b["type"] == "tool_use" for b in blocks):
        return blocks, "tool_use"
    if finish == "MAX_TOKENS":
        return blocks, "max_tokens"
    if finish in _REFUSAL_FINISH:
        return blocks, "refusal"
    return blocks, "end_turn"


def _retry_delay_s(exc) -> float | None:
    """Server-suggested wait from a 429's RetryInfo, if present."""
    for d in (exc.details or {}).get("error", {}).get("details", []) if isinstance(exc.details, dict) else []:
        if str(d.get("@type", "")).endswith("RetryInfo") and (m := re.match(r"([\d.]+)s", d.get("retryDelay", ""))):
            return float(m.group(1))
    return None


def _daily_quota(exc) -> bool:
    text = str(exc.details or "") + str(exc.message or "")
    return "PerDay" in text or "per day" in text.lower()


class GeminiLLM:
    def __init__(self, settings: Settings):
        if not settings.gemini_api_key:
            raise LLMError("GEMINI_API_KEY is not configured, so the agent cannot run. Add it to backend/.env "
                           "(AI_PROVIDER=gemini) and restart the backend.")
        from google import genai
        from google.genai import types
        self.settings = settings
        self.client = genai.Client(api_key=settings.gemini_api_key, http_options=types.HttpOptions(
            timeout=int(settings.gemini_timeout_s * 1000),
            retry_options=types.HttpRetryOptions(attempts=1)))   # retries are ours: bounded and quota-aware

    def _config(self, system, tools, output_schema, max_tokens):
        from google.genai import types
        # automatic_continuation off: the SDK would otherwise send extra requests inside one call (quota, time).
        cfg = dict(system_instruction=system, max_output_tokens=max_tokens, automatic_continuation=False,
                   thinking_config=types.ThinkingConfig(thinking_level=self.settings.gemini_thinking_level))
        if tools:
            cfg["tools"] = [types.Tool(function_declarations=[
                types.FunctionDeclaration(name=t["name"], description=t["description"],
                                          parameters_json_schema=t["input_schema"]) for t in tools])]
            cfg["automatic_function_calling"] = types.AutomaticFunctionCallingConfig(disable=True)
            cfg["tool_config"] = types.ToolConfig(function_calling_config=types.FunctionCallingConfig(mode="AUTO"))
        if output_schema is not None:
            cfg["response_mime_type"] = "application/json"
            cfg["response_json_schema"] = output_schema
        return types.GenerateContentConfig(**cfg)

    def create(self, *, system, messages, tools, output_schema, max_tokens, model=None) -> LLMResponse:
        from google.genai import errors
        s = self.settings
        model = model or s.gemini_model
        config = self._config(system, tools, output_schema, max_tokens)
        contents = to_gemini_contents(messages)
        waited, attempt = 0.0, 0
        while True:
            try:
                resp = self.client.models.generate_content(model=model, contents=contents, config=config)
                break
            except errors.APIError as exc:
                code = exc.code or 0
                if code in (401, 403) or (code == 400 and "API key" in str(exc.message)):
                    raise LLMError("The Gemini API rejected GEMINI_API_KEY (invalid, expired or not permitted). "
                                   "Check the key in Google AI Studio and backend/.env.") from exc
                if code == 404:
                    raise LLMError(f"Gemini model '{model}' is not available to this key. Set GEMINI_MODEL to a "
                                   "Flash model listed in Google AI Studio.") from exc
                if code == 429 and _daily_quota(exc):
                    raise LLMError("The Gemini free-tier daily request quota for this key is used up. The agent "
                                   "will work again after the quota resets (midnight Pacific time).") from exc
                retryable = code == 429 or code >= 500
                delay = _retry_delay_s(exc) if code == 429 else None
                # Overload (503 "high demand") spikes last tens of seconds, so back off from 5 s: 5, 10, 20, 40.
                delay = delay if delay is not None else min(5 * 2 ** attempt, 40) + random.random()
                if not retryable or attempt >= s.gemini_max_retries or waited + delay > s.gemini_retry_max_wait_s:
                    what = "rate limit (free tier)" if code == 429 else f"error {code}"
                    raise LLMError(f"Gemini API {what}: {str(exc.message or exc.status)[:200]}") from exc
            except Exception as exc:  # timeouts and connection errors from the HTTP layer
                if exc.__class__.__module__.startswith(("httpx", "httpcore")) or isinstance(exc, TimeoutError):
                    delay = min(2 ** attempt * 2, 30)
                    if attempt >= s.gemini_max_retries or waited + delay > s.gemini_retry_max_wait_s:
                        raise LLMError(f"Could not reach the Gemini API: {exc.__class__.__name__}") from exc
                else:
                    raise
            log.warning("gemini_retry", extra={"attempt": attempt + 1, "delay_s": round(delay, 1), "model": model})
            time.sleep(delay)
            waited += delay
            attempt += 1
        blocks, stop = from_gemini_response(resp)
        u = resp.usage_metadata
        cached = (u.cached_content_token_count or 0) if u else 0
        usage = Usage(input_tokens=((u.prompt_token_count or 0) - cached) if u else 0,
                      output_tokens=((u.candidates_token_count or 0) + (u.thoughts_token_count or 0)) if u else 0,
                      cache_read_tokens=cached)
        return LLMResponse(blocks, stop, resp.model_version or model, usage)


class ScriptedLLM:
    """Deterministic stand-in for tests and the deterministic eval suite. Never used in production.

    `script` is a list of steps. A step is either an LLMResponse, or a callable that receives the
    conversation so far and returns one, so a scripted run can react to real tool results.
    """

    def __init__(self, script: list, model: str = "scripted"):
        self.script, self.model, self.calls = list(script), model, []

    def create(self, *, system, messages, tools, output_schema, max_tokens, model=None) -> LLMResponse:
        self.calls.append({"system": system, "messages": [dict(m) for m in messages],
                           "tools": [t["name"] for t in tools], "requested_model": model, "max_tokens": max_tokens})
        if not self.script:
            raise LLMError("ScriptedLLM ran out of scripted responses")
        step = self.script.pop(0)
        resp = step(messages) if callable(step) else step
        if isinstance(resp, Exception):
            raise resp
        return resp


_factory: Callable[[Settings], LLM] | None = None


def set_llm_factory(factory: Callable[[Settings], LLM] | None) -> None:
    """Tests and the eval runner swap in a scripted model here."""
    global _factory
    _factory = factory


def get_llm(settings: Settings | None = None) -> LLM:
    settings = settings or get_settings()
    if _factory:
        return _factory(settings)
    if settings.ai_provider == "groq":
        from app.agent.groq_llm import GroqLLM
        return GroqLLM(settings)
    return GeminiLLM(settings) if settings.ai_provider == "gemini" else AnthropicLLM(settings)


def spent_today(db, org_id) -> Decimal:
    start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return db.scalar(select(func.coalesce(func.sum(LlmCall.cost_usd), 0)).where(
        LlmCall.org_id == org_id, LlmCall.created_at >= start)) or Decimal(0)


def call(llm: LLM, *, org_id, issue_id, run_id, purpose: str, system: str, messages: list[dict], tools: list[dict],
         output_schema: dict | None, max_tokens: int = 16000, model: str | None = None) -> LLMResponse:
    """Budget check, model call, and an llm_calls row whatever happens."""
    settings = get_settings()
    with session_scope() as db:
        spent = spent_today(db, org_id)
    if spent >= Decimal(str(settings.org_daily_llm_budget_usd)):
        raise LLMError(f"Daily model budget for this organisation (${settings.org_daily_llm_budget_usd:.2f}) is "
                       "used up. The agent will be available again tomorrow, or an admin can raise the limit.")
    started = time.perf_counter()
    error, resp = None, None
    try:
        resp = llm.create(system=system, messages=messages, tools=tools, output_schema=output_schema,
                          max_tokens=max_tokens, model=model)
        if resp.stop_reason == "refusal":
            error = "The model declined this request (refusal) and no fallback model completed it."
    except LLMError as exc:
        error = str(exc)
    latency = int((time.perf_counter() - started) * 1000)
    model = resp.model if resp else (model or settings.routine_model)
    usage = resp.usage if resp else Usage()
    with session_scope() as db:
        db.add(LlmCall(org_id=org_id, run_id=run_id, issue_id=issue_id, purpose=purpose, model=model,
                       input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
                       cache_read_tokens=usage.cache_read_tokens, cache_write_tokens=usage.cache_write_tokens,
                       cost_usd=cost_usd(model, usage, settings.anthropic_model, settings.ai_provider), latency_ms=latency,
                       stop_reason=resp.stop_reason if resp else None, error=error))
    log.info("llm_call", extra={"purpose": purpose, "model": model, "latency_ms": latency,
                                "input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens,
                                "error": error})
    if error:
        raise LLMError(error)
    return resp
