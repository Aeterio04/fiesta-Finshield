import { useState } from "react";
import { Filter, RefreshCw, ShieldAlert } from "lucide-react";
import {
  Button,
  Collapsible,
  Dialog,
  Drawer,
  DropdownMenu,
  EmptyState,
  ErrorState,
  IconButton,
  Input,
  KeyValueList,
  Pill,
  Popover,
  SegmentedControl,
  Select,
  Table,
  TableSkeleton,
  Tabs,
  useToast,
} from "@/components/ui";
import { SectionHeader } from "@/components/domain";

interface SampleRow {
  id: string;
  token: string;
  score: number;
  count: number;
}

const SAMPLE_ROWS: readonly SampleRow[] = [
  { id: "r1", token: "smpl_acct_01_a91fc03e", score: 0.91, count: 14 },
  { id: "r2", token: "smpl_acct_02_e19576b2", score: 0.63, count: 6 },
  { id: "r3", token: "smpl_acct_03_9042d1a0", score: 0.24, count: 2 },
];

export function PrimitivesSection() {
  const { pushToast } = useToast();
  const [segment, setSegment] = useState<"default" | "compact">("default");
  const [dialogOpen, setDialogOpen] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [selectedId, setSelectedId] = useState<string>("r1");
  const [sortOrder, setSortOrder] = useState<"asc" | "desc">("desc");

  const rows = [...SAMPLE_ROWS].sort((a, b) =>
    sortOrder === "asc" ? a.score - b.score : b.score - a.score,
  );

  return (
    <div className="space-y-6">
      <SectionHeader
        title="UI primitives"
        description="Every interactive control supports default, hover, pressed, focus-visible, disabled, and loading states."
      />

      <div className="flex flex-wrap items-center gap-2">
        <Button variant="primary" onClick={() => pushToast({ message: "Primary action confirmed", onUndo: () => {} })}>
          Primary
        </Button>
        <Button variant="secondary" icon={<Filter className="h-3.5 w-3.5" strokeWidth={1.5} />}>
          Secondary
        </Button>
        <Button variant="quiet">Quiet</Button>
        <Button variant="danger" icon={<ShieldAlert className="h-3.5 w-3.5" strokeWidth={1.5} />}>
          Danger
        </Button>
        <Button variant="primary" size="sm">
          Compact 28
        </Button>
        <Button variant="primary" loading>
          Saving state
        </Button>
        <Button variant="secondary" disabled>
          Disabled
        </Button>
        <IconButton
          label="Refresh telemetry"
          variant="secondary"
          icon={<RefreshCw className="h-4 w-4" strokeWidth={1.5} />}
          onClick={() => pushToast({ message: "Telemetry refreshed" })}
        />
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <Input
          label="Token filter"
          placeholder="smpl_acct_01..."
          helpText="Prefix search inside bank scope."
          data-page-search="true"
        />
        <Input
          label="Triage note"
          defaultValue="Account 123456789"
          error="Do not paste raw account numbers (8+ digits)."
        />
        <Select
          label="Risk band"
          options={[
            { value: "all", label: "All bands" },
            { value: "high", label: "High" },
            { value: "medium", label: "Medium" },
            { value: "low", label: "Low" },
          ]}
          helpText="Filter table rows by risk band."
        />
      </div>

      <div className="flex flex-wrap items-center gap-4">
        <SegmentedControl
          label="Table density"
          value={segment}
          onChange={setSegment}
          options={[
            { value: "default", label: "Default 36px" },
            { value: "compact", label: "Compact 28px" },
          ]}
        />
        <Pill tone="neutral">Neutral</Pill>
        <Pill tone="accent">Accent</Pill>
        <Pill tone="ok">Verified</Pill>
        <Pill tone="medium">Held</Pill>
        <Pill tone="high">Blocked</Pill>
      </div>

      <Tabs
        ariaLabel="Gallery tabs"
        urlParam="gTab"
        items={[
          { id: "summary", label: "Summary", count: 3 },
          { id: "reasons", label: "Reasons", count: 5 },
          { id: "audit", label: "Audit" },
        ]}
      />

      <div className="flex flex-wrap items-center gap-2">
        <Popover
          trigger={<Button variant="secondary" size="sm">Open popover</Button>}
        >
          <p className="type-table text-ink">Anchored collision-aware popover content.</p>
        </Popover>
        <Button variant="secondary" size="sm" onClick={() => setDialogOpen(true)}>
          Open dialog
        </Button>
        <Button variant="secondary" size="sm" onClick={() => setDrawerOpen(true)}>
          Open drawer
        </Button>
        <DropdownMenu
          trigger={<Button variant="secondary" size="sm">Actions menu</Button>}
          items={[
            { id: "inspect", label: "Inspect token", onSelect: () => {} },
            { id: "flag", label: "Escalate alert", onSelect: () => {} },
            { id: "disabled", label: "M5 disabled", disabled: true, onSelect: () => {} },
          ]}
        />
      </div>

      <Table
        ariaLabel="Gallery sample table"
        density={segment}
        selectedId={selectedId}
        onSelectRow={(row) => setSelectedId(row.id)}
        sortBy="score"
        sortOrder={sortOrder}
        onSortChange={() => setSortOrder((prev) => (prev === "asc" ? "desc" : "asc"))}
        getRowId={(r) => r.id}
        rows={rows}
        columns={[
          { id: "id", header: "ID", priority: 1, render: (r) => <span className="font-mono-token">{r.id}</span> },
          { id: "token", header: "Token", priority: 2, render: (r) => <span className="font-mono-token">{r.token}</span> },
          { id: "score", header: "Score", numeric: true, sortable: true, priority: 1, render: (r) => r.score.toFixed(2) },
          { id: "count", header: "Events", numeric: true, priority: 3, render: (r) => r.count },
        ]}
      />

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <TableSkeleton rows={3} columns={4} />
        <div className="space-y-3">
          <EmptyState
            title="No held flags"
            description="No single-bank flags are awaiting corroboration."
            actionLabel="Refresh"
            onAction={() => {}}
          />
          <ErrorState
            title="Artifact schema check failed"
            description="The selected file could not be validated against the schema."
            onRetry={() => {}}
          />
        </div>
      </div>

      <Collapsible title="Key-value details & long wrapping text">
        <KeyValueList
          items={[
            { label: "Token ID", value: "smpl_acct_01_a91fc03eb4d2", mono: true },
            { label: "Payment route", value: "Cross-Border Correspondent Wire Settlement with Extended Intermediary Routing Chain and Nested Sub-Account Reference" },
            { label: "Threshold", value: "Not available" },
          ]}
        />
      </Collapsible>

      <Dialog open={dialogOpen} onOpenChange={setDialogOpen} title="Keyboard focus-trapped dialog" description="Press Esc or close to return focus to the trigger.">
        <p className="type-body text-ink-muted">Dialog body stays aligned to the 4px spacing scale.</p>
      </Dialog>

      <Drawer open={drawerOpen} onOpenChange={setDrawerOpen} title="Inspect details" description="420px right drawer.">
        <p className="type-body text-ink-muted">Drawer body renders secondary context below 1200px.</p>
      </Drawer>
    </div>
  );
}
