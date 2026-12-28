import { Button } from "./Button";

export interface ErrorStateProps {
  title: string;
  description: string;
  actionLabel?: string;
  onRetry?: () => void;
}

export function ErrorState({
  title,
  description,
  actionLabel = "Retry",
  onRetry,
}: ErrorStateProps) {
  return (
    <div
      role="alert"
      className="flex flex-col items-start gap-2 rounded-panel border border-risk-high bg-risk-high-soft p-6"
    >
      <h2 className="type-section text-risk-high">{title}</h2>
      <p className="type-body text-ink prose-measure">{description}</p>
      {onRetry ? (
        <div className="pt-2">
          <Button variant="secondary" size="sm" onClick={onRetry}>
            {actionLabel}
          </Button>
        </div>
      ) : null}
    </div>
  );
}
