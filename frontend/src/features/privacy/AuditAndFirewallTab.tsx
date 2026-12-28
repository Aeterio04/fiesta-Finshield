import { useMemo, useState } from "react";
import { Download, RefreshCw, ShieldAlert, X } from "lucide-react";
import { BankBadge, DataBoundary } from "@/components/domain";
import {
  Button,
  Drawer,
  EmptyState,
  Input,
  KeyValueList,
  Pill,
  Select,
  Table,
  TableSkeleton,
  Tooltip,
  type TableColumn,
} from "@/components/ui";
import {
  type AuditQueryParams,
  type PrivacyFirewallData,
  type Schema,
  useAuditQuery,
  useQuarantineQuery,
} from "@/lib/api/hooks";
import { buildCsvDocument } from "@/lib/csv";
import { formatBytes, formatCount } from "@/lib/format";
import {
  formatSecurityEventHeadline,
  getPlainReasonLabel,
  MESSAGE_TYPE_PLAIN,
} from "@/lib/securityCodes";

type AuditEventItem = Schema["AuditEvent"];

interface AuditAndFirewallTabProps {
  mode: "audit" | "quarantine";
  firewall: PrivacyFirewallData | null;
  firewallLoading: boolean;
  firewallError: Error | null;
  onRetryFirewall: () => void;
  isBankRole: boolean;
  isMock: boolean;
  filters: {
    run_id?: string;
    bank: string;
    gate: string;
    outcome: string;
    message_type: string;
    reason: string;
    seq_min: string;
    seq_max: string;
    page: number;
    seqHighlight: number | null;
  };
  onUpdateFilters: (updates: Record<string, string | null>) => void;
  onClearFilters: () => void;
}

