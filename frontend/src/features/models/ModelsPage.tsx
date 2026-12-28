import { useSearchParams } from "react-router-dom";
import { DataBoundary, SourceBadge } from "@/components/domain";
import { EmptyState, Skeleton, Tabs } from "@/components/ui";
import {
  type Schema,
  useExperimentQuery,
  useModelsLifecycleQuery,
  useModelsTrainingQuery,
} from "@/lib/api/hooks";
import { useAppRole } from "@/lib/roleStore";
import { LifecycleTab } from "./LifecycleTab";
import { ResultsTab } from "./ResultsTab";
import { TrainingTab } from "./TrainingTab";

type E4Data = Schema["E4TrustRobustnessData"];

function ModelsSkeleton() {
  return (
    <div className="space-y-4" role="status" aria-label="Loading models page">
      <Skeleton className="h-32 w-full" />
      <Skeleton className="h-44 w-full" />
      <Skeleton className="h-64 w-full" />
    </div>
  );
}

export default function ModelsPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const { role, roleOption } = useAppRole();
  const isBankRole = roleOption.bankId !== null;
  const isSecurity = role === "security";

  const rawTab = searchParams.get("tab") ?? "lifecycle";
  const activeTab =
    rawTab === "training" || rawTab === "results" ? rawTab : "lifecycle";

  const lifecycleQuery = useModelsLifecycleQuery();
  const trainingQuery = useModelsTrainingQuery(!isSecurity);
  const e4Query = useExperimentQuery("e4", !isSecurity && activeTab === "training");

  const activeMeta =
    activeTab === "training"
      ? (trainingQuery.data?.meta ?? lifecycleQuery.data?.meta)
      : lifecycleQuery.data?.meta;

  const e4Data =
    e4Query.data?.data?.experiment_id === "e4" ? (e4Query.data.data as E4Data) : null;

  const tabItems = isSecurity
    ? [{ id: "lifecycle", label: "Lifecycle" }]
    : [
        { id: "lifecycle", label: "Lifecycle" },
        { id: "training", label: "Training" },
        { id: "results", label: "Results" },
      ];

  const handleSelectTab = (tabId: string) => {
    const next = new URLSearchParams(searchParams);
    next.set("tab", tabId);
    setSearchParams(next, { replace: true });
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 id="page-heading" tabIndex={-1} className="type-page text-ink outline-none">
            Models
          </h1>
          <p className="type-body text-ink-muted prose-measure">
            Active Global MLP release lineage, federated inner training curves, and local-vs-federated validation results.
          </p>
        </div>
        {activeMeta ? <SourceBadge source={activeMeta.source} meta={activeMeta} /> : null}
      </div>

      <Tabs
        ariaLabel="Model views"
        value={isSecurity && activeTab !== "lifecycle" ? "lifecycle" : activeTab}
        onChange={handleSelectTab}
        items={tabItems}
      />

      {isSecurity && rawTab !== "lifecycle" && (rawTab === "training" || rawTab === "results") ? (
        <EmptyState
          title="Not available for this role"
          description="Security Operator inspects model registry lineage, promotion gates, and checksums in the Lifecycle tab only."
          actionLabel="Open Lifecycle"
          onAction={() => handleSelectTab("lifecycle")}
        />
      ) : activeTab === "lifecycle" ? (
        <DataBoundary
          isLoading={lifecycleQuery.isLoading}
          error={lifecycleQuery.error}
          data={lifecycleQuery.data?.data}
          meta={lifecycleQuery.data?.meta}
          onRetry={() => void lifecycleQuery.refetch()}
          loadingFallback={<ModelsSkeleton />}
        >
          {(lcData) => (
            <LifecycleTab
              data={lcData}
              isBankRole={isBankRole}
              bankId={roleOption.bankId}
            />
          )}
        </DataBoundary>
      ) : activeTab === "training" ? (
        <DataBoundary
          isLoading={trainingQuery.isLoading}
          error={trainingQuery.error}
          data={trainingQuery.data?.data}
          meta={trainingQuery.data?.meta}
          onRetry={() => void trainingQuery.refetch()}
          loadingFallback={<ModelsSkeleton />}
        >
          {(trData) => (
            <TrainingTab
              training={trData}
              trainingMeta={trainingQuery.data?.meta}
              e4={e4Data}
              e4Meta={e4Query.data?.meta}
              e4Error={e4Query.error}
              e4Loading={e4Query.isLoading}
              onRetryE4={() => void e4Query.refetch()}
              isBankRole={isBankRole}
            />
          )}
        </DataBoundary>
      ) : (
        <ResultsTab />
      )}
    </div>
  );
}
