"""Groq adapter (D38): translation, rate limiting and error handling, without calling the real API.

The SDK client is replaced by a stub returning real `groq` response types or raising real `groq` errors,
so the code under test is the production adapter. Real-API checks are in `scripts/ai_smoke.py`.
"""
import json

import groq
import httpx
import pytest
from groq.types.chat import ChatCompletion

from app.agent import groq_llm, llm
from app.config import get_settings

URL = "https://api.groq.com/openai/v1/chat/completions"
TOOLS = [{"name": "search_application_logs", "description": "Search logs", "strict": True,
          "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"],
                           "additionalProperties": False}},
         {"name": "query_readonly_database", "description": "SQL", "strict": True,
          "input_schema": {"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"],
                           "additionalProperties": False}}]
SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"],
          "additionalProperties": False}
HEADERS = {"x-ratelimit-limit-requests": "1000", "x-ratelimit-limit-tokens": "8000",
           "x-ratelimit-remaining-requests": "990", "x-ratelimit-remaining-tokens": "7000",
           "x-ratelimit-reset-requests": "2m59.5s", "x-ratelimit-reset-tokens": "7.66s"}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def completion(content=None, calls=(), finish="stop", prompt=900, out=120, cached=0):
    return ChatCompletion.model_validate({
        "id": "c", "object": "chat.completion", "created": 0, "model": "openai/gpt-oss-120b",
        "choices": [{"index": 0, "finish_reason": finish, "message": {
            "role": "assistant", "content": content,
            "tool_calls": [{"id": cid, "type": "function", "function": {"name": n, "arguments": a}}
                           for cid, n, a in calls] or None}}],
        "usage": {"prompt_tokens": prompt, "completion_tokens": out, "total_tokens": prompt + out,
                  "prompt_tokens_details": {"cached_tokens": cached}}})


def status_error(cls, code, message, headers=None, err_code=None):
    resp = httpx.Response(code, headers=headers or {}, request=httpx.Request("POST", URL))
    return cls(message, response=resp, body={"error": {"message": message, "code": err_code}})


class Stub:
    def __init__(self, outcomes):
        self.outcomes, self.sent = list(outcomes), []


def adapter(outcomes, clock=None, **over):
    s = get_settings().model_copy(update={"groq_api_key": "test-groq-key", "groq_max_retries": 2,
                                          "groq_retry_max_wait_s": 30.0, "groq_rpm": 30, "groq_tpm": 8000,
                                          "groq_fallback_model": "", **over})
    clock = clock or Clock()
    slept = []

    def sleep(d):
        slept.append(round(d, 2))
        clock.t += d
    g = groq_llm.GroqLLM(s, limiter=groq_llm.RateLimiter(clock), sleep=sleep)
    stub = Stub(outcomes)

    def send(kwargs):
        stub.sent.append(kwargs)
        out = stub.outcomes.pop(0)
        if isinstance(out, Exception):
            raise out
        return out, HEADERS
    g._send = send
    return g, stub, slept


def ask(g, messages=None, tools=TOOLS, schema=SCHEMA):
    return g.create(system="sys", messages=messages or [{"role": "user", "content": "look"}], tools=tools,
                    output_schema=schema, max_tokens=16000)


def test_missing_key_is_an_explicit_error_naming_groq():
    with pytest.raises(llm.LLMError, match="GROQ_API_KEY is not configured"):
        groq_llm.GroqLLM(get_settings().model_copy(update={"groq_api_key": ""}))


