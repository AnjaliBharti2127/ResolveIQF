import { describe, expect, it } from "vitest";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { makeMe, renderPage } from "@/test/render";
import Settings from "./Settings";

const org = { id: "org-1", name: "Acme Collections", slug: "acme", issue_prefix: "ACME", settings: { autonomous_patching: true, github_enabled: false } };
const members = { items: [{ id: "user-admin", email: "a@x.test", display_name: "Asha (Admin)", role: "admin" }] };

describe("Settings", () => {
  it("lets admins toggle agent capabilities", async () => {
    const { calls } = renderPage(<Settings />, {
      me: makeMe("admin"),
      routes: { "GET /org": org, "GET /org/members": members, "PATCH /org/settings": { settings: { ...org.settings, github_enabled: true } } },
    });
    const toggle = await screen.findByRole("switch", { name: /pull requests on github/i });
    expect(toggle).toHaveAttribute("aria-checked", "false");
    await userEvent.click(toggle);
    expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ github_enabled: true });
  });

  it("shows settings read-only to other roles", async () => {
    renderPage(<Settings />, { me: makeMe("engineer"), routes: { "GET /org": org, "GET /org/members": members } });
    expect(await screen.findByRole("switch", { name: /write and test patches/i })).toBeDisabled();
    expect(screen.queryByRole("button", { name: /add member/i })).not.toBeInTheDocument();
  });
});
