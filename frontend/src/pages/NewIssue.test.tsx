import { describe, expect, it } from "vitest";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { makeMe, renderPage } from "@/test/render";
import NewIssue from "./NewIssue";

describe("NewIssue", () => {
  it("submits the description and moves to the new issue", async () => {
    const { calls } = renderPage(<NewIssue />, { me: makeMe("requester"), routes: { "POST /issues": { id: "iss-9" } } });
    const submit = await screen.findByRole("button", { name: "Raise issue" });
    expect(submit).toBeDisabled();
    await userEvent.type(screen.getByLabelText(/what's happening/i), "WhatsApp reminders went to opted-out customers");
    await userEvent.click(submit);
    expect(await screen.findByText("navigated away")).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ description: "WhatsApp reminders went to opted-out customers" });
  });
});