def test_parallel_tool_calls_then_submitted_outcome_over_sequential_rounds():
    g, stub, _ = adapter([
        completion(calls=[("t1", "search_application_logs", '{"query": "aggregation"}'),
                          ("t2", "query_readonly_database", '{"sql": "select 1"}')], finish="tool_calls"),
        completion(calls=[("t3", "query_readonly_database", '{"sql": "select 2"}')], finish="tool_calls"),
        completion(calls=[("t4", "submit_outcome", '{"answer": "double counting"}')], finish="tool_calls"),
    ])
    r1 = ask(g)
    assert r1.stop_reason == "tool_use"
    assert [(b["id"], b["name"], b["input"]) for b in r1.content] == [
        ("t1", "search_application_logs", {"query": "aggregation"}), ("t2", "query_readonly_database", {"sql": "select 1"})]

    convo = [{"role": "user", "content": "look"}, {"role": "assistant", "content": r1.content},
             {"role": "user", "content": [
                 {"type": "tool_result", "tool_use_id": "t1", "content": "L" * 5000, "is_error": False},
                 {"type": "tool_result", "tool_use_id": "t2", "content": "denied", "is_error": True},
                 {"type": "text", "text": "budget note"}]}]
    r2 = ask(g, convo)
    assert r2.stop_reason == "tool_use" and r2.content[0]["name"] == "query_readonly_database"

    convo += [{"role": "assistant", "content": r2.content},
              {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t3", "content": "2 rows",
                                            "is_error": False}]}]
    r3 = ask(g, convo)
    assert r3.stop_reason == "end_turn"
    assert json.loads(r3.content[0]["text"]) == {"answer": "double counting"}   # outcome JSON, as the graph expects

    sent = stub.sent[1]["messages"]
    assert [m["role"] for m in sent] == ["system", "user", "assistant", "tool", "tool", "user"]
    assert [c["id"] for c in sent[2]["tool_calls"]] == ["t1", "t2"]
    assert sent[3]["tool_call_id"] == "t1" and sent[3]["content"] == "L" * 5000   # latest results in full
    assert sent[4]["content"] == "ERROR: denied" and sent[5]["content"] == "budget note"
    third = stub.sent[2]["messages"]
    assert "more characters not repeated here" in third[3]["content"]           # older result clipped
    assert len(third[3]["content"]) < 1700
    assert third[-1] == {"role": "tool", "tool_call_id": "t3", "content": "2 rows"}

    kw = stub.sent[0]
    names = [t["function"]["name"] for t in kw["tools"]]
    assert names == ["search_application_logs", "query_readonly_database", "submit_outcome"]
    assert kw["tools"][-1]["function"]["parameters"] == SCHEMA and "response_format" not in kw
    assert kw["tool_choice"] == "auto" and kw["include_reasoning"] is False
    assert kw["max_completion_tokens"] == 4096                                   # capped for TPM
    assert "submit_outcome" in kw["messages"][0]["content"]


def test_outcome_submitted_alongside_tools_waits_for_the_tools():
    blocks, stop = groq_llm.from_completion(completion(calls=[
        ("a", "search_application_logs", '{"query": "x"}'), ("b", "submit_outcome", '{"answer": "early"}')]))
    assert stop == "tool_use" and [b["name"] for b in blocks] == ["search_application_logs"]


def test_malformed_tool_arguments_reach_input_validation_not_a_crash():
    blocks, stop = groq_llm.from_completion(completion(calls=[("a", "search_application_logs", "{not json")]))
    assert stop == "tool_use" and blocks[0]["input"] == {}


def test_without_tools_the_schema_is_enforced_in_strict_mode():
    g, stub, _ = adapter([completion(content='{"answer": "prd"}')])
    r = ask(g, tools=[])
    assert r.content[0]["text"] == '{"answer": "prd"}'
    rf = stub.sent[0]["response_format"]
    assert rf["type"] == "json_schema" and rf["json_schema"]["strict"] is True and "tools" not in stub.sent[0]


@pytest.mark.parametrize("finish,stop", [("length", "max_tokens"), ("stop", "end_turn")])
def test_finish_reasons(finish, stop):
    assert groq_llm.from_completion(completion(content="x", finish=finish))[1] == stop


def test_usage_separates_cached_tokens_and_free_tier_costs_nothing():
    g, _, _ = adapter([completion(content="{}", prompt=1000, out=50, cached=400)])
    r = ask(g, tools=[])
    assert (r.usage.input_tokens, r.usage.cache_read_tokens, r.usage.output_tokens) == (600, 400, 50)
    assert llm.cost_usd("openai/gpt-oss-120b", r.usage, "claude-sonnet-5-5", "groq") == 0


def test_429_honours_retry_after_then_succeeds():
    limited = status_error(groq.RateLimitError, 429, "Rate limit reached for model `openai/gpt-oss-120b` on "
                           "tokens per minute (TPM): Limit 8000, Used 7900, Requested 900.",
                           headers={"retry-after": "3"})
    g, stub, slept = adapter([limited, completion(content="{}")])
    ask(g, tools=[])
    assert slept == [3.0] and len(stub.sent) == 2


def test_daily_quota_fails_fast_and_is_remembered():
    daily = status_error(groq.RateLimitError, 429, "Rate limit reached for model `openai/gpt-oss-120b` on "
                         "requests per day (RPD): Limit 1000, Used 1000.", headers={"retry-after": "3600"})
    g, stub, slept = adapter([daily])
    with pytest.raises(groq_llm.DailyQuotaExhausted, match="daily quota"):
        ask(g, tools=[])
    assert slept == []
    with pytest.raises(groq_llm.DailyQuotaExhausted):      # not sent again until the quota resets
        ask(g, tools=[])
    assert len(stub.sent) == 1


def test_daily_quota_falls_back_to_the_configured_same_provider_model():
    daily = status_error(groq.RateLimitError, 429, "on tokens per day (TPD): Limit 200000, Used 200000.")
    g, stub, _ = adapter([daily, completion(content='{"answer": "ok"}')], groq_fallback_model="openai/gpt-oss-20b")
    r = ask(g, tools=[])
    assert [k["model"] for k in stub.sent] == ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]
    assert r.content[0]["text"] == '{"answer": "ok"}'


