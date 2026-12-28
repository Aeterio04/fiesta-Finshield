import React from "react";
import * as RadixMenu from "@radix-ui/react-dropdown-menu";

export interface DropdownMenuItem {
  id: string;
  label: string;
  icon?: React.ReactNode;
  danger?: boolean;
  disabled?: boolean;
  onSelect: () => void;
}

export interface DropdownMenuProps {
  trigger: React.ReactNode;
  items: readonly DropdownMenuItem[];
  align?: "start" | "end";
}

export function DropdownMenu({ trigger, items, align = "end" }: DropdownMenuProps) {
  return (
    <RadixMenu.Root>
      <RadixMenu.Trigger asChild>{trigger}</RadixMenu.Trigger>
      <RadixMenu.Portal>
        <RadixMenu.Content
          align={align}
          sideOffset={4}
          className="z-[var(--z-popover)] min-w-[180px] rounded-panel border border-line bg-surface p-1 shadow-overlay"
        >
          {items.map((item) => (
            <RadixMenu.Item
              key={item.id}
              disabled={item.disabled}
              onSelect={item.onSelect}
              className={[
                "flex h-8 cursor-pointer select-none items-center gap-2 rounded-control px-2 type-table outline-none",
                "data-[disabled]:opacity-50 data-[disabled]:cursor-not-allowed",
                item.danger
                  ? "text-risk-high data-[highlighted]:bg-risk-high-soft"
                  : "text-ink data-[highlighted]:bg-surface-sunken",
              ].join(" ")}
            >
              {item.icon ? <span className="inline-flex shrink-0">{item.icon}</span> : null}
              <span>{item.label}</span>
            </RadixMenu.Item>
          ))}
        </RadixMenu.Content>
      </RadixMenu.Portal>
    </RadixMenu.Root>
  );
}
