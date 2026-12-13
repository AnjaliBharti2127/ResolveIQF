"""Groq adapter (default provider, D38): openai/gpt-oss-120b through the official `groq` SDK.

The agent's conversation stays in the provider-neutral block format (text, tool_use, tool_result). This
module translates it to OpenAI-style chat messages and back.

- Tool calls: every registry tool is a function; automatic execution does not exist in this SDK, so every
  call goes back through `agent/policy.py`. Several tool calls in one reply are kept, in order.
- Structured outcome: Groq does not combine structured outputs with tool use, so when tools are offered the
  outcome schema is given as one more function, `submit_outcome`. Calling it ends the turn and its
  arguments become the outcome JSON. Without tools, `response_format` uses the schema in strict mode.
- Rate limits are applied before sending (requests and tokens per minute, requests per day) and learned
  from the server's x-ratelimit headers. 429s honour `retry-after`. Daily quota, per-minute limits, an
  oversized request, server overload, malformed tool calls and timeouts are told apart.
- Model reasoning is not requested (`include_reasoning=False`) and nothing of it is stored.
"""
from __future__ import annotations

import json
import logging
import random
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field

from app.agent.llm import LLMError, LLMResponse, Usage
from app.config import Settings

log = logging.getLogger("resolveiq.llm")

SUBMIT_TOOL = "submit_outcome"
SUBMIT_NOTE = ("\n\nWhen you have finished using tools for this turn, call the `submit_outcome` function once, on "
               "its own, with your final outcome as its arguments. Do not write the outcome as plain text.")
CHARS_PER_TOKEN = 3.2      # conservative estimate for JSON-heavy prompts; corrected by real usage afterwards


FATAL_KINDS = {"fatal", "daily", "auth", "unavailable", "too_large"}   # retrying cannot help


class DailyQuotaExhausted(LLMError):
    pass


class RequestTooLarge(LLMError):
    pass


# ---------------------------------------------------------------- rate limiting

def _parse_duration(text: str | None) -> float | None:
    """Groq reset headers look like '7.66s', '2m59.56s' or '1h2m3s'."""
    if not text:
        return None
    total, matched = 0.0, False
    for num, unit in re.findall(r"([\d.]+)(ms|h|m|s)", text):
        matched = True
        total += float(num) * {"h": 3600, "m": 60, "s": 1, "ms": 0.001}[unit]
    if matched:
        return total
    try:
        return float(text)
    except ValueError:
        return None


@dataclass
class _ModelWindow:
    requests: deque = field(default_factory=deque)          # send times in the last minute
    tokens: deque = field(default_factory=deque)            # (send time, estimated tokens)
    tpm: int | None = None                                   # learned from x-ratelimit-limit-tokens
    rpd: int | None = None                                   # learned from x-ratelimit-limit-requests
    remaining_tokens: int | None = None
    tokens_reset_at: float = 0.0
    remaining_requests: int | None = None
    requests_reset_at: float = 0.0
    daily_exhausted_until: float = 0.0


