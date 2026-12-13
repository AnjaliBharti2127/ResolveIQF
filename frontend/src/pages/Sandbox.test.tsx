import { describe, expect, it } from "vitest";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { apiError, makeMe, renderPage } from "@/test/render";
import Sandbox from "./Sandbox";

describe("Sandbox", () => {
  it("is closed to requesters", async () => {
    renderPage(<Sandbox />, { me: makeMe("requester") });
    expect(await screen.findByText(/your role doesn't include the sandbox/i)).toBeInTheDocument();
  });

  it("shows the database's refusal for writes", async () => {
    renderPage(<Sandbox />, {
      me: makeMe("engineer"),
      routes: {
        "GET /sandbox/tree": { files: [], docs: [], note: "" },
        "POST /sandbox/query": apiError(409, "SQL error: not authorized: only SELECT on approved tables is permitted"),
      },
    });
    await userEvent.click(await screen.findByRole("tab", { name: "Database" }));
    const box = screen.getByLabelText("SQL query");
    await userEvent.clear(box);
    await userEvent.type(box, "DELETE FROM transactions");
    await userEvent.click(screen.getByRole("button", { name: /run query/i }));
    expect(await screen.findByText(/only SELECT on approved tables/)).toBeInTheDocument();
  });
});
