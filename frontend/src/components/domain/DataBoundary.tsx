import React from "react";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorState } from "@/components/ui/ErrorState";
import { Skeleton } from "@/components/ui/Skeleton";
import type { ApiMeta } from "@/lib/api/client";

export interface DataBoundaryProps<T> {
  isLoading: boolean;
  error: Error | null;
  data: T | null | undefined;
  meta?: ApiMeta;
  isEmpty?: (data: T) => boolean;
  onRetry?: () => void;
  loadingFallback?: React.ReactNode;
  emptyTitle?: string;
  emptyDescription?: string;
  children: (data: T, meta?: ApiMeta) => React.ReactNode;
}

export function DataBoundary<T>({
  isLoading,
  error,
  data,
  meta,
  isEmpty,
  onRetry,
  loadingFallback,
  emptyTitle = "No records found",
  emptyDescription = "Adjust the active filters or wait for new events.",
  children,
}: DataBoundaryProps<T>) {
  if (isLoading && !data) {
    return (
      loadingFallback ?? (
        <div className="space-y-3 rounded-panel border border-line bg-surface p-6">
          <Skeleton className="h-5 w-48" />
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-4 w-2/3" />
        </div>
      )
    );
  }

  if (error) {
    return (
      <ErrorState
        title="Unable to load data"
        description={error.message || "The API request did not complete."}
        onRetry={onRetry}
      />
    );
  }

  if (meta?.source === "unavailable" || data === null || data === undefined) {
    const reason =
      meta?.notes?.[0] ?? "Not available. This pipeline stage has not produced results yet.";
    return (
      <EmptyState
        title="Not available"
        description={reason}
        actionLabel={onRetry ? "Retry" : undefined}
        onAction={onRetry}
      />
    );
  }

  if (isEmpty && isEmpty(data)) {
    return <EmptyState title={emptyTitle} description={emptyDescription} />;
  }

  return <>{children(data, meta)}</>;
}