class RateLimiter:
    """Per-model client-side limits for one process (the API process runs the job worker).

    Configured RPM/TPM are the starting point; the server's headers are the truth once seen. A request is
    delayed until it fits, within the caller's wait budget, never sent knowing it will be refused.
    """

    def __init__(self, clock=time.monotonic):
        self.clock, self.lock, self.models = clock, threading.Lock(), {}

    def _w(self, model: str) -> _ModelWindow:
        return self.models.setdefault(model, _ModelWindow())

    def wait_needed(self, model: str, est_tokens: int, rpm: int, tpm: int) -> float:
        """Seconds to wait before `est_tokens` may be sent. Raises if it can never fit."""
        now = self.clock()
        with self.lock:
            w = self._w(model)
            if w.daily_exhausted_until > now:
                raise DailyQuotaExhausted(f"The Groq daily quota for {model} is used up (resets in "
                                          f"{int(w.daily_exhausted_until - now)} s).")
            while w.requests and now - w.requests[0] >= 60:
                w.requests.popleft()
            while w.tokens and now - w.tokens[0][0] >= 60:
                w.tokens.popleft()
            limit = w.tpm or tpm
            if est_tokens > limit:
                raise RequestTooLarge(f"This request needs about {est_tokens} tokens, more than the {limit} "
                                      f"tokens-per-minute limit for {model}.")
            waits = [0.0]
            if len(w.requests) >= rpm:
                waits.append(60 - (now - w.requests[0]))
            used = sum(t for _, t in w.tokens)
            if used + est_tokens > limit:
                freed, need = 0, used + est_tokens - limit
                for ts, t in w.tokens:
                    freed += t
                    if freed >= need:
                        waits.append(60 - (now - ts))
                        break
            if w.remaining_tokens is not None and w.tokens_reset_at > now and w.remaining_tokens < est_tokens:
                waits.append(w.tokens_reset_at - now)
            if w.remaining_requests == 0 and w.requests_reset_at > now:
                raise DailyQuotaExhausted(f"The Groq daily request quota for {model} is used up (resets in "
                                          f"{int(w.requests_reset_at - now)} s).")
            return max(waits)

    def record_send(self, model: str, est_tokens: int) -> None:
        now = self.clock()
        with self.lock:
            w = self._w(model)
            w.requests.append(now)
            w.tokens.append((now, est_tokens))

    def correct(self, model: str, est_tokens: int, actual_tokens: int) -> None:
        """Replace the latest estimate with the tokens the server reported."""
        with self.lock:
            w = self._w(model)
            for i in range(len(w.tokens) - 1, -1, -1):
                ts, t = w.tokens[i]
                if t == est_tokens:
                    w.tokens[i] = (ts, actual_tokens)
                    break

    def learn(self, model: str, headers) -> dict:
        now, h = self.clock(), {k.lower(): v for k, v in (headers or {}).items()}
        info = {}
        with self.lock:
            w = self._w(model)
            for key, attr in (("x-ratelimit-limit-tokens", "tpm"), ("x-ratelimit-limit-requests", "rpd"),
                              ("x-ratelimit-remaining-tokens", "remaining_tokens"),
                              ("x-ratelimit-remaining-requests", "remaining_requests")):
                if h.get(key, "").isdigit():
                    setattr(w, attr, int(h[key]))
                    info[attr] = int(h[key])
            if (d := _parse_duration(h.get("x-ratelimit-reset-tokens"))) is not None:
                w.tokens_reset_at = now + d
            if (d := _parse_duration(h.get("x-ratelimit-reset-requests"))) is not None:
                w.requests_reset_at = now + d
        return info

    def mark_daily_exhausted(self, model: str, seconds: float) -> None:
        with self.lock:
            self._w(model).daily_exhausted_until = self.clock() + max(seconds, 60)

    def snapshot(self, model: str) -> dict:
        w = self._w(model)
        return {"tpm": w.tpm, "rpd": w.rpd, "remaining_tokens": w.remaining_tokens,
                "remaining_requests": w.remaining_requests}


LIMITER = RateLimiter()


# ---------------------------------------------------------------- translation

def _text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return str(content)


def _clip(text: str, limit: int) -> str:
    if limit <= 0 or len(text) <= limit:
        return text
    return text[:limit] + f"\n[... {len(text) - limit} more characters not repeated here; the full output is " \
                          "recorded as evidence on this issue]"


def to_openai_messages(system: str, messages: list[dict], old_result_chars: int) -> list[dict]:
    """Neutral conversation -> chat messages. Tool results before the latest assistant turn are clipped."""
    last_assistant = max((i for i, m in enumerate(messages) if m["role"] == "assistant"), default=-1)
    out: list[dict] = [{"role": "system", "content": system}]
    for i, m in enumerate(messages):
        content = m["content"]
        if m["role"] == "assistant":
            blocks = content if isinstance(content, list) else [{"type": "text", "text": content}]
            text = "\n".join(b["text"] for b in blocks if b.get("type") == "text" and b.get("text"))
            calls = [{"id": b["id"], "type": "function",
                      "function": {"name": b["name"], "arguments": json.dumps(b.get("input") or {})}}
                     for b in blocks if b.get("type") == "tool_use"]
            msg: dict = {"role": "assistant", "content": text or None}
            if calls:
                msg["tool_calls"] = calls
            if text or calls:
                out.append(msg)
            continue
        if isinstance(content, str):
            out.append({"role": "user", "content": content})
            continue
        texts = []
        for b in content:
            if b.get("type") == "tool_result":
                body = _text_of(b.get("content"))
                if i < last_assistant:
                    body = _clip(body, old_result_chars)
                if b.get("is_error"):
                    body = f"ERROR: {body}"
                out.append({"role": "tool", "tool_call_id": b["tool_use_id"], "content": body})
            elif b.get("type") == "text" and b.get("text"):
                texts.append(b["text"])
        if texts:
            out.append({"role": "user", "content": "\n\n".join(texts)})
    return out


def to_openai_tools(tools: list[dict], output_schema: dict | None) -> list[dict]:
    fns = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                             "parameters": t["input_schema"]}} for t in tools]
    if tools and output_schema is not None:
        fns.append({"type": "function", "function": {
            "name": SUBMIT_TOOL, "description": "Return the final outcome of this turn. Call it alone, once, "
                                                 "after you have finished using the other tools.",
            "parameters": output_schema}})
    return fns


