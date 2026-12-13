"""Gemini adapter (D37): conversation translation and error handling, without calling the real API.

The adapter's client is replaced by a stub that returns SDK response objects or raises SDK errors, so
the translation and retry code under test is the production code. Real-API runs are in the live eval.
"""
import pytest
from google.genai import errors, types

from app.agent import llm
from app.config import get_settings


def _settings(**over):
    return get_settings().model_copy(update={"gemini_api_key": "test-gem-key", "gemini_max_retries": 2,
                                             "gemini_retry_max_wait_s": 5.0, **over})


class StubModels:
    def __init__(self, outcomes):
        self.outcomes, self.calls = list(outcomes), []

    def generate_content(self, *, model, contents, config):
        self.calls.append({"model": model, "contents": contents, "config": config})
        out = self.outcomes.pop(0)
        if isinstance(out, Exception):
            raise out
        return out


def _adapter(outcomes, **over):
    g = llm.GeminiLLM(_settings(**over))
    g.client = type("C", (), {"models": StubModels(outcomes)})()
    return g


def _resp(parts, finish="STOP", prompt=100, out=20, thoughts=30):
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(role="model", parts=parts), finish_reason=finish)],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=prompt, candidates_token_count=out, thoughts_token_count=thoughts),
        model_version="gemini-3.8-flash")


def _api_error(code, status, message, details=None):
    return errors.APIError(code, {"error": {"code": code, "status": status, "message": message,
                                            "details": details or []}})


TOOLS = [{"name": "search_logs", "description": "Search logs", "strict": True,
          "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"],
                           "additionalProperties": False}}]
SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]}


def test_missing_key_is_an_explicit_error_naming_gemini():
    with pytest.raises(llm.LLMError, match="GEMINI_API_KEY is not configured"):
        llm.GeminiLLM(_settings(gemini_api_key=""))


def test_tool_call_round_trip_keeps_ids_names_and_thought_signatures():
    sig = b"\x01\x02opaque"
    g = _adapter([
        _resp([types.Part(thought=True, text="private reasoning"),
               types.Part(function_call=types.FunctionCall(id="c1", name="search_logs", args={"query": "rbac"}),
                          thought_signature=sig)]),
        _resp([types.Part(text='{"answer": "done"}')]),
    ])
    first = g.create(system="sys", messages=[{"role": "user", "content": "look"}], tools=TOOLS,
                     output_schema=SCHEMA, max_tokens=1000)
    assert first.stop_reason == "tool_use"
    assert [b["type"] for b in first.content] == ["tool_use"]           # the thought part is never kept
    assert "private reasoning" not in str(first.content)
    assert first.content[0]["input"] == {"query": "rbac"} and first.content[0]["id"] == "c1"
    assert first.usage.input_tokens == 100 and first.usage.output_tokens == 50   # thinking billed as output

    convo = [{"role": "user", "content": "look"}, {"role": "assistant", "content": first.content},
             {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "c1", "content": "3 lines",
                                           "is_error": False}]}]
    second = g.create(system="sys", messages=convo, tools=TOOLS, output_schema=SCHEMA, max_tokens=1000)
    assert second.stop_reason == "end_turn" and second.content[0]["text"] == '{"answer": "done"}'

    sent = g.client.models.calls[1]
    contents, config = sent["contents"], sent["config"]
    assert [c.role for c in contents] == ["user", "model", "user"]
    call_part = contents[1].parts[0]
    assert call_part.function_call.name == "search_logs" and call_part.thought_signature == sig
    fr = contents[2].parts[0].function_response
    assert (fr.id, fr.name, fr.response) == ("c1", "search_logs", {"result": "3 lines"})
    assert config.system_instruction == "sys" and config.response_json_schema == SCHEMA
    assert config.automatic_function_calling.disable is True              # every call goes through policy
    assert config.tools[0].function_declarations[0].parameters_json_schema == TOOLS[0]["input_schema"]


def test_failed_tool_results_are_sent_as_errors():
    contents = llm.to_gemini_contents([
        {"role": "assistant", "content": [{"type": "tool_use", "id": "x", "name": "read_file", "input": {}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "x", "content": "denied",
                                      "is_error": True}]}])
    assert contents[1].parts[0].function_response.response == {"error": "denied"}


def test_claude_history_blocks_are_dropped_and_private_fields_never_reach_claude():
    msgs = [{"role": "assistant", "content": [{"type": "thinking", "thinking": "", "signature": "s"},
                                              {"type": "text", "text": "hi", "_gemini_sig": "AQI="}]}]
    assert len(llm.to_gemini_contents(msgs)[0].parts) == 1
    assert llm._strip_private(msgs)[0]["content"][1] == {"type": "text", "text": "hi"}


@pytest.mark.parametrize("finish,stop", [("MAX_TOKENS", "max_tokens"), ("SAFETY", "refusal"),
                                         ("PROHIBITED_CONTENT", "refusal"), ("STOP", "end_turn")])
