import { describe, expect, it } from "vitest";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import Login from "./Login";
import { apiError, makeMe, renderPage } from "@/test/render";

describe("Login", () => {
  it("explains a refused sign-in instead of silently showing the form again", async () => {
    const msg = "A profile with this email exists but is not linked to this sign-in.";
    renderPage(<Login />, {
      me: makeMe("requester"), gate: false,
      routes: { "GET /me": apiError(403, msg, "account_not_linked") },
    });
    expect(await screen.findByRole("alert")).toHaveTextContent("you don't have access yet");
    expect(screen.getByText(msg)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(localStorage.getItem("riq-dev-token")).toBe("");
  });

  it("lists demo accounts in dev mode", async () => {
    renderPage(<Login />, {
      me: makeMe("requester"), gate: false,
      routes: {
        "GET /me": apiError(401, "Missing bearer token", "unauthorized"),
        "GET /auth/config": { mode: "dev", dev_users: [{ email: "riya@x", display_name: "Riya", role: "requester" }] },
      },
    });
    expect(await screen.findByRole("button", { name: /Riya/ })).toBeInTheDocument();
  });
});
