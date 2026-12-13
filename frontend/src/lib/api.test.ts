import { describe, expect, it, vi } from "vitest";
import { api, ApiError, configureApi, setOrg } from "./api";

describe("api client", () => {
  it("sends the token and org, and parses the error envelope", async () => {
    const onUnauthorized = vi.fn();
    configureApi({ token: async () => "tok", onUnauthorized });
    setOrg("org-9");
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ error: { code: "forbidden", message: "Role can't do that", request_id: "r1" } }), { status: 403 }),
    );
    const err = await api.post("/issues/x/validate", { resolved: true }).catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ status: 403, code: "forbidden", message: "Role can't do that", requestId: "r1" });
    const [, init] = fetchMock.mock.calls[0];
    const headers = init?.headers as Record<string, string>;
    expect(headers.Authorization).toBe("Bearer tok");
    expect(headers["X-Org-Id"]).toBe("org-9");
    expect(onUnauthorized).not.toHaveBeenCalled();
  });

  it("signs the user out on 401", async () => {
    const onUnauthorized = vi.fn();
    configureApi({ token: async () => "expired", onUnauthorized });
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 401 }));
    await expect(api.get("/me")).rejects.toMatchObject({ status: 401 });
    expect(onUnauthorized).toHaveBeenCalledOnce();
  });

  it("reports network failures instead of pretending to succeed", async () => {
    configureApi({ token: async () => null, onUnauthorized: () => {} });
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("Failed to fetch"));
    await expect(api.get("/issues")).rejects.toMatchObject({ status: 0, code: "network_error" });
  });

  it("drops empty query parameters", async () => {
    configureApi({ token: async () => null, onUnauthorized: () => {} });
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify({ items: [] })));
    await api.get("/issues", { status: "", q: "late fee", mine: undefined });
    const url = new URL(String(fetchMock.mock.calls[0][0]));
    expect([...url.searchParams.keys()]).toEqual(["q"]);
  });
});
