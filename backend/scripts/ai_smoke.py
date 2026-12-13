"""Real-API smoke test for the configured model provider. Uses a handful of small requests.

    python -m scripts.ai_smoke                      # provider check: models, limits, tool calls, structured output
    python -m scripts.ai_smoke --issue NW-1         # also retry an existing issue through the running backend

Reads the key from backend/.env (never prints it). Every result printed comes from the live API; a failed
step is reported as failed and the exit code is non-zero.
"""
from __future__ import annotations

import argparse
import json
import sys
import time

from app.config import get_settings

TOOL = {"name": "lookup_business_rule", "description": "Look up a business rule by its id and return its text.",
        "input_schema": {"type": "object", "properties": {"rule_id": {"type": "string"}}, "required": ["rule_id"],
                         "additionalProperties": False}}
SCHEMA = {"type": "object", "properties": {"rule_id": {"type": "string"}, "allowed": {"type": "boolean"},
                                           "reason": {"type": "string"}},
          "required": ["rule_id", "allowed", "reason"], "additionalProperties": False}
RULE_TEXT = "BR-COLL-002 (current): outbound collection calls are allowed between 09:00 and 19:00 local time."


def _step(name: str, fn) -> bool:
    started = time.perf_counter()
    try:
        detail = fn()
        print(f"  PASS  {name} ({(time.perf_counter() - started):.1f}s) {detail}")
        return True
    except Exception as exc:
        print(f"  FAIL  {name} ({(time.perf_counter() - started):.1f}s) {type(exc).__name__}: {str(exc)[:300]}")
        return False


def groq_checks(s) -> list[bool]:
    import groq

    from app.agent.groq_llm import GroqLLM
    client = groq.Groq(api_key=s.groq_api_key, timeout=s.groq_timeout_s, max_retries=0)
    results = []

    def models():
        ids = sorted(m.id for m in client.models.list().data if getattr(m, "active", True))
        wanted = [s.groq_model] + ([s.groq_fallback_model] if s.groq_fallback_model else [])
        missing = [m for m in wanted if m not in ids]
        if missing:
            raise RuntimeError(f"not available to this key: {missing}. Available: {ids}")
        oss = [m for m in ids if "gpt-oss" in m]
        return f"configured model(s) available; gpt-oss models: {oss}"
    results.append(_step("list models (no tokens used)", models))

    def limits():
        raw = client.chat.completions.with_raw_response.create(
            model=s.groq_model, messages=[{"role": "user", "content": "Reply with OK."}],
            max_completion_tokens=64, reasoning_effort="low", include_reasoning=False)
        h, c = raw.headers, raw.parse()
        keys = ["x-ratelimit-limit-requests", "x-ratelimit-remaining-requests", "x-ratelimit-limit-tokens",
                "x-ratelimit-remaining-tokens", "x-ratelimit-reset-requests", "x-ratelimit-reset-tokens"]
        got = {k.replace("x-ratelimit-", ""): h.get(k) for k in keys}
        return (f"reply={c.choices[0].message.content!r} tokens={c.usage.prompt_tokens}+{c.usage.completion_tokens} "
                f"limits (requests are per day, tokens per minute): {json.dumps(got)}")
    results.append(_step("one tiny completion + rate-limit headers", limits))

    adapter = GroqLLM(s)

    def tool_round_trip():
        convo = [{"role": "user", "content": "May an agent call a borrower at 19:30? Check rule BR-COLL-002 first."}]
        r1 = adapter.create(system="You answer questions about business rules. Always look rules up.",
                            messages=convo, tools=[TOOL], output_schema=SCHEMA, max_tokens=2048)
        calls = [b for b in r1.content if b["type"] == "tool_use"]
        if r1.stop_reason != "tool_use" or not calls:
            raise RuntimeError(f"expected a tool call, got stop={r1.stop_reason} content={r1.content}")
        convo += [{"role": "assistant", "content": r1.content},
                  {"role": "user", "content": [{"type": "tool_result", "tool_use_id": c["id"], "content": RULE_TEXT,
                                                "is_error": False} for c in calls]}]
        r2 = adapter.create(system="You answer questions about business rules. Always look rules up.",
                            messages=convo, tools=[TOOL], output_schema=SCHEMA, max_tokens=2048)
        if r2.stop_reason != "end_turn":
            raise RuntimeError(f"expected the submitted outcome, got stop={r2.stop_reason} content={r2.content}")
        outcome = json.loads(r2.content[0]["text"])
        missing = [k for k in SCHEMA["required"] if k not in outcome]
        if missing:
            raise RuntimeError(f"outcome is missing {missing}: {outcome}")
        return (f"tool call {calls[0]['name']}({json.dumps(calls[0]['input'])}) -> outcome {json.dumps(outcome)}; "
                f"tokens {r1.usage.input_tokens + r2.usage.input_tokens}+{r1.usage.output_tokens + r2.usage.output_tokens}")
    results.append(_step("tool call, tool result, structured outcome (2 requests)", tool_round_trip))

    def strict_json():
        r = adapter.create(system="Answer in the required JSON.", messages=[{"role": "user", "content":
                           "Rule BR-COLL-002 allows calls 09:00-19:00. Is a call at 10:15 allowed?"}],
                           tools=[], output_schema=SCHEMA, max_tokens=1024)
        return f"strict JSON: {r.content[0]['text']}"
    results.append(_step("structured output without tools, strict schema", strict_json))
    return results


