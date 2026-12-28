import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import * as RadixDialog from "@radix-ui/react-dialog";
import { Search } from "lucide-react";
import { useAlertsQuery } from "@/lib/api/hooks";
import { ROLE_OPTIONS, type PageKey, useAppRole } from "@/lib/roleStore";
import { truncateToken } from "@/lib/format";

export interface CommandPaletteProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

const NAV_COMMANDS: readonly { key: PageKey; label: string; to: string; group: string }[] = [
  { key: "overview", label: "Go to Overview", to: "/", group: "Pages" },
  { key: "alerts", label: "Go to Alerts", to: "/alerts", group: "Pages" },
  { key: "network", label: "Go to Network", to: "/network", group: "Pages" },
  { key: "models", label: "Go to Models", to: "/models", group: "Pages" },
  { key: "privacy", label: "Go to Privacy and security", to: "/privacy", group: "Pages" },
  { key: "typology", label: "Go to Typology lab", to: "/typology", group: "Pages" },
  { key: "live", label: "Go to Live run", to: "/live", group: "Pages" },
];

export function CommandPalette({ open, onOpenChange }: CommandPaletteProps) {
  const navigate = useNavigate();
  const { roleOption, setRole, canAccessPage } = useAppRole();
  const [query, setQuery] = useState("");
  const trimmed = query.trim();

  const isBankRole = roleOption.bankId !== null;
  const alertsQuery = useAlertsQuery(
    trimmed.startsWith("alert-") ? { page_size: 8 } : { q: trimmed, page_size: 8 },
    open && isBankRole && trimmed.length >= 2,
  );

  const items = useMemo(() => {
    const qLower = trimmed.toLowerCase();
    const list: Array<{ id: string; group: string; label: string; meta?: string; run: () => void }> = [];

    for (const nav of NAV_COMMANDS) {
      if (!canAccessPage(nav.key)) continue;
      if (!qLower || nav.label.toLowerCase().includes(qLower)) {
        list.push({
          id: `nav-${nav.key}`,
          group: nav.group,
          label: nav.label,
          run: () => {
            onOpenChange(false);
            navigate(nav.to);
          },
        });
      }
    }

    const alertPayload = alertsQuery.data?.data;
    if (isBankRole && alertPayload && !alertPayload.counts_only && Array.isArray(alertPayload.items)) {
      for (const a of alertPayload.items) {
        const matchesAlert =
          !qLower ||
          a.id.toLowerCase().includes(qLower) ||
          a.sender_token.toLowerCase().includes(qLower);
        if (matchesAlert) {
          list.push({
            id: `alert-${a.id}`,
            group: "Scoped alerts & tokens",
            label: `${a.id} · ${truncateToken(a.sender_token)}`,
            meta: a.risk_band,
            run: () => {
              onOpenChange(false);
              navigate(`/alerts/${encodeURIComponent(a.id)}`);
            },
          });
        }
      }
    }

    for (const r of ROLE_OPTIONS) {
      const label = `Switch role: ${r.label}`;
      if (!qLower || label.toLowerCase().includes(qLower)) {
        list.push({
          id: `role-${r.id}`,
          group: "Demo roles",
          label,
          meta: r.id === roleOption.id ? "Active" : undefined,
          run: () => {
            setRole(r.id);
            onOpenChange(false);
          },
        });
      }
    }

    return list;
  }, [alertsQuery.data, canAccessPage, isBankRole, navigate, onOpenChange, roleOption.id, setRole, trimmed]);

  return (
    <RadixDialog.Root
      open={open}
      onOpenChange={(next) => {
        if (!next) setQuery("");
        onOpenChange(next);
      }}
    >
      <RadixDialog.Portal>
        <RadixDialog.Overlay className="fixed inset-0 z-[var(--z-modal)] bg-ink/30" />
        <RadixDialog.Content
          aria-label="Command palette"
          className="fixed left-1/2 top-[16%] z-[var(--z-modal)] w-[calc(100%-32px)] max-w-[540px] -translate-x-1/2 rounded-panel border border-line bg-surface shadow-overlay overflow-hidden"
        >
          <RadixDialog.Title className="sr-only">Command palette</RadixDialog.Title>
          <div className="flex items-center gap-2 border-b border-line px-3 h-12">
            <Search className="h-4 w-4 text-ink-muted shrink-0" strokeWidth={1.5} />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Jump to page, alert ID, token prefix, or role..."
              autoFocus
              className="w-full bg-transparent type-body text-ink placeholder:text-ink-faint outline-none"
            />
          </div>
          <div className="max-h-[340px] overflow-y-auto p-2 space-y-1">
            {items.length === 0 ? (
              <p className="px-3 py-4 type-meta text-ink-muted">No matching commands inside your role scope.</p>
            ) : (
              items.slice(0, 14).map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={item.run}
                  className="flex w-full items-center justify-between gap-2 rounded-control px-3 py-2 text-left type-table text-ink hover:bg-surface-sunken"
                >
                  <span>{item.label}</span>
                  <span className="type-meta text-ink-muted">{item.meta ?? item.group}</span>
                </button>
              ))
            )}
          </div>
        </RadixDialog.Content>
      </RadixDialog.Portal>
    </RadixDialog.Root>
  );
}
