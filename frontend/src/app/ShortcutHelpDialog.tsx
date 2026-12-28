import { Dialog } from "@/components/ui/Dialog";

const SHORTCUTS: readonly { keys: string; action: string }[] = [
  { keys: "Ctrl / Cmd + K", action: "Open command palette" },
  { keys: "/", action: "Focus search on current page" },
  { keys: "?", action: "Open keyboard shortcuts" },
  { keys: "g then o / a / n / m / p / t / l", action: "Go to Overview, Alerts, Network, Models, Privacy, Typology, Live run" },
  { keys: "[", action: "Collapse or expand the sidebar" },
  { keys: "j / k", action: "Move focus down / up table rows" },
  { keys: "Esc", action: "Close the topmost dialog, drawer, or popover" },
];

export function ShortcutHelpDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="Keyboard shortcuts"
      description="Single-key shortcuts are ignored while typing in fields."
    >
      <dl className="divide-y divide-line">
        {SHORTCUTS.map((s) => (
          <div key={s.keys} className="flex items-center justify-between gap-4 py-2">
            <dt className="type-table text-ink">{s.action}</dt>
            <dd className="rounded-control border border-line bg-surface-sunken px-2 py-0.5 font-mono-token type-meta text-ink">
              {s.keys}
            </dd>
          </div>
        ))}
      </dl>
    </Dialog>
  );
}