def generic_check(s) -> list[bool]:
    from app.agent import llm

    def one():
        r = llm.get_llm(s).create(system="Reply briefly.", messages=[{"role": "user", "content": "Reply with OK."}],
                                  tools=[], output_schema=None, max_tokens=256)
        return f"model={r.model} stop={r.stop_reason} text={(r.content[0].get('text') if r.content else '')!r}"
    return [_step(f"one completion via {s.ai_provider}", one)]


def issue_check(key: str, base: str) -> bool:
    import httpx

    def run():
        with httpx.Client(base_url=base.rstrip("/") + "/api/v1", timeout=30) as c:
            tok = c.post("/auth/dev-login", json={"email": "arjun@demo.resolveiq.dev"})
            tok.raise_for_status()
            h = {"Authorization": f"Bearer {tok.json()['access_token']}"}
            issues = c.get("/issues", headers=h).json()
            items = issues.get("items", issues) if isinstance(issues, dict) else issues
            issue = next((i for i in items if i.get("key") == key), None)
            if issue is None:
                raise RuntimeError(f"issue {key} not found")
            r = c.post(f"/issues/{issue['id']}/agent/retry", headers=h)
            if r.status_code == 409:
                print(f"        {key} already has a run in progress; waiting for it")
            elif r.status_code != 202:
                raise RuntimeError(f"retry refused: HTTP {r.status_code} {r.text[:200]}")
            deadline = time.time() + 900
            while time.time() < deadline:
                ws = c.get(f"/issues/{issue['id']}/workspace", headers=h).json()
                runs = ws.get("runs") or []
                last = runs[-1] if runs else {}
                if last.get("status") in ("completed", "failed"):
                    if last["status"] == "failed":
                        raise RuntimeError(f"run failed: {last.get('error')}")
                    return (f"run completed: next_action={(last.get('outcome') or {}).get('next_action')} "
                            f"steps={last.get('steps')} tool_calls={last.get('tool_calls')} "
                            f"tokens={last.get('input_tokens')}+{last.get('output_tokens')} "
                            f"time={last.get('duration_ms')} ms; issue status={ws['issue']['status']}")
                time.sleep(5)
            raise RuntimeError("no result within 15 minutes")
    return _step(f"retry {key} through the running backend", run)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--issue", help="issue key to retry through the running backend, e.g. NW-1")
    ap.add_argument("--base-url", default="http://localhost:8000")
    args = ap.parse_args()
    s = get_settings()
    print(f"provider={s.ai_provider} model={s.routine_model} key_set={bool(s.llm_api_key)}")
    if not s.llm_api_key:
        print(f"  FAIL  {s.llm_key_name} is not set in backend/.env")
        return 1
    results = groq_checks(s) if s.ai_provider == "groq" else generic_check(s)
    if args.issue and all(results):
        results.append(issue_check(args.issue, args.base_url))
    print(f"{sum(results)}/{len(results)} checks passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
