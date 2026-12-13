import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { ApiError } from "@/lib/api";
import { EvidenceText } from "./domain";
import { ErrorState } from "./states";

describe("ErrorState", () => {
  it("shows an unauthorized state for 403s", () => {
    render(<MemoryRouter><ErrorState error={new ApiError(403, "forbidden", "nope")} what="the audit log" /></MemoryRouter>);
    expect(screen.getByText(/your role doesn't include the audit log/i)).toBeInTheDocument();
  });
  it("shows the message, request id and a retry button for other errors", async () => {
    const retry = vi.fn();
    render(<ErrorState error={new ApiError(500, "internal", "Database unavailable", "req-42")} what="issues" onRetry={retry} />);
    expect(screen.getByText("Database unavailable")).toBeInTheDocument();
    expect(screen.getByText(/req-42/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /try again/i }));
    expect(retry).toHaveBeenCalledOnce();
  });
});

describe("EvidenceText", () => {
  it("links known evidence and flags ids that don't exist", async () => {
    const open = vi.fn();
    render(<EvidenceText text="Reversals are counted (E1, E9)." known={new Set(["E1"])} onOpen={open} />);
    await userEvent.click(screen.getByRole("button", { name: "Open evidence E1" }));
    expect(open).toHaveBeenCalledWith("E1");
    expect(screen.queryByRole("button", { name: "Open evidence E9" })).not.toBeInTheDocument();
    expect(screen.getByText("E9")).toHaveClass("line-through");
  });
});
