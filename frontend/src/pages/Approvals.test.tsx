import { describe, expect, it } from "vitest";
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { makeMe, renderPage } from "@/test/render";
import { workspaceFixture } from "@/test/workspace-fixture";
import Approvals from "./Approvals";

const approval = workspaceFixture().approvals[0];

describe("Approvals", () => {
  it("only offers decisions the role can make", async () => {
    renderPage(<Approvals />, { me: makeMe("product_manager"), routes: { "GET /approvals": { items: [{ ...approval, can_decide: false }] } } });
    expect(await screen.findByText(/your role can't decide this one/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /approve/i })).not.toBeInTheDocument();
  });

  it("requires a reason to reject and posts the decision", async () => {
    const { calls } = renderPage(<Approvals />, {
      me: makeMe("engineer"),
      routes: { "GET /approvals": { items: [{ ...approval, can_decide: true }] }, "POST /approvals/a1/decision": approval },
    });
    await userEvent.click(await screen.findByRole("button", { name: /reject/i }));
    const dialog = await screen.findByRole("dialog");
    const confirm = within(dialog).getByRole("button", { name: "Reject" });
    expect(confirm).toBeDisabled();
    await userEvent.type(within(dialog).getByLabelText(/why are you rejecting/i), "Needs a test for DST");
    await userEvent.click(confirm);
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ approve: false, note: "Needs a test for DST" });
  });
});