def test_finish_reasons_map_to_the_graph_stop_reasons(finish, stop):
    blocks, got = llm.from_gemini_response(_resp([types.Part(text="x")], finish=finish))
    assert got == stop


def test_blocked_prompt_is_a_refusal():
    resp = types.GenerateContentResponse(prompt_feedback=types.GenerateContentResponsePromptFeedback(
        block_reason="SAFETY"))
    assert llm.from_gemini_response(resp) == ([], "refusal")


def test_rate_limit_is_retried_with_the_server_delay_then_succeeds(monkeypatch):
    slept = []
    monkeypatch.setattr(llm.time, "sleep", slept.append)
    limited = _api_error(429, "RESOURCE_EXHAUSTED", "Quota exceeded for requests per minute", [
        {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "1.5s"}])
    g = _adapter([limited, _resp([types.Part(text="ok")])])
    r = g.create(system="s", messages=[{"role": "user", "content": "hi"}], tools=[], output_schema=None,
                 max_tokens=10)
    assert r.content[0]["text"] == "ok" and slept == [1.5]


def test_retries_are_bounded(monkeypatch):
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    busy = _api_error(503, "UNAVAILABLE", "The model is overloaded")
    g = _adapter([busy, busy, busy, busy], gemini_retry_max_wait_s=1000.0)
    with pytest.raises(llm.LLMError, match="Gemini API error 503"):
        g.create(system="s", messages=[{"role": "user", "content": "hi"}], tools=[], output_schema=None,
                 max_tokens=10)
    assert len(g.client.models.calls) == 3          # 1 attempt + gemini_max_retries (2)
    # the total wait budget also bounds retries, whatever the attempt count
    g = _adapter([busy, busy, busy, busy], gemini_max_retries=10, gemini_retry_max_wait_s=5.0)
    with pytest.raises(llm.LLMError):
        g.create(system="s", messages=[{"role": "user", "content": "hi"}], tools=[], output_schema=None,
                 max_tokens=10)
    assert len(g.client.models.calls) <= 3


def test_daily_quota_fails_fast_without_retrying(monkeypatch):
    monkeypatch.setattr(llm.time, "sleep", lambda s: pytest.fail("must not wait for a daily quota"))
    daily = _api_error(429, "RESOURCE_EXHAUSTED", "Quota exceeded", [
        {"@type": "type.googleapis.com/google.rpc.QuotaFailure",
         "violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}])
    g = _adapter([daily])
    with pytest.raises(llm.LLMError, match="daily request quota"):
        g.create(system="s", messages=[{"role": "user", "content": "hi"}], tools=[], output_schema=None,
                 max_tokens=10)


@pytest.mark.parametrize("err,match", [
    (_api_error(400, "INVALID_ARGUMENT", "API key not valid. Please pass a valid API key."), "rejected GEMINI_API_KEY"),
    (_api_error(403, "PERMISSION_DENIED", "denied"), "rejected GEMINI_API_KEY"),
    (_api_error(404, "NOT_FOUND", "models/x is not found"), "is not available to this key"),
])
def test_credential_and_model_errors_are_not_retried_and_hide_the_key(err, match, monkeypatch):
    monkeypatch.setattr(llm.time, "sleep", lambda s: pytest.fail("must not retry"))
    g = _adapter([err])
    with pytest.raises(llm.LLMError, match=match) as exc:
        g.create(system="s", messages=[{"role": "user", "content": "hi"}], tools=[], output_schema=None,
                 max_tokens=10)
    assert "test-gem-key" not in str(exc.value)


def test_timeouts_are_retried_then_reported(monkeypatch):
    import httpx
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    g = _adapter([httpx.ReadTimeout("slow"), httpx.ReadTimeout("slow"), httpx.ReadTimeout("slow")])
    with pytest.raises(llm.LLMError, match="Could not reach the Gemini API: ReadTimeout"):
        g.create(system="s", messages=[{"role": "user", "content": "hi"}], tools=[], output_schema=None,
                 max_tokens=10)


def test_free_tier_calls_are_recorded_at_zero_cost_with_their_tokens():
    u = llm.Usage(input_tokens=1000, output_tokens=500)
    assert llm.cost_usd("gemini-3.8-flash", u, "claude-sonnet-5-5") == 0
    assert llm.cost_usd("claude-sonnet-5-5", u, "claude-sonnet-5-5") > 0


def test_provider_selection_has_no_cross_provider_fallback():
    s = _settings(ai_provider="gemini", gemini_api_key="", anthropic_api_key="would-cost-money")
    with pytest.raises(llm.LLMError, match="GEMINI_API_KEY"):
        llm.get_llm(s)
    assert isinstance(llm.get_llm(_settings(ai_provider="gemini")), llm.GeminiLLM)