def from_completion(completion) -> tuple[list[dict], str]:
    choice = completion.choices[0]
    msg, finish = choice.message, choice.finish_reason or ""
    calls = list(msg.tool_calls or [])
    real = [c for c in calls if c.function.name != SUBMIT_TOOL]
    submit = [c for c in calls if c.function.name == SUBMIT_TOOL]
    blocks: list[dict] = []
    if real:   # tools first; an outcome submitted alongside them is premature and dropped
        if msg.content:
            blocks.append({"type": "text", "text": msg.content})
        for c in real:
            try:
                args = json.loads(c.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}    # the tool's own input validation rejects it and the model sees why
            blocks.append({"type": "tool_use", "id": c.id, "name": c.function.name,
                           "input": args if isinstance(args, dict) else {}})
        return blocks, "tool_use"
    if submit:
        return [{"type": "text", "text": submit[0].function.arguments or "{}"}], "end_turn"
    if msg.content:
        blocks.append({"type": "text", "text": msg.content})
    if finish == "length":
        return blocks, "max_tokens"
    if finish == "content_filter":
        return blocks, "refusal"
    return blocks, "end_turn"


def estimate_tokens(messages: list[dict], tools: list[dict], response_format: dict | None, max_out: int) -> int:
    chars = len(json.dumps(messages)) + len(json.dumps(tools)) + len(json.dumps(response_format or {}))
    return int(chars / CHARS_PER_TOKEN) + min(max_out, 1500)   # expected output, not the whole cap


# ---------------------------------------------------------------- errors

def _error_info(exc) -> tuple[int, str, dict]:
    code = getattr(exc, "status_code", 0) or 0
    body = getattr(exc, "body", None)
    err = body.get("error", body) if isinstance(body, dict) else {}
    message = str((err or {}).get("message") or getattr(exc, "message", "") or exc)
    headers = dict(getattr(getattr(exc, "response", None), "headers", {}) or {})
    return code, message, {"err": err or {}, "headers": headers}


def _is_daily(message: str) -> bool:
    m = message.lower()
    return "per day" in m or "(tpd)" in m or "(rpd)" in m


# ---------------------------------------------------------------- adapter

