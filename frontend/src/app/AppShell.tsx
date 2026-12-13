import { useState, type ReactNode } from "react";
import { Link, NavLink, Outlet, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  Bell, BookOpen, CheckCheck, ClipboardCheck, FileText, FlaskConical, GitCompareArrows, Inbox, LayoutDashboard,
  LogOut, Menu, Moon, Plus, ScrollText, Settings, ShieldCheck, Sun, TerminalSquare, X,
} from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useTheme } from "@/lib/theme";
import { useAction } from "@/lib/queries";
import type { Notification } from "@/lib/types";
import { cn, humanize, relativeTime } from "@/lib/utils";
import { Avatar, shortName } from "@/components/domain";
import { Button } from "@/components/ui/button";
import { WorkspaceStatus } from "@/components/WorkspaceStatus";
import {
  DropdownContent, DropdownItem, DropdownLabel, DropdownMenu, DropdownSeparator, DropdownTrigger, Popover,
} from "@/components/ui/overlays";

interface NavItem { to: string; label: string; icon: ReactNode; permission?: string; end?: boolean }

const groups: { label: string; items: NavItem[] }[] = [
  {
    label: "Work",
    items: [
      { to: "/app", label: "Overview", icon: <LayoutDashboard />, end: true },
      { to: "/app/issues", label: "Issues", icon: <Inbox /> },
      { to: "/app/approvals", label: "Approvals", icon: <ClipboardCheck /> },
      { to: "/app/prds", label: "PRDs", icon: <FileText /> },
      { to: "/app/conflicts", label: "Conflicts", icon: <GitCompareArrows /> },
    ],
  },
  {
    label: "Sources",
    items: [
      { to: "/app/knowledge", label: "Knowledge base", icon: <BookOpen /> },
      { to: "/app/sandbox", label: "Sandbox", icon: <TerminalSquare />, permission: "sandbox:read" },
    ],
  },
  {
    label: "Governance",
    items: [
      { to: "/app/evals", label: "AI evaluation", icon: <FlaskConical />, permission: "metrics:read" },
      { to: "/app/audit", label: "Audit log", icon: <ScrollText />, permission: "audit:read" },
      { to: "/app/settings", label: "Settings", icon: <Settings /> },
    ],
  },
];

function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  const { me, can, switchOrg } = useAuth();
  return (
    <nav className="flex h-full flex-col gap-5 px-3 py-4" aria-label="Main">
      <div className="flex items-center justify-between px-2">
        <Link to="/app" className="flex items-center gap-2 font-semibold tracking-[-0.01em]" onClick={onNavigate}>
          <img src="/favicon.svg" alt="" className="size-6" />
          ResolveIQ
        </Link>
      </div>
      {me && me.organizations.length > 1 ? (
        <DropdownMenu>
          <DropdownTrigger className="mx-1 flex items-center justify-between rounded-md border border-line px-2.5 py-1.5 text-left text-[13px] hover:bg-raised">
            <span className="truncate">{me.org.name}</span>
            <span className="text-2xs text-muted">Switch</span>
          </DropdownTrigger>
          <DropdownContent align="start">
            <DropdownLabel>Organisations</DropdownLabel>
            {me.organizations.map((o) => (
              <DropdownItem key={o.id} onSelect={() => switchOrg(o.id)}>
                {o.name} <span className="ml-auto text-2xs text-muted">{humanize(o.role)}</span>
              </DropdownItem>
            ))}
          </DropdownContent>
        </DropdownMenu>
      ) : (
        <p className="mx-1 truncate px-2.5 text-[13px] text-muted">{me?.org.name}</p>
      )}
      <Link to="/app/new" onClick={onNavigate} className="mx-1">
        <Button variant="primary" className="w-full justify-start" tabIndex={-1}>
          <Plus /> New issue
        </Button>
      </Link>
      {groups.map((g) => {
        const items = g.items.filter((i) => !i.permission || can(i.permission));
        if (!items.length) return null;
        return (
          <div key={g.label}>
            <p className="px-3 pb-1 text-2xs font-medium text-faint">{g.label}</p>
            <ul className="space-y-px">
              {items.map((i) => (
                <li key={i.to}>
                  <NavLink
                    to={i.to}
                    end={i.end}
                    onClick={onNavigate}
                    className={({ isActive }) =>
                      cn(
                        "flex h-8 items-center gap-2.5 rounded-md px-3 text-[13px] text-muted hover:bg-raised hover:text-ink [&_svg]:size-4",
                        isActive && "bg-raised font-medium text-ink [&_svg]:text-teal",
                      )
                    }
                  >
                    {i.icon}
                    {i.label}
                  </NavLink>
                </li>
              ))}
            </ul>
          </div>
        );
      })}
      <p className="mt-auto px-3 text-2xs leading-relaxed text-faint">
        Signed in as {humanize(me?.role)}. What you can do is decided by the server.
      </p>
    </nav>
  );
}

