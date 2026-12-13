import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, Lock, RotateCw } from "lucide-react";
import { ApiError } from "@/lib/api";
import { Button } from "./ui/button";
import { Skeleton } from "./ui/primitives";

export function LoadingRows({ rows = 4 }: { rows?: number }) {
  return (
    <div className="space-y-2 p-4" role="status" aria-label="Loading">
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} className="h-9 w-full" />
      ))}
    </div>
  );
}

export function EmptyState({ title, body, action }: { title: string; body?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center px-6 py-12 text-center">
      <p className="text-[13px] font-medium text-ink">{title}</p>
      {body && <p className="mt-1 max-w-sm text-xs leading-relaxed text-muted">{body}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function Unauthorized({ what }: { what?: string }) {
  return (
    <div className="flex flex-col items-center px-6 py-16 text-center" role="alert">
      <Lock className="size-5 text-muted" aria-hidden />
      <p className="mt-3 text-[13px] font-medium">Your role doesn't include {what ?? "this page"}.</p>
      <p className="mt-1 max-w-sm text-xs text-muted">Ask an admin of this organisation to change your role if you need access.</p>
      <Link to="/app" className="mt-4 text-xs text-teal hover:underline">Go to overview</Link>
    </div>
  );
}

export function ErrorState({ error, onRetry, what }: { error: unknown; onRetry?: () => void; what?: string }) {
  if (error instanceof ApiError && error.status === 403) return <Unauthorized what={what} />;
  const message = error instanceof Error ? error.message : "Something went wrong.";
  const requestId = error instanceof ApiError ? error.requestId : undefined;
  return (
    <div className="flex flex-col items-center px-6 py-12 text-center" role="alert">
      <AlertTriangle className="size-5 text-rose" aria-hidden />
      <p className="mt-3 text-[13px] font-medium">Couldn't load {what ?? "this"}.</p>
      <p className="mt-1 max-w-md text-xs text-muted">{message}</p>
      {requestId && <p className="mt-1 font-mono text-2xs text-faint">request {requestId}</p>}
      {onRetry && (
        <Button className="mt-4" size="sm" onClick={onRetry}>
          <RotateCw /> Try again
        </Button>
      )}
    </div>
  );
}

/** Renders loading / error / content for a react-query result. */
export function QueryView<T>({ query, what, children, loading }: {
  query: { data: T | undefined; error: unknown; isLoading: boolean; refetch: () => unknown };
  what?: string;
  loading?: ReactNode;
  children: (data: T) => ReactNode;
}) {
  if (query.isLoading) return <>{loading ?? <LoadingRows />}</>;
  if (query.error) return <ErrorState error={query.error} what={what} onRetry={() => query.refetch()} />;
  if (query.data === undefined) return null;
  return <>{children(query.data)}</>;
}

export function InlineError({ error }: { error: unknown }) {
  if (!error) return null;
  const message = error instanceof Error ? error.message : String(error);
  return (
    <p role="alert" className="rounded-md bg-rose-soft px-3 py-2 text-xs text-rose">
      {message}
    </p>
  );
}
