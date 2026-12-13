import { describe, expect, it } from "vitest";
import { duration, humanize, splitEvidence, usd } from "./utils";

describe("splitEvidence", () => {
  it("separates evidence ids from text", () => {
    expect(splitEvidence("Totals differ (E2), see E10.")).toEqual([
      { text: "Totals differ (" }, { text: "E2", ref: "E2" }, { text: "), see " }, { text: "E10", ref: "E10" }, { text: "." },
    ]);
  });
  it("ignores ids embedded in words", () => {
    expect(splitEvidence("ROE2 and E2x")).toEqual([{ text: "ROE2 and E2x" }]);
  });
});

describe("formatting", () => {
  it("formats durations", () => {
    expect(duration(null)).toBe("—");
    expect(duration(420)).toBe("420 ms");
    expect(duration(2500)).toBe("2.5 s");
    expect(duration(125000)).toBe("2 min 5 s");
  });
  it("shows small costs with four decimals", () => {
    expect(usd(0)).toBe("$0.00");
    expect(usd(0.0123)).toBe("$0.0123");
    expect(usd(12.5)).toBe("$12.50");
  });
  it("humanizes snake_case", () => {
    expect(humanize("prd_in_review")).toBe("PRD in review");
    expect(humanize("ai_feedback")).toBe("AI feedback");
    expect(humanize("waiting_on_requester")).toBe("Waiting on requester");
    expect(humanize(null)).toBe("");
  });
});
