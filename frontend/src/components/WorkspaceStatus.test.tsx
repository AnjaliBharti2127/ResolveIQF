import { describe, expect, it } from "vitest";
import type { IntegrationReport, WorkspaceStatus } from "@/lib/types";
import { statusNotes } from "./WorkspaceStatus";

const status: WorkspaceStatus = { sample_data: true, ai_provider: "gemini", ai_configured: false, routine_model: "gemini-3.8-flash",
  hard_model: "gemini-3.8-flash", github_configured: false, sandbox_mode: "local" };
const report = (over: Partial<IntegrationReport["integrations"]> = {}): IntegrationReport => ({
  checked_at: "2026-12-13T00:00:00Z",
  integrations: {
    database: { state: "verified", detail: "5 migrations applied" },
    ai: { state: "not_configured", detail: "no key" },
    github: { state: "not_configured", detail: "no token" },
    sandbox: { state: "verified", detail: "jail", isolation: "jail" },
    auth: { state: "configured", detail: "dev" },
    ...over,
  },
});
const texts = (r: IntegrationReport, s = status) => statusNotes(s, r).map((n) => n.text).join(" | ");

describe("statusNotes", () => {
  it("labels sample data and says which integrations failed their live check", () => {
    const t = texts(report());
    expect(t).toMatch(/Sample workspace/);
    expect(t).toMatch(/Gemini is not connected/);
    expect(t).toMatch(/no pull request is opened/);
    expect(t).not.toMatch(/Patch testing/);
  });

  it("only claims live replies when the check verified the key and models", () => {
    expect(texts(report({ ai: { state: "unavailable", detail: "the API key was rejected (HTTP 401)" } })))
      .toMatch(/Gemini is unavailable: the API key was rejected/);
    const live = texts(report({ ai: { state: "verified", detail: "ok" }, github: { state: "verified", detail: "ok" } }),
      { ...status, sample_data: false });
    expect(live).toMatch(/live from Gemini \(gemini-3\.8-flash\)/);
    expect(live).not.toMatch(/Sample workspace|GitHub/);
  });

  it("names Groq when Groq is the selected provider", () => {
    const live = texts(report({ ai: { state: "verified", detail: "ok" } }),
      { ...status, ai_provider: "groq", routine_model: "openai/gpt-oss-120b", hard_model: "openai/gpt-oss-120b" });
    expect(live).toMatch(/live from Groq \(openai\/gpt-oss-120b\)/);
  });

  it("names Claude and both routed models when Claude is the selected provider", () => {
    const live = texts(report({ ai: { state: "verified", detail: "ok" } }),
      { ...status, ai_provider: "anthropic", routine_model: "claude-sonnet-5-5", hard_model: "claude-opus-5-5" });
    expect(live).toMatch(/live from Claude \(claude-sonnet-5-5; claude-opus-5-5 after a failed fix/);
  });

  it("reports a runner that cannot isolate patches", () => {
    expect(texts(report({ sandbox: { state: "unavailable", detail: "isolation unavailable" } }))).toMatch(/Patch testing is unavailable/);
    expect(texts(report({ sandbox: { state: "unavailable", detail: "needs Linux." } }))).toMatch(/needs Linux\.$/);
  });
});
