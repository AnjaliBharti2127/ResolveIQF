import { lazy, Suspense, type ReactNode } from "react";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { QueryClientProvider } from "@tanstack/react-query";
import { AuthProvider, useAuth } from "@/lib/auth";
import { queryClient } from "@/lib/queries";
import { LoadingRows } from "@/components/states";
import { AppShell } from "./AppShell";

const Landing = lazy(() => import("@/pages/Landing"));
const Login = lazy(() => import("@/pages/Login"));
const Overview = lazy(() => import("@/pages/Overview"));
const NewIssue = lazy(() => import("@/pages/NewIssue"));
const IssueBoard = lazy(() => import("@/pages/IssueBoard"));
const Workspace = lazy(() => import("@/pages/Workspace"));
const IssueTimeline = lazy(() => import("@/pages/IssueTimeline"));
const Prds = lazy(() => import("@/pages/Prds"));
const PrdStudio = lazy(() => import("@/pages/PrdStudio"));
const Conflicts = lazy(() => import("@/pages/Conflicts"));
const Approvals = lazy(() => import("@/pages/Approvals"));
const Knowledge = lazy(() => import("@/pages/Knowledge"));
const Sandbox = lazy(() => import("@/pages/Sandbox"));
const Evals = lazy(() => import("@/pages/Evals"));
const Audit = lazy(() => import("@/pages/Audit"));
const Settings = lazy(() => import("@/pages/Settings"));
const NotFound = lazy(() => import("@/pages/NotFound"));

function RequireAuth({ children }: { children: ReactNode }) {
  const { status } = useAuth();
  const location = useLocation();
  if (status === "loading") return <FullPageLoading />;
  if (status === "signed_out") return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  return <>{children}</>;
}

function FullPageLoading() {
  return (
    <div className="mx-auto max-w-md pt-32">
      <LoadingRows rows={3} />
    </div>
  );
}

export function AppRoutes() {
  return (
    <Suspense fallback={<FullPageLoading />}>
      <Routes>
        <Route path="/" element={<Landing />} />
        <Route path="/login" element={<Login />} />
        <Route path="/app" element={<RequireAuth><AppShell /></RequireAuth>}>
          <Route index element={<Overview />} />
          <Route path="new" element={<NewIssue />} />
          <Route path="issues" element={<IssueBoard />} />
          <Route path="issues/:id" element={<Workspace />} />
          <Route path="issues/:id/timeline" element={<IssueTimeline />} />
          <Route path="prds" element={<Prds />} />
          <Route path="prds/:id" element={<PrdStudio />} />
          <Route path="conflicts" element={<Conflicts />} />
          <Route path="approvals" element={<Approvals />} />
          <Route path="knowledge" element={<Knowledge />} />
          <Route path="sandbox" element={<Sandbox />} />
          <Route path="evals" element={<Evals />} />
          <Route path="audit" element={<Audit />} />
          <Route path="settings" element={<Settings />} />
          <Route path="*" element={<NotFound />} />
        </Route>
        <Route path="*" element={<NotFound />} />
      </Routes>
    </Suspense>
  );
}

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <BrowserRouter>
          <AppRoutes />
        </BrowserRouter>
      </AuthProvider>
    </QueryClientProvider>
  );
}
