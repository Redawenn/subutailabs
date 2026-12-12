"use client";

import { UserButton, useUser } from "@clerk/nextjs";
import { useQuery } from "@tanstack/react-query";
import {
  Bell,
  Box,
  Calendar,
  ChevronDown,
  Database,
  Gauge,
  Grid2X2,
  Home,
  Play,
  Plus,
  Radio,
  Search,
  SlidersHorizontal,
  Tags
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { useEffect, useMemo, useRef, useState } from "react";
import { searchResultListSchema, notificationListSchema } from "@/shared/lib/schemas";
import { useAuthedApi } from "@/shared/lib/use-authed-api";
import { ThemeSwitcher } from "@/shared/ui/theme-switcher";

const APP_NAV_ITEMS = [
  { href: "/overview", label: "Overview", icon: Home },
  { href: "/runs", label: "Runs", icon: Play },
  { href: "/live", label: "Live", icon: Radio },
  { href: "/datasets", label: "Datasets", icon: Database },
  { href: "/features", label: "Features", icon: Grid2X2 },
  { href: "/strategies", label: "Strategies", icon: SlidersHorizontal },
  { href: "/labels", label: "Labels", icon: Tags },
  { href: "/models", label: "Models", icon: Box },
  { href: "/usage", label: "Usage", icon: Gauge }
];

function isActive(pathname: string, href: string): boolean {
  return pathname === href || pathname.startsWith(`${href}/`);
}

function TopSearch() {
  const { authedFetch, isLoaded, isSignedIn } = useAuthedApi();
  const [query, setQuery] = useState("");
  const trimmedQuery = query.trim();
  const searchQuery = useQuery({
    queryKey: ["top-search", trimmedQuery],
    queryFn: () => authedFetch(`/api/v1/search?q=${encodeURIComponent(trimmedQuery)}`, { schema: searchResultListSchema }),
    enabled: isLoaded && isSignedIn && trimmedQuery.length >= 2
  });
  const results = searchQuery.data || [];

  return (
    <div className="top-search">
      <Search size={18} aria-hidden="true" />
      <input
        value={query}
        onChange={(event) => setQuery(event.target.value)}
        placeholder="Search runs, datasets, features, strategies, models..."
        aria-label="Search workspace"
      />
      {results.length > 0 ? (
        <div className="top-search__results">
          {results.map((item) => (
            <Link key={`${item.type}-${item.id}`} href={item.href} onClick={() => setQuery("")}>
              <strong>{item.label}</strong>
              <span>{item.type.replace("_", " ")} / {item.description}</span>
            </Link>
          ))}
        </div>
      ) : null}
    </div>
  );
}

function NotificationsButton() {
  const { authedFetch, isLoaded, isSignedIn } = useAuthedApi();
  const [open, setOpen] = useState(false);
  const [seenNotificationIds, setSeenNotificationIds] = useState<Set<number>>(new Set());
  const rootRef = useRef<HTMLDivElement>(null);
  const notificationsQuery = useQuery({
    queryKey: ["notifications", "topbar"],
    queryFn: () => authedFetch("/api/v1/notifications?limit=8", { schema: notificationListSchema }),
    enabled: isLoaded && isSignedIn,
    refetchInterval: 15000
  });
  const notifications = notificationsQuery.data || [];
  const unreadCount = notifications.filter((item) => !item.read_at && !seenNotificationIds.has(item.id)).length;

  useEffect(() => {
    const onPointerDown = (event: MouseEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", onPointerDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
    };
  }, []);

  useEffect(() => {
    if (!open) {
      return;
    }
    setSeenNotificationIds((prev) => {
      const next = new Set(prev);
      for (const item of notifications) {
        if (!item.read_at) {
          next.add(item.id);
        }
      }
      return next;
    });
  }, [open, notifications]);

  return (
    <div className={`notification-menu${open ? " is-open" : ""}`} ref={rootRef}>
      <button
        type="button"
        className="icon-button"
        aria-label="Notifications"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        <Bell size={19} />
        {unreadCount > 0 ? <span>{unreadCount}</span> : null}
      </button>
      <div className="notification-menu__panel">
        <strong>Notifications</strong>
        {notifications.length === 0 ? <p className="muted">No terminal run events yet.</p> : null}
        {notifications.map((item) => (
          <Link key={item.id} href={item.run_id ? `/runs/${item.run_id}` : "/runs"} onClick={() => setOpen(false)}>
            <span>{item.title}</span>
            <small>{item.message}</small>
          </Link>
        ))}
      </div>
    </div>
  );
}

function NewRunMenu() {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onPointerDown = (event: MouseEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", onPointerDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
    };
  }, []);

  return (
    <div className={`notification-menu${open ? " is-open" : ""}`} ref={rootRef}>
      <button
        type="button"
        className="button primary topbar-run-button"
        aria-label="Create new run"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        <Plus size={18} /> New Run <ChevronDown size={14} />
      </button>
      <div className="notification-menu__panel">
        <strong>Run Mode</strong>
        <Link href="/new-run?mode=basic" onClick={() => setOpen(false)}>
          <span>Basic</span>
          <small>Guided wizard with templates</small>
        </Link>
        <Link href="/new-run?mode=advanced" onClick={() => setOpen(false)}>
          <span>Advanced</span>
          <small>Current full package workflow</small>
        </Link>
        <Link href="/new-run?mode=rule-based" onClick={() => setOpen(false)}>
          <span>Rule-Based</span>
          <small>Strategy + broker cost workflow</small>
        </Link>
      </div>
    </div>
  );
}

