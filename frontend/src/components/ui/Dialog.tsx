import React from "react";
import * as RadixDialog from "@radix-ui/react-dialog";
import { X } from "lucide-react";

export interface DialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description?: string;
  children: React.ReactNode;
  maxWidthClass?: string;
}

export function Dialog({
  open,
  onOpenChange,
  title,
  description,
  children,
  maxWidthClass = "max-w-[540px]",
}: DialogProps) {
  return (
    <RadixDialog.Root open={open} onOpenChange={onOpenChange}>
      <RadixDialog.Portal>
        <RadixDialog.Overlay className="fixed inset-0 z-[var(--z-modal)] bg-ink/30" />
        <RadixDialog.Content
          className={[
            "fixed left-1/2 top-1/2 z-[var(--z-modal)] w-[calc(100%-32px)] -translate-x-1/2 -translate-y-1/2",
            "rounded-panel border border-line bg-surface p-6 text-ink shadow-overlay",
            maxWidthClass,
          ].join(" ")}
        >
          <div className="flex items-start justify-between gap-4 pb-3 border-b border-line">
            <div>
              <RadixDialog.Title className="type-section text-ink">
                {title}
              </RadixDialog.Title>
              {description ? (
                <RadixDialog.Description className="mt-1 type-meta text-ink-muted">
                  {description}
                </RadixDialog.Description>
              ) : null}
            </div>
            <RadixDialog.Close
              aria-label="Close dialog"
              className="inline-flex h-8 w-8 items-center justify-center rounded-control text-ink-muted hover:bg-surface-sunken hover:text-ink"
            >
              <X className="h-4 w-4" strokeWidth={1.5} />
            </RadixDialog.Close>
          </div>
          <div className="pt-4">{children}</div>
        </RadixDialog.Content>
      </RadixDialog.Portal>
    </RadixDialog.Root>
  );
}
