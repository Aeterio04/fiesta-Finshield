import React, { useState } from "react";
import { PanelRightOpen } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { Drawer } from "@/components/ui/Drawer";

export interface ContextPanelProps {
  title: string;
  description?: string;
  children: React.ReactNode;
}

export function ContextPanel({ title, description, children }: ContextPanelProps) {
  const [drawerOpen, setDrawerOpen] = useState(false);

  return (
    <>
      {/* Below 1200px (xl), expose a Details button opening a Drawer */}
      <div className="xl:hidden mb-4 flex justify-end">
        <Button
          variant="secondary"
          size="sm"
          icon={<PanelRightOpen className="h-4 w-4" strokeWidth={1.5} />}
          onClick={() => setDrawerOpen(true)}
        >
          Details
        </Button>
      </div>

      <Drawer
        open={drawerOpen}
        onOpenChange={setDrawerOpen}
        title={title}
        description={description}
      >
        {children}
      </Drawer>

      {/* At 1200px and above, render docked 340px right context panel */}
      <aside
        aria-label={title}
        className="hidden xl:block w-[340px] shrink-0 border-l border-line bg-surface p-4 space-y-4"
      >
        <div className="pb-2 border-b border-line">
          <h2 className="type-section text-ink">{title}</h2>
          {description ? <p className="type-meta text-ink-muted">{description}</p> : null}
        </div>
        {children}
      </aside>
    </>
  );
}
