import { Button } from "./Button";

export interface EmptyStateProps {
  title: string;
  description: string;
  actionLabel?: string;
  onAction?: () => void;
}

export function EmptyState({
  title,
  description,
  actionLabel,
  onAction,
}: EmptyStateProps) {
  return (
    <div className="flex flex-col items-start gap-2 rounded-panel border border-line bg-surface p-6">
      <h2 className="type-section text-ink">{title}</h2>
      <p className="type-body text-ink-muted prose-measure">{description}</p>
      {actionLabel && onAction ? (
        <div className="pt-2">
          <Button variant="secondary" size="sm" onClick={onAction}>
            {actionLabel}
          </Button>
        </div>
      ) : null}
    </div>
  );
}
