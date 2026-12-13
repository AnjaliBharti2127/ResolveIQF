import type { ReactElement, ReactNode } from "react";
import { render } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { vi } from "vitest";
import { AuthProvider, useAuth } from "@/lib/auth";
import type { Me, Role } from "@/lib/types";
import { PERMS } from "./fixtures";

/** Mirrors RequireAuth: pages only render once the signed-in user is known. */
function Gate({ children }: { children: ReactNode }) {
  const { status } = useAuth();
  return status === "signed_in" ? <>{children}</> : <p>auth loading</p>;
}

type Handler = (body: unknown, url: URL) => unknown;
export interface Call { method: string; path: string; body: unknown; params: URLSearchParams }

/** Error the fake API should answer with: { __status: 403, error: {...} } */
export function apiError(status: number, message: string, code = "error") {
  return { __status: status, error: { code, message, request_id: "req-test" } };
}

export function makeMe(role: Role, overrides: Partial<Me["user"]> = {}): Me {
  return {
    user: { id: `user-${role}`, email: `${role}@example.test`, display_name: `${role} user`, ...overrides },
    org: { id: "org-1", name: "Acme Collections" },
    role,
    permissions: PERMS[role],
    organizations: [{ id: "org-1", name: "Acme Collections", role }],
  };
}

/**
 * Render a page inside the real providers with a fake API.
 * `routes` maps "GET /issues" style keys (path without /api/v1, no query) to a value or a handler.
 */
export function renderPage(ui: ReactElement, opts: { me: Me; path?: string; route?: string; routes?: Record<string, unknown | Handler>; gate?: boolean }) {
  const calls: Call[] = [];
  const routes: Record<string, unknown> = {
    "GET /auth/config": { mode: "dev", dev_users: [] },
    "GET /me": opts.me,
    "GET /notifications": { items: [], unread: 0 },
    ...opts.routes,
  };
  localStorage.setItem("riq-dev-token", "test-token");
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = new URL(String(input));
    const path = url.pathname.replace(/^\/api\/v1/, "");
    const method = init?.method ?? "GET";
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ method, path, body, params: url.searchParams });
    const key = `${method} ${path}`;
    if (!(key in routes)) return new Response(JSON.stringify({ error: { code: "not_found", message: `No fake for ${key}` } }), { status: 404 });
    const entry = routes[key];
    const value = typeof entry === "function" ? (entry as Handler)(body, url) : entry;
    if (value && typeof value === "object" && "__status" in value) {
      const { __status, ...rest } = value as { __status: number };
      return new Response(JSON.stringify(rest), { status: __status });
    }
    return new Response(JSON.stringify(value ?? null), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  const utils = render(
    <QueryClientProvider client={client}>
      <AuthProvider>
        <MemoryRouter initialEntries={[opts.route ?? "/"]}>
          <Routes>
            <Route path={opts.path ?? "/"} element={opts.gate === false ? ui : <Gate>{ui}</Gate>} />
            <Route path="*" element={<p>navigated away</p>} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  );
  return { ...utils, calls };
}
