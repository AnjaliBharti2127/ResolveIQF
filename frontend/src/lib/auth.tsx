import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { SupabaseClient } from "@supabase/supabase-js";
import { api, configureApi, setOrg } from "./api";
import type { AuthConfig, Me } from "./types";

const DEV_TOKEN_KEY = "riq-dev-token";

interface AuthState {
  config: AuthConfig | undefined;
  me: Me | undefined;
  status: "loading" | "signed_out" | "signed_in";
  /** The sign-in worked but the server refused access (no membership, profile not linked). */
  accessError: unknown;
  can: (permission: string) => boolean;
  devLogin: (email: string) => Promise<void>;
  emailLogin: (email: string, password: string) => Promise<void>;
  magicLink: (email: string) => Promise<void>;
  switchOrg: (orgId: string) => void;
  signOut: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

let supabase: SupabaseClient | null = null;
async function getSupabase(): Promise<SupabaseClient> {
  if (!supabase) {
    const url = import.meta.env.VITE_SUPABASE_URL;
    const key = import.meta.env.VITE_SUPABASE_ANON_KEY;
    if (!url || !key) throw new Error("Supabase is not configured for this frontend (VITE_SUPABASE_URL / VITE_SUPABASE_ANON_KEY).");
    const { createClient } = await import("@supabase/supabase-js");
    supabase = createClient(url, key);
  }
  return supabase;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const [token, setToken] = useState<string | null>(() => localStorage.getItem(DEV_TOKEN_KEY));
  const config = useQuery({ queryKey: ["auth-config"], queryFn: () => api.get<AuthConfig>("/auth/config"), staleTime: Infinity });
  const mode = config.data?.mode;

  useEffect(() => {
    if (mode !== "supabase") return;
    let unsub = () => {};
    getSupabase()
      .then((sb) => {
        sb.auth.getSession().then(({ data }) => setToken(data.session?.access_token ?? null));
        const { data } = sb.auth.onAuthStateChange((_e, session) => setToken(session?.access_token ?? null));
        unsub = () => data.subscription.unsubscribe();
      })
      .catch(() => setToken(null));
    return () => unsub();
  }, [mode]);

  const clear = useCallback(() => {
    localStorage.setItem(DEV_TOKEN_KEY, "");
    setToken(null);
    qc.removeQueries({ predicate: (q) => q.queryKey[0] !== "auth-config" });
  }, [qc]);

  useEffect(() => {
    configureApi({
      token: async () => {
        if (mode === "supabase" && supabase) return (await supabase.auth.getSession()).data.session?.access_token ?? null;
        return token || null;
      },
      onUnauthorized: clear,
    });
  }, [mode, token, clear]);

  const me = useQuery({
    queryKey: ["me", token],
    queryFn: () => api.get<Me>("/me"),
    enabled: !!token && !!mode,
    retry: false,
  });

  const value = useMemo<AuthState>(() => {
    const status: AuthState["status"] =
      config.isLoading || (token && me.isLoading) ? "loading" : token && me.data ? "signed_in" : "signed_out";
    return {
      config: config.data,
      me: me.data,
      status,
      accessError: token && me.isError ? me.error : null,
      can: (permission) => !!me.data?.permissions.includes(permission),
      devLogin: async (email) => {
        const res = await api.post<{ access_token: string }>("/auth/dev-login", { email });
        localStorage.setItem(DEV_TOKEN_KEY, res.access_token);
        setOrg(null);
        setToken(res.access_token);
      },
      emailLogin: async (email, password) => {
        const sb = await getSupabase();
        const { data, error } = await sb.auth.signInWithPassword({ email, password });
        if (error) throw error;
        setToken(data.session?.access_token ?? null);
      },
      magicLink: async (email) => {
        const sb = await getSupabase();
        const { error } = await sb.auth.signInWithOtp({ email, options: { emailRedirectTo: `${window.location.origin}/app` } });
        if (error) throw error;
      },
      switchOrg: (orgId) => {
        setOrg(orgId);
        qc.invalidateQueries();
      },
      signOut: async () => {
        if (mode === "supabase" && supabase) await supabase.auth.signOut();
        setOrg(null);
        clear();
      },
    };
  }, [config.data, config.isLoading, me.data, me.isLoading, me.isError, me.error, token, mode, qc, clear]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
