import { describe, expect, it } from "vitest";
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { makeMe, renderPage, apiError } from "@/test/render";
import { workspaceFixture } from "@/test/workspace-fixture";
import Workspace from "./Workspace";

const open = (routes: Record<string, unknown>, role: Parameters<typeof makeMe>[0]) =>
  renderPage(<Workspace />, { me: makeMe(role), path: "/app/issues/:id", route: "/app/issues/iss-1", routes });

describe("Workspace", () => {
  it("shows the agent's reply with evidence, the decision and what the backend actually applied", async () => {
    open({ "GET /issues/iss-1/workspace": workspaceFixture() }, "engineer");
    const msg = await screen.findByRole("article", { name: "Agent message" });
    expect(within(msg).getByRole("button", { name: "Open evidence E1" })).toBeInTheDocument();
    expect(within(msg).getByText(/Fix passes tests; PR needs approval/)).toBeInTheDocument();
    expect(within(msg).getByText(/the backend rules applied “Waiting for approval” instead/)).toBeInTheDocument();
    expect(within(msg).getByText(/Cited E9/)).toBeInTheDocument();
    expect(screen.getByText(/PR approval pending for 2 days/)).toBeInTheDocument();
  });

  it("opens the tool call behind a piece of evidence", async () => {
    open({ "GET /issues/iss-1/workspace": workspaceFixture() }, "engineer");
    await userEvent.click((await screen.findAllByRole("button", { name: "Open evidence E1" }))[0]);
    const drawer = await screen.findByRole("dialog");
    expect(within(drawer).getByText("search_logs")).toBeInTheDocument();
    expect(within(drawer).getByText(/"matches": 12/)).toBeInTheDocument();
  });

  it("labels self-reported confidence as uncalibrated", async () => {
    open({ "GET /issues/iss-1/workspace": workspaceFixture() }, "engineer");
    expect(await screen.findByText(/self-reported, not calibrated/)).toBeInTheDocument();
  });

  it("lets staff override the classification with a reason", async () => {
    const { calls } = open({
      "GET /issues/iss-1/workspace": workspaceFixture(),
      "POST /issues/iss-1/classification": { id: "c2" },
    }, "engineer");
    await userEvent.click(await screen.findByRole("button", { name: /^classification$/i }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.selectOptions(within(dialog).getByLabelText("Label"), "configuration");
    const save = within(dialog).getByRole("button", { name: "Save classification" });
    expect(save).toBeDisabled();
    await userEvent.type(within(dialog).getByLabelText("Reason"), "Grace period is a setting");
    await userEvent.click(save);
    expect(calls.find((c) => c.method === "POST" && c.path.endsWith("/classification"))?.body)
      .toEqual({ label: "configuration", reason: "Grace period is a setting" });
  });

  it("does not offer staff actions to the requester, but lets them confirm a fix", async () => {
    const { calls } = open({
      "GET /issues/iss-1/workspace": workspaceFixture({ status: "resolved" }),
      "POST /issues/iss-1/validate": {},
    }, "requester");
    await screen.findByText("Dashboard total lower than bank statement");
    expect(screen.queryByRole("button", { name: /^classification$/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /run agent/i })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /confirm fix/i }));
    await userEvent.click(await screen.findByRole("button", { name: "Yes, it's fixed" }));
    expect(calls.find((c) => c.path.endsWith("/validate"))?.body).toEqual({ resolved: true });
  });

  it("sends a reply and shows a server rejection instead of losing it", async () => {
    open({
      "GET /issues/iss-1/workspace": workspaceFixture(),
      "POST /issues/iss-1/messages": apiError(429, "Daily model budget reached. Try again tomorrow."),
    }, "engineer");
    await userEvent.type(await screen.findByLabelText("Reply"), "It was the 9th");
    await userEvent.click(screen.getByRole("button", { name: /send/i }));
    expect(await screen.findByText("Daily model budget reached. Try again tomorrow.")).toBeInTheDocument();
    expect(screen.getByLabelText("Reply")).toHaveValue("It was the 9th");
  });

  it("shows live progress while the agent runs", async () => {
    open({ "GET /issues/iss-1/workspace": { ...workspaceFixture({ agent_status: "running" }), runs: [{ ...workspaceFixture().runs[0], status: "running" }] } }, "engineer");
    expect(await screen.findByText(/2 tool calls so far/)).toBeInTheDocument();
  });

  it("shows an unauthorized state when the API refuses access", async () => {
    open({ "GET /issues/iss-1/workspace": apiError(403, "Not your issue", "forbidden") }, "requester");
    expect(await screen.findByText(/your role doesn't include this issue/i)).toBeInTheDocument();
  });
});
