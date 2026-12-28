import React, { useEffect, useRef, useState } from "react";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import {
  Activity,
  AlertTriangle,
  FlaskConical,
  LayoutGrid,
  Network,
  PanelLeftClose,
  PanelLeftOpen,
  Search,
  ShieldCheck,
  SlidersHorizontal,
} from "lucide-react";
import { BankBadge } from "@/components/domain/BankBadge";
import { SourceBadge } from "@/components/domain/SourceBadge";
import { Button } from "@/components/ui/Button";
import { IconButton } from "@/components/ui/IconButton";
import { Pill } from "@/components/ui/Pill";
import { Select } from "@/components/ui/Select";
import { Tooltip } from "@/components/ui/Tooltip";
import { useLiveRun } from "@/features/live/LiveRunContext";
import { useOverviewQuery } from "@/lib/api/hooks";
import { CHORD_ROUTES, isTypingTarget } from "@/lib/keyboard";
import { type PageKey, ROLE_OPTIONS, useAppRole } from "@/lib/roleStore";
import type { FinShieldRoleId } from "@/lib/storage";
import { CommandPalette } from "./CommandPalette";
import { ShortcutHelpDialog } from "./ShortcutHelpDialog";

interface NavItem {
  key: PageKey;
  label: string;
  to: string;
  group: "Investigate" | "Assure" | "Demo";
  icon: React.ReactNode;
}

const NAV_ITEMS: readonly NavItem[] = [
  { key: "overview", label: "Overview", to: "/", group: "Investigate", icon: <LayoutGrid className="h-4 w-4" strokeWidth={1.5} /> },
  { key: "alerts", label: "Alerts", to: "/alerts", group: "Investigate", icon: <AlertTriangle className="h-4 w-4" strokeWidth={1.5} /> },
  { key: "network", label: "Network", to: "/network", group: "Investigate", icon: <Network className="h-4 w-4" strokeWidth={1.5} /> },
  { key: "models", label: "Models", to: "/models", group: "Assure", icon: <SlidersHorizontal className="h-4 w-4" strokeWidth={1.5} /> },
  { key: "privacy", label: "Privacy and security", to: "/privacy", group: "Assure", icon: <ShieldCheck className="h-4 w-4" strokeWidth={1.5} /> },
  { key: "typology", label: "Typology lab", to: "/typology", group: "Assure", icon: <FlaskConical className="h-4 w-4" strokeWidth={1.5} /> },
  { key: "live", label: "Live run", to: "/live", group: "Demo", icon: <Activity className="h-4 w-4" strokeWidth={1.5} /> },
];

const ROUTE_TITLES: Record<string, string> = {
  "/": "Overview",
  "/alerts": "Alerts",
  "/network": "Network",
  "/models": "Models",
  "/privacy": "Privacy and security",
  "/typology": "Typology lab",
  "/live": "Live run",
  "/dev/components": "Component gallery",
};

function getBreadcrumb(pathname: string): string {
  if (pathname.startsWith("/alerts/")) {
    return `Alerts / ${decodeURIComponent(pathname.slice("/alerts/".length))}`;
  }
  return ROUTE_TITLES[pathname] ?? "Not found";
}