export function PrivateShell({ children }: { children: ReactNode }) {
  const pathname = usePathname() || "/overview";
  const { user } = useUser();
  const userLabel = useMemo(() => user?.firstName || user?.username || "Subutai", [user]);
  const userPanelRef = useRef<HTMLDivElement>(null);
  const [currentDate, setCurrentDate] = useState(() => new Date());
  const topbarDateTime = useMemo(() => currentDate.toLocaleString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
    hour12: true
  }), [currentDate]);

  useEffect(() => {
    const intervalId = window.setInterval(() => {
      setCurrentDate(new Date());
    }, 30000);
    return () => {
      window.clearInterval(intervalId);
    };
  }, []);

  const openUserMenu = () => {
    const trigger = userPanelRef.current?.querySelector<HTMLElement>(
      ".app-user-panel__avatar button, .app-user-panel__avatar [role='button']"
    );
    trigger?.click();
  };

  return (
    <div className="app-shell">
      <aside className="app-sidebar">
        <Link href="/overview" className="app-brand">
          <span className="brand-icon">SL</span>
          <span>Subutai Labs</span>
        </Link>
        <nav className="app-nav" aria-label="Workspace navigation">
          {APP_NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            return (
              <Link key={item.href} href={item.href} className={isActive(pathname, item.href) ? "is-active" : ""}>
                <Icon size={20} />
                {item.label}
              </Link>
            );
          })}
        </nav>
        <div
          className="app-user-panel app-user-panel--interactive"
          ref={userPanelRef}
          role="button"
          tabIndex={0}
          aria-label="Open user menu"
          onClick={(event) => {
            const target = event.target as Node;
            if (target instanceof Node && (event.currentTarget.querySelector(".app-user-panel__avatar")?.contains(target) ?? false)) {
              return;
            }
            openUserMenu();
          }}
          onKeyDown={(event) => {
            if (event.key === "Enter" || event.key === " ") {
              event.preventDefault();
              openUserMenu();
            }
          }}
        >
          <div className="app-user-panel__left">
            <div className="app-user-panel__avatar">
              <UserButton />
            </div>
            <div>
              <strong>{userLabel}</strong>
              <span>Research workspace</span>
            </div>
          </div>
          <ChevronDown size={16} className="app-user-panel__chevron" />
        </div>
      </aside>
      <div className="app-workspace">
        <header className="app-topbar">
          <TopSearch />
          <div className="app-topbar__right">
            <div className="app-topbar__context">
              <span
                className="topbar-control topbar-control--datetime"
                aria-label={`Current date and time ${topbarDateTime}`}
                suppressHydrationWarning
              >
                <Calendar size={15} aria-hidden="true" />
                {topbarDateTime}
              </span>
            </div>
            <div className="app-topbar__actions">
              <ThemeSwitcher />
              <NotificationsButton />
              <NewRunMenu />
            </div>
          </div>
        </header>
        <main className="app-shell__main">{children}</main>
      </div>
    </div>
  );
}
