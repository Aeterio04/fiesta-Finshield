import React, { useState } from "react";
import * as RadixCollapsible from "@radix-ui/react-collapsible";
import { ChevronDown, ChevronRight } from "lucide-react";

export interface CollapsibleProps {
  title: string;
  defaultOpen?: boolean;
  children: React.ReactNode;
}

export function Collapsible({
  title,
  defaultOpen = true,
  children,
}: CollapsibleProps) {
  const [open, setOpen] = useState(defaultOpen);

  return (
    <RadixCollapsible.Root open={open} onOpenChange={setOpen} className="border-t border-line py-3">
      <RadixCollapsible.Trigger className="flex w-full items-center justify-between gap-2 text-left type-table font-medium text-ink hover:text-accent">
        <span>{title}</span>
        {open ? (
          <ChevronDown className="h-4 w-4 text-ink-muted" strokeWidth={1.5} />
        ) : (
          <ChevronRight className="h-4 w-4 text-ink-muted" strokeWidth={1.5} />
        )}
      </RadixCollapsible.Trigger>
      <RadixCollapsible.Content className="pt-2">{children}</RadixCollapsible.Content>
    </RadixCollapsible.Root>
  );
}