export function Shell({ children }: { children: React.ReactNode }) {
  const {
    role,
    roleOption,
    setRole,
    canAccessPage,
    sidebarCollapsed,
    toggleSidebar,
  } = useAppRole();
  const { presentationMode, setPresentationMode } = useLiveRun();
  const location = useLocation();
  const navigate = useNavigate();
  const isPresentationActive = presentationMode && location.pathname === "/live";
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);
  const chordArmedRef = useRef(false);
  const chordTimerRef = useRef<number | null>(null);

  const overviewQuery = useOverviewQuery();
  const openAlertCount = overviewQuery.data?.data?.alert_counts.total_open;
  const activeVersion = overviewQuery.data?.data?.active_global_model_version ?? "v0.0.0";
  const sourceKind = overviewQuery.data?.meta.source ?? "mock";

  // Document title, scroll restoration, and moving focus to page heading on route change
  useEffect(() => {
    const title = getBreadcrumb(location.pathname);
    document.title = `${title} · FinShield`;
    window.scrollTo(0, 0);
    const timer = window.setTimeout(() => {
      const heading = document.getElementById("page-heading");
      if (heading instanceof HTMLElement) {
        heading.focus({ preventScroll: true });
      }
    }, 20);
    return () => window.clearTimeout(timer);
  }, [location.pathname]);

  // Global keyboard shortcuts (Appendix A)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((prev) => !prev);
        return;
      }

      if (e.key === "Escape") {
        if (paletteOpen) {
          setPaletteOpen(false);
          return;
        }
        if (helpOpen) {
          setHelpOpen(false);
          return;
        }
        if (isPresentationActive && !document.querySelector('[role="dialog"]')) {
          setPresentationMode(false);
        }
        return;
      }

      if (isTypingTarget(e.target)) {
        return;
      }

      if (e.key === "?") {
        e.preventDefault();
        setHelpOpen((prev) => !prev);
        return;
      }

      if (e.key === "[") {
        e.preventDefault();
        toggleSidebar();
        return;
      }

      if (e.key === "/") {
        const searchInput = document.querySelector<HTMLInputElement>('[data-page-search="true"]');
        if (searchInput) {
          e.preventDefault();
          searchInput.focus();
        }
        return;
      }

      if (e.key.toLowerCase() === "g" && !e.ctrlKey && !e.metaKey && !e.altKey) {
        chordArmedRef.current = true;
        if (chordTimerRef.current) window.clearTimeout(chordTimerRef.current);
        chordTimerRef.current = window.setTimeout(() => {
          chordArmedRef.current = false;
        }, 900);
        return;
      }

      if (chordArmedRef.current) {
        chordArmedRef.current = false;
        const route = CHORD_ROUTES[e.key.toLowerCase()];
        if (route) {
          e.preventDefault();
          navigate(route);
        }
      }
    };

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [helpOpen, isPresentationActive, navigate, paletteOpen, setPresentationMode, toggleSidebar]);

  const groups: Array<"Investigate" | "Assure" | "Demo"> = ["Investigate", "Assure", "Demo"];

  return (
    <div className="flex min-h-screen bg-canvas text-ink">
      <a href="#main-content" className="skip-link">
        Skip to main content
      </a>

      {/* Left navigation rail (hidden in Presentation mode; 232px expanded / 56px collapsed) */}
      {!isPresentationActive ? (
      <aside
        aria-label="Primary navigation"
        className={[
          "shrink-0 border-r border-line bg-canvas flex flex-col justify-between transition-all duration-fast",
          sidebarCollapsed ? "w-14" : "w-14 lg:w-[232px]",
        ].join(" ")}
      >
        <div>
          <div className="flex h-13 items-center justify-between gap-2 border-b border-line px-3">
            <NavLink to="/" className="flex items-center gap-2 text-ink no-underline min-w-0">
              <svg
                width="18"
                height="18"
                viewBox="0 0 18 18"
                aria-hidden="true"
                className="shrink-0 text-accent"
              >
                <rect x="2" y="2" width="14" height="14" rx="3" fill="none" stroke="currentColor" strokeWidth="1.75" />
                <path d="M5.5 9.5L8 12L12.5 6.5" fill="none" stroke="currentColor" strokeWidth="1.75" />
              </svg>
              <span
                className={
                  sidebarCollapsed
                    ? "sr-only"
                    : "sr-only lg:not-sr-only font-semibold text-ink tracking-tight truncate"
                }
              >
                FinShield
              </span>
            </NavLink>
            <IconButton
              label={sidebarCollapsed ? "Expand sidebar ([)" : "Collapse sidebar ([)"}
              icon={
                sidebarCollapsed ? (
                  <PanelLeftOpen className="h-4 w-4" strokeWidth={1.5} />
                ) : (
                  <PanelLeftClose className="h-4 w-4" strokeWidth={1.5} />
                )
              }
              onClick={toggleSidebar}
              className="hidden lg:inline-flex"
            />
          </div>

          <nav className="p-2 space-y-4">
            {groups.map((grp) => {
              const visibleItems = NAV_ITEMS.filter(
                (item) => item.group === grp && canAccessPage(item.key),
              );
              if (visibleItems.length === 0) return null;
              return (
                <div key={grp} className="space-y-1">
                  {!sidebarCollapsed ? (
                    <div className="hidden lg:block px-2 type-meta text-ink-muted font-medium">
                      {grp}
                    </div>
                  ) : null}
                  {visibleItems.map((item) => {
                    const linkNode = (
                      <NavLink
                        key={item.key}
                        to={item.to}
                        end={item.to === "/"}
                        className={({ isActive }) =>
                          [
                            "flex h-8 items-center gap-2 rounded-control px-2 type-table font-medium no-underline transition-colors duration-fast",
                            isActive
                              ? "bg-accent-soft text-accent"
                              : "text-ink-muted hover:bg-surface-sunken hover:text-ink",
                          ].join(" ")
                        }
                      >
                        <span className="shrink-0">{item.icon}</span>
                        <span
                          className={
                            sidebarCollapsed
                              ? "sr-only"
                              : "sr-only lg:not-sr-only flex-1 truncate"
                          }
                        >
                          {item.label}
                        </span>
                        {!sidebarCollapsed &&
                        item.key === "alerts" &&
                        openAlertCount !== undefined ? (
                          <span
                            aria-hidden="true"
                            className="hidden lg:inline rounded-full bg-surface px-1.5 type-meta tabular-nums text-ink-muted border border-line"
                          >
                            {openAlertCount}
                          </span>
                        ) : null}
                      </NavLink>
                    );

                    return (
                      <div key={item.key}>
                        {sidebarCollapsed ? (
                          <Tooltip content={item.label} side="right">
                            {linkNode}
                          </Tooltip>
                        ) : (
                          linkNode
                        )}
                      </div>
                    );
                  })}
                </div>
              );
            })}
          </nav>
        </div>

        {!sidebarCollapsed ? (
          <div className="hidden lg:block border-t border-line p-3 type-meta text-ink-muted">
            IBM AML HI-Small. Synthetic data, simulated banks.
          </div>
        ) : null}
      </aside>
      ) : null}

      {/* Main surface */}
      <div className="flex min-w-0 flex-1 flex-col bg-surface">
        <header className="flex h-13 items-center gap-2 lg:gap-3 border-b border-line bg-surface px-4 lg:px-6">
          <div className="type-table font-medium text-ink truncate">
            {getBreadcrumb(location.pathname)}
          </div>

          <div className="flex-1" />

          <SourceBadge source={sourceKind} meta={overviewQuery.data?.meta} />

          <Pill tone="neutral" className="hidden sm:inline-flex">
            <span className="font-mono-token">{activeVersion}</span>
          </Pill>

          <Button
            variant="secondary"
            size="sm"
            icon={<Search className="h-3.5 w-3.5" strokeWidth={1.5} />}
            onClick={() => setPaletteOpen(true)}
          >
            <span className="sr-only md:not-sr-only">Search</span>
            <span aria-hidden="true" className="hidden lg:inline ml-1 font-mono-token text-ink-muted">
              Ctrl+K
            </span>
          </Button>

          <div className="flex items-center gap-2 border-l border-line pl-2 lg:pl-3">
            {roleOption.bankLetter ? (
              <BankBadge bank={roleOption.bankLetter} />
            ) : null}
            <span className="hidden md:inline type-meta text-ink-muted whitespace-nowrap">
              Demo role
            </span>
            <Select
              label="Demo role"
              hideLabel
              value={role}
              onChange={(e) => setRole(e.target.value as FinShieldRoleId)}
              options={ROLE_OPTIONS.map((r) => ({ value: r.id, label: r.label }))}
              className="max-w-[140px] md:max-w-[180px]"
            />
          </div>
        </header>

        <main
          id="main-content"
          tabIndex={-1}
          className={[
            "flex-1 p-4 lg:p-6 outline-none",
            isPresentationActive ? "presentation-mode" : "",
          ]
            .filter(Boolean)
            .join(" ")}
        >
          <div className="mx-auto w-full max-w-[var(--main-max-width)]">
            {children}
          </div>
        </main>
      </div>

      <CommandPalette open={paletteOpen} onOpenChange={setPaletteOpen} />
      <ShortcutHelpDialog open={helpOpen} onOpenChange={setHelpOpen} />
    </div>
  );
}
