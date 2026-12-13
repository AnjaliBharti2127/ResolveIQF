import { describe, expect, it } from "vitest";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { makeMe, renderPage } from "@/test/render";
import { workspaceFixture } from "@/test/workspace-fixture";
import IssueBoard from "./IssueBoard";

describe("IssueBoard", () => {
  it("passes filters to the API and explains an empty filtered result", async () => {
    const { calls } = renderPage(<IssueBoard />, { me: makeMe("engineer"), route: "/?status=escalated", routes: { "GET /issues": { items: [] } } });
    expect(await screen.findByText("No issues match these filters")).toBeInTheDocument();
    expect(calls.find((c) => c.path === "/issues")?.params.get("status")).toBe("escalated");
  });

  it("groups issues into board columns", async () => {
    renderPage(<IssueBoard />, { me: makeMe("engineer"), route: "/?view=board", routes: { "GET /issues": { items: [workspaceFixture().issue] } } });
    const column = await screen.findByRole("region", { name: "Waiting for a decision" });
    expect(column).toHaveTextContent("ACME-7");
    await userEvent.click(screen.getByRole("button", { name: /list/i }));
    expect(await screen.findByRole("table")).toBeInTheDocument();
  });
});
