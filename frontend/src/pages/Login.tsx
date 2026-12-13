import { useState, type FormEvent } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "@/lib/auth";
import { humanize } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/primitives";
import { InlineError, LoadingRows } from "@/components/states";

const roleBlurb: Record<string, string> = {
  requester: "Raises issues and answers the agent's questions",
  engineer: "Approves pull requests, works tickets, uses the sandbox",
  product_manager: "Manages PRDs, resolves conflicts, signs off",
  admin: "Everything, including roles and policy exceptions",
};

export default function Login() {
  const { status, config, accessError, devLogin, emailLogin, magicLink, signOut } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const from = (location.state as { from?: string } | null)?.from ?? "/app";
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [sent, setSent] = useState(false);

  if (status === "signed_in") return <Navigate to={from} replace />;

  async function run(key: string, fn: () => Promise<void>) {
    setBusy(key);
    setError(null);
    try {
      await fn();
      navigate(from, { replace: true });
    } catch (e) {
      setError(e);
    } finally {
      setBusy(null);
    }
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!password) {
      setBusy("magic");
      setError(null);
      try {
        await magicLink(email);
        setSent(true);
      } catch (err) {
        setError(err);
      } finally {
        setBusy(null);
      }
      return;
    }
    await run("password", () => emailLogin(email, password));
  }

  return (
    <div className="flex min-h-screen items-start justify-center px-4 pt-[12vh]">
      <div className="w-full max-w-md">
        <div className="mb-8 flex items-center gap-2 font-semibold">
          <img src="/favicon.svg" alt="" className="size-7" /> ResolveIQ
        </div>
        {!config ? (
          <LoadingRows rows={3} />
        ) : accessError ? (
          <div role="alert">
            <h1 className="text-lg font-semibold">You're signed in, but you don't have access yet</h1>
            <p className="mt-2 text-[13px] text-muted">
              {accessError instanceof Error ? accessError.message : "The server refused access for this account."}
            </p>
            <p className="mt-2 text-[13px] text-muted">An administrator of your organisation can add you from Settings.</p>
            <Button className="mt-5" onClick={() => signOut()}>Sign out</Button>
          </div>
        ) : config.mode === "dev" ? (
          <>
            <h1 className="text-lg font-semibold">Choose a demo account</h1>
            <p className="mt-1 text-[13px] text-muted">
              This environment uses seeded demo users. Each role sees and can do different things.
            </p>
            <ul className="mt-6 divide-y divide-line rounded-[10px] border border-line bg-surface">
              {config.dev_users?.map((u) => (
                <li key={u.email}>
                  <button
                    type="button"
                    disabled={!!busy}
                    onClick={() => run(u.email, () => devLogin(u.email))}
                    className="flex w-full items-center justify-between gap-4 px-4 py-3 text-left hover:bg-raised disabled:opacity-60"
                  >
                    <span className="min-w-0">
                      <span className="block text-[13px] font-medium">{u.display_name}</span>
                      <span className="block text-xs text-muted">{roleBlurb[u.role]}</span>
                    </span>
                    <span className="shrink-0 text-xs text-muted">{busy === u.email ? "Signing in…" : humanize(u.role)}</span>
                  </button>
                </li>
              ))}
            </ul>
          </>
        ) : sent ? (
          <div role="status">
            <h1 className="text-lg font-semibold">Check your email</h1>
            <p className="mt-2 text-[13px] text-muted">We sent a sign-in link to {email}. Open it on this device.</p>
          </div>
        ) : (
          <form onSubmit={submit} className="space-y-4">
            <h1 className="text-lg font-semibold">Sign in</h1>
            <Field label="Work email" htmlFor="email">
              <Input id="email" type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} />
            </Field>
            <Field label="Password" htmlFor="password" hint="Leave empty to get a one-time sign-in link by email.">
              <Input id="password" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
            </Field>
            <Button type="submit" variant="primary" className="w-full" loading={!!busy}>
              {password ? "Sign in" : "Email me a sign-in link"}
            </Button>
          </form>
        )}
        <div className="mt-4">
          <InlineError error={error} />
        </div>
      </div>
    </div>
  );
}