class GroqLLM:
    def __init__(self, settings: Settings, limiter: RateLimiter | None = None, sleep=time.sleep):
        if not settings.groq_api_key:
            raise LLMError("GROQ_API_KEY is not configured, so the agent cannot run. Add it to backend/.env "
                           "(AI_PROVIDER=groq) and restart the backend.")
        import groq
        self.settings, self.limiter, self.sleep = settings, limiter or LIMITER, sleep
        self.client = groq.Groq(api_key=settings.groq_api_key, timeout=settings.groq_timeout_s, max_retries=0)

    def _send(self, kwargs: dict):
        raw = self.client.chat.completions.with_raw_response.create(**kwargs)
        return raw.parse(), raw.headers

    def create(self, *, system, messages, tools, output_schema, max_tokens, model=None) -> LLMResponse:
        s = self.settings
        primary = model or s.groq_model
        candidates = [primary] + ([s.groq_fallback_model] if s.groq_fallback_model
                                  and s.groq_fallback_model != primary else [])
        last: LLMError | None = None
        for m in candidates:
            try:
                return self._create_on(m, system, messages, tools, output_schema, max_tokens)
            except (DailyQuotaExhausted, _ModelUnavailable) as exc:
                last = exc if isinstance(exc, LLMError) else LLMError(str(exc))
                if m != candidates[-1]:
                    log.warning("groq_fallback", extra={"from_model": m, "to_model": candidates[-1],
                                                        "reason": type(exc).__name__})
        raise last  # type: ignore[misc]

    def _create_on(self, model, system, messages, tools, output_schema, max_tokens) -> LLMResponse:
        s = self.settings
        max_out = min(max_tokens, s.groq_max_output_tokens)
        sys_text = system + (SUBMIT_NOTE if tools and output_schema is not None else "")
        chat = to_openai_messages(sys_text, messages, s.groq_old_tool_result_chars)
        fns = to_openai_tools(tools, output_schema)
        kwargs: dict = dict(model=model, messages=chat, max_completion_tokens=max_out,
                            reasoning_effort=s.groq_reasoning_effort, include_reasoning=False)
        response_format = None
        if fns:
            kwargs.update(tools=fns, tool_choice="auto", parallel_tool_calls=True)
        elif output_schema is not None:
            response_format = {"type": "json_schema",
                               "json_schema": {"name": "outcome", "schema": output_schema, "strict": True}}
            kwargs["response_format"] = response_format
        est = estimate_tokens(chat, fns, response_format, max_out)

        waited, attempt, malformed_retried = 0.0, 0, False
        while True:
            delay = self.limiter.wait_needed(model, est, s.groq_rpm, s.groq_tpm)
            if delay > 0:
                if waited + delay > s.groq_retry_max_wait_s:
                    raise LLMError(f"Groq rate limit for {model}: the next request would have to wait "
                                   f"{delay:.0f} s, over the {s.groq_retry_max_wait_s:.0f} s budget. Retry shortly.")
                log.info("groq_rate_wait", extra={"model": model, "delay_s": round(delay, 1), "est_tokens": est})
                self.sleep(delay)
                waited += delay
                continue
            self.limiter.record_send(model, est)
            try:
                completion, headers = self._send(kwargs)
                break
            except Exception as exc:  # classified below; anything unrecognised is re-raised
                kind, retry_in = self._classify(exc, model)
                if kind == "overloaded":
                    retry_in = min(2 * 2 ** attempt, 20) + random.random()     # 2, 4, 8 ... seconds
                if kind in FATAL_KINDS or (kind == "malformed" and malformed_retried) \
                        or attempt >= s.groq_max_retries:
                    raise self._final_error(exc, model, kind) from exc
                malformed_retried = malformed_retried or kind == "malformed"
                if waited + retry_in > s.groq_retry_max_wait_s:
                    raise self._final_error(exc, model, kind) from exc
                log.warning("groq_retry", extra={"model": model, "kind": kind, "attempt": attempt + 1,
                                                 "delay_s": round(retry_in, 1)})
                self.sleep(retry_in)
                waited += retry_in
                attempt += 1

        info = self.limiter.learn(model, headers)
        u = completion.usage
        cached = (getattr(getattr(u, "prompt_tokens_details", None), "cached_tokens", 0) or 0) if u else 0
        usage = Usage(input_tokens=((u.prompt_tokens or 0) - cached) if u else 0,
                      output_tokens=(u.completion_tokens or 0) if u else 0, cache_read_tokens=cached)
        self.limiter.correct(model, est, (usage.input_tokens + usage.output_tokens) or est)
        log.info("groq_limits", extra={"model": model, **info})
        blocks, stop = from_completion(completion)
        return LLMResponse(blocks, stop, completion.model or model, usage)

    def _classify(self, exc, model) -> tuple[str, float]:
        import groq
        if isinstance(exc, (groq.APITimeoutError, groq.APIConnectionError)):
            return "timeout", 2.0 + random.random()
        if not isinstance(exc, groq.APIStatusError):
            raise exc
        code, message, extra = _error_info(exc)
        retry_after = _parse_duration(extra["headers"].get("retry-after"))
        if code == 429:
            if _is_daily(message):
                self.limiter.mark_daily_exhausted(model, retry_after or _parse_duration(
                    extra["headers"].get("x-ratelimit-reset-requests")) or 3600)
                return "daily", 0
            if m := re.search(r"Limit (\d+)", message):
                if "(TPM)" in message or "tokens per minute" in message.lower():
                    self.limiter.models.setdefault(model, _ModelWindow()).tpm = int(m.group(1))
            hint = re.search(r"try again in ([\dhms.]+)", message)
            return "rate_limited", retry_after or _parse_duration(hint.group(1) if hint else None) or 5.0
        if code == 413 or "request too large" in message.lower():
            return "too_large", 0
        if code == 400 and extra["err"].get("code") == "tool_use_failed":
            return "malformed", 0.5
        if code in (401, 403):
            return "auth", 0
        if code == 404 or extra["err"].get("code") == "model_not_found":
            return "unavailable", 0
        if code in (498, 500, 502, 503, 504):
            return "overloaded", 0
        return "fatal", 0

    def _final_error(self, exc, model, kind) -> LLMError:
        code, message, _ = _error_info(exc)
        short = message[:200]
        if kind == "daily":
            return DailyQuotaExhausted(f"The Groq free-tier daily quota for {model} is used up: {short}")
        if kind == "auth":
            return LLMError("The Groq API rejected GROQ_API_KEY (invalid or revoked). Check the key in the Groq "
                            "console and backend/.env.")
        if kind == "unavailable":
            return _ModelUnavailable(f"Groq model '{model}' is not available to this key. Set GROQ_MODEL to a "
                                     "model listed by `python -m scripts.ai_smoke`.")
        if kind == "too_large":
            return RequestTooLarge(f"The request is larger than the Groq tokens-per-minute limit for {model}: "
                                   f"{short}")
        if kind == "timeout":
            return LLMError(f"Could not reach the Groq API: {exc.__class__.__name__}")
        if kind == "rate_limited":
            return LLMError(f"Groq rate limit (free tier) for {model}: {short}")
        if kind == "malformed":
            return LLMError(f"The model produced a malformed tool call twice in a row: {short}")
        return LLMError(f"Groq API error {code}: {short}")


class _ModelUnavailable(LLMError):
    pass