function Notifications() {
  const navigate = useNavigate();
  const q = useQuery({
    queryKey: ["notifications"],
    queryFn: () => api.get<{ items: Notification[]; unread: number }>("/notifications"),
    refetchInterval: 30_000,
  });
  const readAll = useAction(() => api.post("/notifications/read-all"), [["notifications"]]);
  const read = useAction((id: string) => api.post(`/notifications/${id}/read`), [["notifications"]]);
  const unread = q.data?.unread ?? 0;
  return (
    <Popover
      trigger={
        <Button variant="ghost" size="icon" aria-label={`Notifications${unread ? `, ${unread} unread` : ""}`} className="relative">
          <Bell />
          {unread > 0 && (
            <span className="absolute right-1 top-1 flex size-4 items-center justify-center rounded-full bg-teal text-[10px] font-semibold text-teal-ink">
              {unread > 9 ? "9+" : unread}
            </span>
          )}
        </Button>
      }
    >
      <div className="flex items-center justify-between border-b border-line px-4 py-2.5">
        <p className="text-[13px] font-semibold">Notifications</p>
        <Button variant="ghost" size="sm" onClick={() => readAll.mutate(undefined)} disabled={!unread}>
          <CheckCheck /> Mark all read
        </Button>
      </div>
      <ul className="max-h-96 overflow-y-auto scrollbar-thin">
        {q.isError && <li className="px-4 py-6 text-center text-xs text-rose">Couldn't load notifications.</li>}
        {q.data?.items.length === 0 && <li className="px-4 py-8 text-center text-xs text-muted">Nothing new. Updates on your issues land here.</li>}
        {q.data?.items.map((n) => (
          <li key={n.id}>
            <button
              type="button"
              className="flex w-full gap-3 border-b border-line px-4 py-3 text-left last:border-0 hover:bg-raised"
              onClick={() => {
                if (!n.read_at) read.mutate(n.id);
                if (n.issue_id) navigate(`/app/issues/${n.issue_id}`);
              }}
            >
              <span className={cn("mt-1.5 size-1.5 shrink-0 rounded-full", n.read_at ? "bg-transparent" : "bg-teal")} />
              <span className="min-w-0">
                <span className="block text-[13px] font-medium">{n.title}</span>
                {n.body && <span className="mt-0.5 line-clamp-2 block text-xs text-muted">{n.body}</span>}
                <span className="mt-1 block text-2xs text-faint">{relativeTime(n.created_at)}</span>
              </span>
            </button>
          </li>
        ))}
      </ul>
    </Popover>
  );
}

export function AppShell() {
  const { me, signOut } = useAuth();
  const [theme, toggleTheme] = useTheme();
  const [mobileNav, setMobileNav] = useState(false);
  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 hidden h-screen w-60 shrink-0 border-r border-line bg-surface/60 lg:block">
        <Sidebar />
      </aside>
      {mobileNav && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <div className="absolute inset-0 bg-[#060b16]/40" onClick={() => setMobileNav(false)} />
          <aside className="absolute inset-y-0 left-0 w-64 border-r border-line bg-surface">
            <button className="absolute right-3 top-4 rounded p-1 text-muted" onClick={() => setMobileNav(false)} aria-label="Close menu">
              <X className="size-4" />
            </button>
            <Sidebar onNavigate={() => setMobileNav(false)} />
          </aside>
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-12 items-center gap-2 border-b border-line bg-canvas/85 px-4 backdrop-blur">
          <Button variant="ghost" size="icon" className="lg:hidden" onClick={() => setMobileNav(true)} aria-label="Open menu">
            <Menu />
          </Button>
          <div className="flex-1" />
          <Notifications />
          <Button variant="ghost" size="icon" onClick={toggleTheme} aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}>
            {theme === "dark" ? <Sun /> : <Moon />}
          </Button>
          <DropdownMenu>
            <DropdownTrigger className="flex items-center gap-2 rounded-md px-1.5 py-1 hover:bg-raised" aria-label="Account">
              <Avatar name={me?.user.display_name} />
              <span className="hidden text-[13px] sm:inline">{shortName(me?.user.display_name)}</span>
            </DropdownTrigger>
            <DropdownContent>
              <DropdownLabel>
                <span className="block text-ink">{me?.user.email}</span>
                <span className="block">{humanize(me?.role)} in {me?.org.name}</span>
              </DropdownLabel>
              <DropdownSeparator />
              <DropdownItem onSelect={() => window.open(`${import.meta.env.VITE_API_URL ?? ""}/api/docs`, "_blank")}>
                <ShieldCheck /> API reference
              </DropdownItem>
              <DropdownItem onSelect={() => signOut()}>
                <LogOut /> Sign out
              </DropdownItem>
            </DropdownContent>
          </DropdownMenu>
        </header>
        <WorkspaceStatus status={me?.workspace} />
        <main className="mx-auto w-full max-w-[1400px] flex-1 px-4 py-6 sm:px-6 lg:px-8">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
