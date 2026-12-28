import { useState } from "react";
import { Button, Dialog } from "@/components/ui";
import type { TriagePatchRequest } from "@/lib/api/hooks";

const CONSECUTIVE_DIGITS = /\d{8,}/;

export interface TriageNoteDialogProps {
  open: boolean;
  targetStatus: TriagePatchRequest["status"] | null;
  onOpenChange: (open: boolean) => void;
  onConfirm: (status: TriagePatchRequest["status"], note?: string) => Promise<void>;
}

const STATUS_LABELS: Record<TriagePatchRequest["status"], string> = {
  new: "New",
  in_review: "In review",
  escalated: "Escalated",
  false_positive: "False positive",
};

export function TriageNoteDialog({
  open,
  targetStatus,
  onOpenChange,
  onConfirm,
}: TriageNoteDialogProps) {
  const [note, setNote] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const trimmed = note.trim();
  const validationError =
    trimmed.length > 500
      ? "Note must be 500 characters or fewer."
      : CONSECUTIVE_DIGITS.test(trimmed)
        ? "Do not paste account numbers (8 or more digits). Reference tokens instead."
        : undefined;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!targetStatus || validationError) return;
    setSubmitting(true);
    try {
      await onConfirm(targetStatus, trimmed || undefined);
      setNote("");
      onOpenChange(false);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) setNote("");
        onOpenChange(next);
      }}
      title={`Set status to ${targetStatus ? STATUS_LABELS[targetStatus] : ""}`}
      description="Optionally record a concise investigation note (never include raw account IDs)."
    >
      <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
        <div className="space-y-1">
          <label htmlFor="triage-note-input" className="type-table font-medium text-ink">
            Investigation note (optional)
          </label>
          <textarea
            id="triage-note-input"
            rows={3}
            maxLength={500}
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder="Summarize evidence using tokens and buckets only..."
            aria-invalid={Boolean(validationError) || undefined}
            aria-describedby="triage-note-help"
            className={[
              "w-full rounded-control border bg-surface p-2.5 type-body text-ink placeholder:text-ink-faint",
              validationError ? "border-risk-high" : "border-line-strong",
            ].join(" ")}
          />
          <p
            id="triage-note-help"
            className={validationError ? "type-meta text-risk-high" : "type-meta text-ink-muted"}
          >
            {validationError ?? `${trimmed.length}/500 characters`}
          </p>
        </div>

        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            type="submit"
            variant={targetStatus === "escalated" ? "danger" : "primary"}
            loading={submitting}
            disabled={Boolean(validationError)}
          >
            Confirm
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