export function AuditAndFirewallTab({
  mode,
  firewall,
  firewallLoading,
  firewallError,
  onRetryFirewall,
  isBankRole,
  isMock,
  filters,
  onUpdateFilters,
  onClearFilters,
}: AuditAndFirewallTabProps) {
  const isQuarantine = mode === "quarantine";
  const [selectedEvent, setSelectedEvent] = useState<AuditEventItem | null>(null);
  const [dismissedSeq, setDismissedSeq] = useState<number | null>(null);
  const [seenTopSeq, setSeenTopSeq] = useState<number | null>(null);

  const queryParams: AuditQueryParams = {
    run_id: filters.run_id || undefined,
    bank: !isBankRole && filters.bank ? filters.bank : undefined,
    gate: filters.gate === "1" || filters.gate === "2" || filters.gate === "none" ? filters.gate : undefined,
    outcome:
      !isQuarantine &&
      (filters.outcome === "passed" || filters.outcome === "blocked" || filters.outcome === "info")
        ? filters.outcome
        : undefined,
    message_type: filters.message_type || undefined,
    reason: filters.reason || undefined,
    seq_min: filters.seq_min ? Number(filters.seq_min) || undefined : undefined,
    seq_max: filters.seq_max ? Number(filters.seq_max) || undefined : undefined,
    page: filters.page,
    page_size: 50,
  };

  const auditQuery = useAuditQuery(queryParams, !isQuarantine);
  const quarantineQuery = useQuarantineQuery(queryParams, isQuarantine);
  const activeQuery = isQuarantine ? quarantineQuery : auditQuery;
  const listData = activeQuery.data?.data;
  const items = listData?.items ?? [];

  // Derive deep-linked event (?seq= from Live run) cleanly without synchronous effect setState
  const deepLinkedEvent =
    filters.seqHighlight && dismissedSeq !== filters.seqHighlight
      ? (items.find((i) => i.seq === filters.seqHighlight) ?? null)
      : null;
  const activeEvent = selectedEvent ?? deepLinkedEvent;

  // "New events" indicator vs auto-jumping rows while reading
  const latestSeq = items[0]?.seq ?? null;
  const hasNewerEvents = seenTopSeq !== null && latestSeq !== null && latestSeq > seenTopSeq;

  const rankedReasons = useMemo(() => {
    if (!firewall) return [];
    const grouped = new Map<string, { label: string; code: string; gate: "1" | "2"; count: number }>();
    for (const r of firewall.by_gate_and_reason) {
      const label = getPlainReasonLabel(r.reason_code);
      const key = `${r.gate}:${r.reason_code}`;
      const existing = grouped.get(key);
      if (existing) existing.count += r.count;
      else grouped.set(key, { label, code: r.reason_code, gate: r.gate, count: r.count });
    }
    return Array.from(grouped.values()).sort((a, b) => b.count - a.count);
  }, [firewall]);

  const maxReasonCount = Math.max(1, ...rankedReasons.map((r) => r.count));

  const activeChips: Array<{ key: string; label: string; clear: () => void }> = [];
  if (filters.run_id) activeChips.push({ key: "run_id", label: `Run: ${filters.run_id}`, clear: () => onUpdateFilters({ run_id: null }) });
  if (!isBankRole && filters.bank) activeChips.push({ key: "bank", label: `Bank: ${filters.bank}`, clear: () => onUpdateFilters({ bank: null }) });
  if (filters.gate) activeChips.push({ key: "gate", label: `Gate: ${filters.gate}`, clear: () => onUpdateFilters({ gate: null }) });
  if (!isQuarantine && filters.outcome) activeChips.push({ key: "outcome", label: `Outcome: ${filters.outcome}`, clear: () => onUpdateFilters({ outcome: null }) });
  if (filters.message_type) activeChips.push({ key: "msg", label: `Type: ${filters.message_type}`, clear: () => onUpdateFilters({ message_type: null }) });
  if (filters.reason) activeChips.push({ key: "reason", label: `Reason: ${filters.reason}`, clear: () => onUpdateFilters({ reason: null }) });
  if (filters.seq_min || filters.seq_max) {
    activeChips.push({
      key: "seq",
      label: `Seq ${filters.seq_min || "1"}–${filters.seq_max || "max"}`,
      clear: () => onUpdateFilters({ seq_min: null, seq_max: null }),
    });
  }

  const handleExportCsv = () => {
    const csvText = buildCsvDocument(
      ["Seq", "Timestamp", "Bank", "MessageType", "Gate", "Outcome", "ReasonCode", "ReasonText", "Signature", "Bytes"],
      items.map((e) => [
        e.seq,
        e.at,
        e.bank,
        e.message_type ?? "Not available",
        e.gate,
        e.outcome,
        e.reason_code,
        e.reason_text,
        e.signature,
        e.bytes,
      ]),
      isMock ? "Source: Sample data (metadata only)" : "Source: Audit metadata export",
    );
    const blob = new Blob([csvText], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = isQuarantine ? "finshield-quarantine-metadata.csv" : "finshield-audit-metadata.csv";
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  const columns: readonly TableColumn<AuditEventItem>[] = [
    { id: "seq", header: "Seq", numeric: true, priority: 1, render: (e) => <span className="font-mono-token">{e.seq}</span> },
    { id: "at", header: "Time", priority: 2, render: (e) => <span className="type-meta tabular-nums">{e.at.slice(0, 19).replace("T", " ")}</span> },
    { id: "bank", header: "Bank", priority: 1, render: (e) => (e.bank.startsWith("bank_") ? <BankBadge bank={e.bank} /> : e.bank) },
    { id: "mtype", header: "Message", priority: 1, render: (e) => (e.message_type ? (MESSAGE_TYPE_PLAIN[e.message_type] ?? e.message_type) : "Unknown") },
    { id: "gate", header: "Gate", priority: 2, render: (e) => (e.gate === "none" ? "Server" : `Gate ${e.gate}`) },
    {
      id: "outcome",
      header: "Outcome",
      priority: 1,
      render: (e) => (
        <Pill tone={e.outcome === "blocked" ? "high" : e.outcome === "passed" ? "ok" : "neutral"}>
          {e.outcome}
        </Pill>
      ),
    },
    {
      id: "reason",
      header: "Reason",
      priority: 1,
      render: (e) => (
        <Tooltip content={`Rule code: ${e.reason_code}`}>
          <span className="text-ink truncate max-w-[200px] inline-block align-bottom">
            {getPlainReasonLabel(e.reason_code)}
          </span>
        </Tooltip>
      ),
    },
    { id: "sig", header: "Signature", priority: 3, render: (e) => e.signature },
    { id: "bytes", header: "Bytes", numeric: true, priority: 2, render: (e) => formatBytes(e.bytes) },
  ];

  const startItem = listData && listData.total_items > 0 ? (listData.page - 1) * listData.page_size + 1 : 0;
  const endItem = listData ? Math.min(listData.total_items, listData.page * listData.page_size) : 0;

  return (
    <div className="space-y-5">
      {/* 1. Two-gate flow diagram */}
      <DataBoundary
        isLoading={firewallLoading}
        error={firewallError}
        data={firewall}
        onRetry={onRetryFirewall}
        loadingFallback={
          <div className="rounded-panel border border-line bg-surface p-4 h-36 animate-pulse" />
        }
      >
        {(fw) => (
          <div className="space-y-4">
            <section aria-label="Two-gate security pipeline" className="rounded-panel border border-line bg-surface p-4 space-y-3">
              <div className="grid grid-cols-1 min-[900px]:grid-cols-[1fr_auto_1fr_auto_1fr_auto_1fr] gap-2 items-center">
                <div className="rounded-control border border-line bg-surface-sunken/50 p-3">
                  <p className="type-meta text-ink-muted">1. Inside each bank</p>
                  <p className="type-table font-medium text-ink">Tokeniser & local scorer</p>
                  <p className="type-meta text-ink-muted">Raw fields blocked before leaving.</p>
                </div>

                <span aria-hidden="true" className="hidden min-[900px]:inline text-ink-muted">{"->"}</span>

                <button
                  type="button"
                  onClick={() => onUpdateFilters({ gate: filters.gate === "1" ? null : "1" })}
                  className={[
                    "text-left rounded-control border p-3 transition-colors duration-fast",
                    filters.gate === "1" ? "border-accent bg-accent-soft" : "border-line hover:bg-surface-sunken",
                  ].join(" ")}
                >
                  <p className="type-meta text-ink-muted">2. Gate 1 (bank side)</p>
                  <p className="type-table font-semibold tabular-nums text-ink">
                    {formatCount(fw.gate1_passed)} passed · {formatCount(fw.gate1_blocked)} blocked
                  </p>
                  <p className="type-meta text-ink-muted">Checks inside the bank, before anything is sent.</p>
                </button>

                <span aria-hidden="true" className="hidden min-[900px]:inline text-ink-muted">{"->"}</span>

                <button
                  type="button"
                  onClick={() => onUpdateFilters({ gate: filters.gate === "2" ? null : "2" })}
                  className={[
                    "text-left rounded-control border p-3 transition-colors duration-fast",
                    filters.gate === "2" ? "border-accent bg-accent-soft" : "border-line hover:bg-surface-sunken",
                  ].join(" ")}
                >
                  <p className="type-meta text-ink-muted">3. Gate 2 (server side)</p>
                  <p className="type-table font-semibold tabular-nums text-ink">
                    {formatCount(fw.gate2_passed)} passed · {formatCount(fw.gate2_blocked)} blocked
                  </p>
                  <p className="type-meta text-ink-muted">Checks at the server: sender, signature, freshness and format.</p>
                </button>

                <span aria-hidden="true" className="hidden min-[900px]:inline text-ink-muted">{"->"}</span>

                <button
                  type="button"
                  onClick={() => onUpdateFilters({ outcome: filters.outcome === "blocked" ? null : "blocked" })}
                  className={[
                    "text-left rounded-control border p-3 transition-colors duration-fast",
                    filters.outcome === "blocked" ? "border-risk-high bg-risk-high-soft" : "border-line hover:bg-surface-sunken",
                  ].join(" ")}
                >
                  <p className="type-meta text-ink-muted">4. Quarantine</p>
                  <p className="type-table font-semibold tabular-nums text-risk-high">
                    {formatCount(fw.quarantine_count)} metadata records
                  </p>
                  <p className="type-meta text-ink-muted">Metadata only; payloads never stored.</p>
                </button>
              </div>

              {!isBankRole && Object.keys(fw.by_bank ?? {}).length > 0 ? (
                <div className="flex flex-wrap items-center gap-2 border-t border-line pt-2.5">
                  <span className="type-meta text-ink-muted">Filter by bank:</span>
                  {Object.entries(fw.by_bank ?? {})
                    .sort(([a], [b]) => a.localeCompare(b))
                    .map(([b, c]) => (
                      <button
                        key={b}
                        type="button"
                        onClick={() => onUpdateFilters({ bank: filters.bank === b ? null : b })}
                        className={[
                          "inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 type-meta tabular-nums transition-colors duration-fast",
                          filters.bank === b ? "border-accent bg-accent-soft text-accent" : "border-line bg-surface hover:bg-surface-sunken text-ink",
                        ].join(" ")}
                      >
                        <span>{b.replace("bank_", "Bank ")}</span>
                        <span className="text-ink-muted">({c.passed} / {c.blocked})</span>
                      </button>
                    ))}
                </div>
              ) : null}
            </section>

            {/* 2 & 6. Ranked rejection reasons + Channel A/B bytes */}
            <div className="grid grid-cols-1 min-[1024px]:grid-cols-[1.35fr_1fr] gap-4 items-start">
              <section aria-label="Ranked rejection reasons" className="rounded-panel border border-line bg-surface p-4 space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <h2 className="type-section text-ink">Blocked message reasons</h2>
                  <span className="type-meta tabular-nums text-ink-muted">
                    {formatCount(fw.total_blocked)} total blocked
                  </span>
                </div>

                {rankedReasons.length === 0 ? (
                  <p className="type-table text-ink-muted">
                    No messages were blocked in this run. Zero rejections only reflects observed traffic and is not proof of safety.
                  </p>
                ) : (
                  <div className="space-y-2">
                    {rankedReasons.map((r) => (
                      <button
                        key={`${r.gate}-${r.code}`}
                        type="button"
                        onClick={() => onUpdateFilters({ gate: r.gate, reason: r.code })}
                        className="w-full text-left space-y-1 rounded-control p-1.5 hover:bg-surface-sunken"
                      >
                        <div className="flex items-center justify-between gap-2 type-table">
                          <Tooltip content={`Rule code: ${r.code} (Gate ${r.gate})`}>
                            <span className="font-medium text-ink">
                              {r.label} <span className="type-meta text-ink-muted">· Gate {r.gate}</span>
                            </span>
                          </Tooltip>
                          <span className="tabular-nums font-mono-token text-ink">{formatCount(r.count)}</span>
                        </div>
                        <div className="h-2 w-full rounded-full bg-surface-sunken overflow-hidden">
                          <div
                            className="h-full rounded-full bg-risk-high"
                            style={{ width: `${Math.max(4, Math.round((r.count / maxReasonCount) * 100))}%` }}
                          />
                        </div>
                      </button>
                    ))}
                  </div>
                )}
              </section>

              <section aria-label="Channel A and Channel B bytes" className="rounded-panel border border-line bg-surface p-4 space-y-3">
                <h2 className="type-section text-ink">Traffic by channel</h2>
                <div className="space-y-2.5">
                  <div className="rounded-control border border-line bg-surface-sunken/40 p-3 space-y-0.5">
                    <p className="type-meta text-ink-muted">Channel A · Model updates (M1, M2)</p>
                    <p className="type-section tabular-nums text-ink">
                      {formatBytes(fw.channel_traffic.channel_a_bytes)}{" "}
                      <span className="type-meta text-ink-muted">
                        ({formatCount(fw.channel_traffic.channel_a_messages)} messages)
                      </span>
                    </p>
                  </div>
                  <div className="rounded-control border border-line bg-surface-sunken/40 p-3 space-y-0.5">
                    <p className="type-meta text-ink-muted">Channel B · Edges & flags (M3, M4, M6)</p>
                    <p className="type-section tabular-nums text-ink">
                      {formatBytes(fw.channel_traffic.channel_b_bytes)}{" "}
                      <span className="type-meta text-ink-muted">
                        ({formatCount(fw.channel_traffic.channel_b_messages)} messages)
                      </span>
                    </p>
                  </div>
                </div>
              </section>
            </div>
          </div>
        )}
      </DataBoundary>

      {/* 3. Filters + New events + CSV export */}
      <section aria-label="Audit metadata log" className="space-y-3">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div className="flex flex-wrap items-end gap-2">
            {!isBankRole ? (
              <Select
                label="Bank"
                value={filters.bank}
                onChange={(e) => onUpdateFilters({ bank: e.target.value || null })}
                options={[
                  { value: "", label: "All banks" },
                  { value: "bank_A", label: "Bank A" },
                  { value: "bank_B", label: "Bank B" },
                  { value: "bank_C", label: "Bank C" },
                  { value: "bank_D", label: "Bank D" },
                ]}
              />
            ) : null}
            <Select
              label="Gate"
              value={filters.gate}
              onChange={(e) => onUpdateFilters({ gate: e.target.value || null })}
              options={[
                { value: "", label: "All gates" },
                { value: "1", label: "Gate 1 (bank)" },
                { value: "2", label: "Gate 2 (server)" },
                { value: "none", label: "Server / release" },
              ]}
            />
            {!isQuarantine ? (
              <Select
                label="Outcome"
                value={filters.outcome}
                onChange={(e) => onUpdateFilters({ outcome: e.target.value || null })}
                options={[
                  { value: "", label: "All outcomes" },
                  { value: "passed", label: "Passed" },
                  { value: "blocked", label: "Blocked" },
                  { value: "info", label: "Info" },
                ]}
              />
            ) : null}
            <Select
              label="Message type"
              value={filters.message_type}
              onChange={(e) => onUpdateFilters({ message_type: e.target.value || null })}
              options={[
                { value: "", label: "All types" },
                { value: "M1", label: "M1 · Model" },
                { value: "M2", label: "M2 · Update" },
                { value: "M3", label: "M3 · Edges" },
                { value: "M4", label: "M4 · Flag" },
                { value: "M5", label: "M5 · Disabled" },
                { value: "M6", label: "M6 · Hint" },
              ]}
            />
            <Input
              label="Reason"
              placeholder="Rule or reason..."
              value={filters.reason}
              onChange={(e) => onUpdateFilters({ reason: e.target.value || null })}
              className="w-40"
            />
            <Input
              label="Seq min"
              placeholder="1"
              value={filters.seq_min}
              onChange={(e) => onUpdateFilters({ seq_min: e.target.value || null })}
              className="w-20"
            />
            <Input
              label="Seq max"
              placeholder="Max"
              value={filters.seq_max}
              onChange={(e) => onUpdateFilters({ seq_max: e.target.value || null })}
              className="w-20"
            />
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="secondary"
              size="sm"
              icon={<RefreshCw className="h-3.5 w-3.5" strokeWidth={1.5} />}
              onClick={() => {
                setSeenTopSeq(latestSeq);
                void activeQuery.refetch();
              }}
            >
              {hasNewerEvents ? "New events" : "Refresh"}
            </Button>
            <Button
              variant="secondary"
              size="sm"
              icon={<Download className="h-3.5 w-3.5" strokeWidth={1.5} />}
              onClick={handleExportCsv}
              disabled={items.length === 0}
            >
              Export CSV
            </Button>
          </div>
        </div>

        {activeChips.length > 0 ? (
          <div className="flex flex-wrap items-center gap-2">
            {activeChips.map((chip) => (
              <button
                key={chip.key}
                type="button"
                onClick={chip.clear}
                className="inline-flex h-6 items-center gap-1 rounded-full border border-line-strong bg-surface-sunken px-2 type-meta text-ink hover:bg-surface"
              >
                <span>{chip.label}</span>
                <X className="h-3 w-3" strokeWidth={1.5} />
              </button>
            ))}
            <Button variant="quiet" size="sm" onClick={onClearFilters}>
              Clear all
            </Button>
          </div>
        ) : null}

        <DataBoundary
          isLoading={activeQuery.isLoading}
          error={activeQuery.error}
          data={listData}
          meta={activeQuery.data?.meta}
          onRetry={() => void activeQuery.refetch()}
          loadingFallback={<TableSkeleton rows={8} columns={7} />}
        >
          {(d) =>
            d.items.length === 0 ? (
              <EmptyState
                title={isQuarantine ? "No blocked messages in quarantine" : "No matching audit events"}
                description={
                  isQuarantine
                    ? "No messages were blocked in this run. Zero rejections does not prove absence of leakage."
                    : "Adjust or clear active filters to view audit metadata."
                }
                actionLabel={activeChips.length > 0 ? "Clear all" : undefined}
                onAction={activeChips.length > 0 ? onClearFilters : undefined}
              />
            ) : (
              <div className="space-y-3">
                <Table
                  ariaLabel={isQuarantine ? "Quarantined metadata events" : "Security audit metadata log"}
                  columns={columns}
                  rows={d.items}
                  getRowId={(e) => String(e.seq)}
                  selectedId={
                    activeEvent ? String(activeEvent.seq) : filters.seqHighlight ? String(filters.seqHighlight) : null
                  }
                  onSelectRow={(ev) => {
                    setSeenTopSeq(latestSeq);
                    setSelectedEvent(ev);
                  }}
                />

                <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                  <span className="type-meta tabular-nums text-ink-muted">
                    Showing {formatCount(startItem)}–{formatCount(endItem)} of {formatCount(d.total_items)} metadata events
                  </span>
                  <div className="flex items-center gap-2">
                    <Button
                      variant="secondary"
                      size="sm"
                      disabled={d.page <= 1}
                      onClick={() => onUpdateFilters({ page: String(d.page - 1) })}
                    >
                      Previous
                    </Button>
                    <span className="type-meta tabular-nums text-ink-muted">
                      Page {d.page} of {Math.max(1, d.total_pages)}
                    </span>
                    <Button
                      variant="secondary"
                      size="sm"
                      disabled={d.page >= d.total_pages}
                      onClick={() => onUpdateFilters({ page: String(d.page + 1) })}
                    >
                      Next
                    </Button>
                  </div>
                </div>
              </div>
            )
          }
        </DataBoundary>
      </section>

      {/* Allow-listed Metadata Event Drawer (all strings rendered strictly as React text nodes) */}
      <Drawer
        open={Boolean(activeEvent)}
        onOpenChange={(open) => {
          if (!open) {
            setSelectedEvent(null);
            if (filters.seqHighlight) setDismissedSeq(filters.seqHighlight);
          }
        }}
        title={activeEvent ? `Audit event #${activeEvent.seq}` : "Audit event"}
        description="Allow-listed metadata only. Message payloads are never stored or displayed."
      >
        {activeEvent ? (
          <div className="space-y-4">
            <div className="flex items-start gap-2 rounded-control border border-line bg-surface-sunken px-3 py-2 type-table text-ink">
              <ShieldAlert className="h-4 w-4 text-ink-muted shrink-0 mt-0.5" strokeWidth={1.5} />
              <span>
                {formatSecurityEventHeadline(
                  activeEvent.bank,
                  activeEvent.gate,
                  activeEvent.outcome,
                  activeEvent.reason_code,
                )}
              </span>
            </div>

            <KeyValueList
              items={[
                { label: "Sequence", value: formatCount(activeEvent.seq) },
                { label: "Timestamp", value: activeEvent.at },
                { label: "Bank", value: activeEvent.bank },
                {
                  label: "Message type",
                  value: activeEvent.message_type
                    ? (MESSAGE_TYPE_PLAIN[activeEvent.message_type] ?? activeEvent.message_type)
                    : "Unknown",
                },
                { label: "Gate", value: activeEvent.gate === "none" ? "Server / Release" : `Gate ${activeEvent.gate}` },
                { label: "Outcome", value: activeEvent.outcome },
                { label: "Plain reason", value: getPlainReasonLabel(activeEvent.reason_code) },
                { label: "Rule code", value: <span className="font-mono-token">{activeEvent.reason_code}</span> },
                { label: "Reason detail", value: activeEvent.reason_text },
                { label: "Signature", value: activeEvent.signature },
                { label: "Payload size", value: formatBytes(activeEvent.bytes) },
              ]}
            />
          </div>
        ) : null}
      </Drawer>
    </div>
  );
}