def test_overload_is_retried_with_bounded_backoff():
    busy = status_error(groq.InternalServerError, 503, "Service unavailable")
    g, stub, slept = adapter([busy, busy, busy, busy])
    with pytest.raises(llm.LLMError, match="Groq API error 503"):
        ask(g, tools=[])
    assert len(stub.sent) == 3 and len(slept) == 2            # 1 attempt + groq_max_retries (2)


def test_malformed_tool_call_is_retried_once():
    bad = status_error(groq.BadRequestError, 400, "Failed to call a function.", err_code="tool_use_failed")
    g, stub, _ = adapter([bad, completion(calls=[("x", "search_application_logs", '{"query": "q"}')])])
    assert ask(g).stop_reason == "tool_use"
    g, stub, _ = adapter([bad, bad, completion(content="{}")])
    with pytest.raises(llm.LLMError, match="malformed tool call twice"):
        ask(g)
    assert len(stub.sent) == 2


@pytest.mark.parametrize("err,match", [
    (status_error(groq.AuthenticationError, 401, "Invalid API Key"), "rejected GROQ_API_KEY"),
    (status_error(groq.NotFoundError, 404, "The model does not exist", err_code="model_not_found"), "not available"),
    (status_error(groq.APIStatusError, 413, "Request too large for model"), "larger than the Groq"),
])
def test_unrecoverable_errors_are_not_retried_and_hide_the_key(err, match):
    g, stub, slept = adapter([err])
    with pytest.raises(llm.LLMError, match=match) as exc:
        ask(g, tools=[])
    assert slept == [] and len(stub.sent) == 1 and "test-groq-key" not in str(exc.value)


def test_timeouts_are_retried_then_reported():
    t = groq.APITimeoutError(request=httpx.Request("POST", URL))
    g, stub, _ = adapter([t, t, t])
    with pytest.raises(llm.LLMError, match="Could not reach the Groq API: APITimeoutError"):
        ask(g, tools=[])
    assert len(stub.sent) == 3


def test_limiter_waits_for_token_budget_and_learns_from_headers():
    clock = Clock()
    lim = groq_llm.RateLimiter(clock)
    lim.record_send("m", 5000)
    assert lim.wait_needed("m", 2000, rpm=30, tpm=8000) == 0
    assert lim.wait_needed("m", 4000, rpm=30, tpm=8000) == pytest.approx(60)    # must wait for the first to age out
    clock.t += 30
    assert lim.wait_needed("m", 4000, rpm=30, tpm=8000) == pytest.approx(30)
    with pytest.raises(groq_llm.RequestTooLarge):
        lim.wait_needed("m", 9000, rpm=30, tpm=8000)
    clock.t += 40   # earlier sends aged out locally; now the server says 100 tokens remain for 7.5 s
    info = lim.learn("m", {"x-ratelimit-limit-tokens": "6000", "x-ratelimit-remaining-tokens": "100",
                           "x-ratelimit-reset-tokens": "7.5s", "x-ratelimit-limit-requests": "1000"})
    assert info["tpm"] == 6000 and info["rpd"] == 1000
    assert lim.wait_needed("m", 2000, rpm=30, tpm=8000) == pytest.approx(7.5)
    with pytest.raises(groq_llm.RequestTooLarge, match="6000"):                 # learned TPM replaces config
        lim.wait_needed("m", 7000, rpm=30, tpm=8000)


def test_limiter_enforces_requests_per_minute():
    clock = Clock()
    lim = groq_llm.RateLimiter(clock)
    for _ in range(3):
        lim.record_send("m", 10)
        clock.t += 1
    assert lim.wait_needed("m", 10, rpm=3, tpm=8000) == pytest.approx(57)


def test_waits_beyond_the_budget_fail_visibly_instead_of_hanging():
    g, stub, slept = adapter([completion(content="{}")], groq_tpm=3000, groq_retry_max_wait_s=5.0)
    g.limiter.record_send("openai/gpt-oss-120b", 2500)
    with pytest.raises(llm.LLMError, match="over the 5 s budget"):
        ask(g, messages=[{"role": "user", "content": "x" * 300}], tools=[])
    assert stub.sent == []


@pytest.mark.parametrize("text,seconds", [("7.66s", 7.66), ("2m59.56s", 179.56), ("1h2m3s", 3723), ("250ms", 0.25),
                                          ("3", 3.0), (None, None)])
def test_reset_header_parsing(text, seconds):
    got = groq_llm._parse_duration(text)
    assert got == (pytest.approx(seconds) if seconds is not None else None)


def test_provider_selection_has_no_cross_provider_fallback():
    s = get_settings().model_copy(update={"ai_provider": "groq", "groq_api_key": "", "gemini_api_key": "g",
                                          "anthropic_api_key": "would-cost-money"})
    with pytest.raises(llm.LLMError, match="GROQ_API_KEY"):
        llm.get_llm(s)
