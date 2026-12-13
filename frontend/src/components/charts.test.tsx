import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { BarList, DailyIssuesChart, fillDays } from "./charts";

describe("fillDays", () => {
  it("fills missing days with real zeros, oldest first", () => {
    const days = fillDays([{ day: "2026-12-10", created: 3, resolved: 1 }], 3, new Date("2026-12-11T12:00:00Z"));
    expect(days).toEqual([
      { day: "2026-12-09", created: 0, resolved: 0 },
      { day: "2026-12-10", created: 3, resolved: 1 },
      { day: "2026-12-11", created: 0, resolved: 0 },
    ]);
  });
});

describe("DailyIssuesChart", () => {
  it("offers a table view with the exact values", async () => {
    render(<DailyIssuesChart data={[{ day: "2026-12-10", created: 3, resolved: 1 }, { day: "2026-12-11", created: 0, resolved: 0 }]} />);
    expect(screen.getByRole("img", { name: /3 in the last 2 days/ })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /table/i }));
    const row = screen.getByRole("row", { name: /Dec 10/ });
    expect(row).toHaveTextContent("3");
    expect(row).toHaveTextContent("1");
  });
  it("says so when there is no data rather than drawing an empty chart", () => {
    render(<DailyIssuesChart data={[{ day: "2026-12-11", created: 0, resolved: 0 }]} />);
    expect(screen.getByText(/no issues were raised/i)).toBeInTheDocument();
  });
});

describe("BarList", () => {
  it("labels every bar with its value", () => {
    render(<BarList rows={[{ label: "Bug", value: 4 }, { label: "Configuration", value: 1 }]} />);
    expect(screen.getByText("Bug").parentElement).toHaveTextContent("4");
  });
});
