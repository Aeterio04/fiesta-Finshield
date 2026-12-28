import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
  type UseMutationResult,
  type UseQueryResult,
} from "@tanstack/react-query";
import { apiFetch, type ApiClientError, type UnwrappedResponse } from "./client";
import type { components } from "./schema";
import { useAppRole } from "@/lib/roleStore";

export type Schema = components["schemas"];

export type HealthData = Schema["HealthData"];
export type MetaData = Schema["MetaData"];
export type OverviewData = Schema["OverviewData"];
export type AlertSummary = Schema["AlertSummary"];
export type AlertsListData = Schema["AlertsListData"];
export type AlertDetail = Schema["AlertDetail"];
export type TriagePatchRequest = Schema["TriagePatchRequest"];
export type TriagePatchData = Schema["TriagePatchData"];
export type NetworkGraphData = Schema["NetworkGraphData"];
export type PatternsListData = Schema["PatternsListData"];
export type NetworkEvaluationData = Schema["NetworkEvaluationData"];
export type ModelsLifecycleData = Schema["ModelsLifecycleData"];
export type ModelsTrainingData = Schema["ModelsTrainingData"];
export type PrivacyData = Schema["PrivacyData"];
export type PrivacyFirewallData = Schema["PrivacyFirewallData"];
export type AuditListData = Schema["AuditListData"];
export type DemoRunStartData = Schema["DemoRunStartData"];
export type DemoRunStateData = Schema["DemoRunStateData"];
export type DemoEvent = Schema["DemoEvent"];

export type ExperimentId = "e1" | "e2" | "e3" | "e4" | "e5" | "e7" | "e8";
export type ExperimentPayload =
  | Schema["E1BaselinesData"]
  | Schema["E2FederatedUpliftData"]
  | Schema["E3PrivacyUtilityData"]
  | Schema["E4TrustRobustnessData"]
  | Schema["E5MembershipInferenceData"]
  | Schema["E7HeldoutTypologyData"]
  | Schema["E8AblationsData"];

export interface AlertsQueryParams {
  view?:
    | "all"
    | "all_open"
    | "needs_review"
    | "high_risk"
    | "cross_bank"
    | "in_review"
    | "escalated"
    | "false_positive";
  band?: "high" | "medium" | "low";
  status?: "new" | "in_review" | "escalated" | "false_positive";
  pattern?: string;
  cross_bank?: "released" | "held" | "none";
  q?: string;
  sort?:
    | "priority"
    | "risk_band"
    | "fused_score"
    | "local_score"
    | "global_score"
    | "graph_score"
    | "ring_score"
    | "created_bucket"
    | "cross_bank"
    | "status";
  order?: "asc" | "desc";
  page?: number;
  page_size?: number;
}

export interface NetworkQueryParams {
  pattern_id?: string;
  token?: string;
  depth?: 1 | 2;
  limit?: number;
}

export interface PaginationParams {
  page?: number;
  page_size?: number;
}

export interface AuditQueryParams extends PaginationParams {
  run_id?: string;
  bank?: string;
  gate?: "1" | "2" | "none";
  outcome?: "passed" | "blocked" | "info";
  message_type?: string;
  reason?: string;
  seq_min?: number;
  seq_max?: number;
}

function retryTransientReads(failureCount: number, error: ApiClientError): boolean {
  if (error.code === "REQUEST_ABORTED" || (error.status >= 400 && error.status < 500)) {
    return false;
  }
  return failureCount < 2;
}

function buildQuery(params: Record<string, string | number | undefined>): string {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && String(v).length > 0) {
      qs.set(k, String(v));
    }
  }
  const encoded = qs.toString();
  return encoded ? `?${encoded}` : "";
}

export function useHealthQuery(): UseQueryResult<UnwrappedResponse<HealthData>, ApiClientError> {
  const { role } = useAppRole();
  return useQuery({
    queryKey: [role, "health"],
    queryFn: ({ signal }) => apiFetch<HealthData>("/api/health", { role, signal }),
    retry: retryTransientReads,
  });
}

export function useMetaQuery(): UseQueryResult<UnwrappedResponse<MetaData>, ApiClientError> {
  const { role } = useAppRole();
  return useQuery({
    queryKey: [role, "meta"],
    queryFn: ({ signal }) => apiFetch<MetaData>("/api/meta", { role, signal }),
    retry: retryTransientReads,
  });
}

export function useOverviewQuery(): UseQueryResult<UnwrappedResponse<OverviewData>, ApiClientError> {
  const { role } = useAppRole();
  return useQuery({
    queryKey: [role, "overview"],
    queryFn: ({ signal }) => apiFetch<OverviewData>("/api/overview", { role, signal }),
    retry: retryTransientReads,
  });
}

export function useAlertsQuery(
  params: AlertsQueryParams = {},
  enabled = true,
): UseQueryResult<UnwrappedResponse<AlertsListData>, ApiClientError> {
  const { role } = useAppRole();
  const queryStr = buildQuery({
    view: params.view,
    band: params.band,
    status: params.status,
    pattern: params.pattern,
    cross_bank: params.cross_bank,
    q: params.q,
    sort: params.sort,
    order: params.order,
    page: params.page,
    page_size: params.page_size,
  });
  return useQuery({
    queryKey: [role, "alerts", params],
    queryFn: ({ signal }) => apiFetch<AlertsListData>(`/api/alerts${queryStr}`, { role, signal }),
    placeholderData: keepPreviousData,
    enabled,
    retry: retryTransientReads,
  });
}

export function useAlertDetailQuery(
  alertId: string | undefined,
): UseQueryResult<UnwrappedResponse<AlertDetail>, ApiClientError> {
  const { role } = useAppRole();
  return useQuery({
    queryKey: [role, "alerts", "detail", alertId],
    queryFn: ({ signal }) =>
      apiFetch<AlertDetail>(`/api/alerts/${encodeURIComponent(alertId ?? "")}`, { role, signal }),
    enabled: Boolean(alertId),
    retry: retryTransientReads,
  });
}

export function useTriageMutation(
  alertId: string,
): UseMutationResult<UnwrappedResponse<TriagePatchData>, ApiClientError, TriagePatchRequest> {
  const { role } = useAppRole();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload) =>
      apiFetch<TriagePatchData>(`/api/alerts/${encodeURIComponent(alertId)}/triage`, {
        role,
        method: "PATCH",
        body: payload,
      }),
    retry: false,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: [role, "alerts"] });
      void queryClient.invalidateQueries({ queryKey: [role, "overview"] });
    },
  });
}

export function useNetworkQuery(
  params: NetworkQueryParams = {},
  enabled = true,
): UseQueryResult<UnwrappedResponse<NetworkGraphData>, ApiClientError> {
  const { role } = useAppRole();
  const queryStr = buildQuery({
    pattern_id: params.pattern_id,
    token: params.token,
    depth: params.depth,
    limit: params.limit,
  });
  return useQuery({
    queryKey: [role, "network", params],
    queryFn: ({ signal }) => apiFetch<NetworkGraphData>(`/api/network${queryStr}`, { role, signal }),
    placeholderData: keepPreviousData,
    enabled,
    retry: retryTransientReads,
  });
}

export function useNetworkPatternsQuery(
  enabled = true,
): UseQueryResult<UnwrappedResponse<PatternsListData>, ApiClientError> {
  const { role } = useAppRole();
  return useQuery({
    queryKey: [role, "network", "patterns"],
    queryFn: ({ signal }) => apiFetch<PatternsListData>("/api/network/patterns", { role, signal }),
    enabled,
    retry: retryTransientReads,
  });
}

export function useNetworkEvaluationQuery(
  enabled = true,
): UseQueryResult<UnwrappedResponse<NetworkEvaluationData>, ApiClientError> {
  const { role } = useAppRole();
  return useQuery({
    queryKey: [role, "network", "evaluation"],
    queryFn: ({ signal }) =>
      apiFetch<NetworkEvaluationData>("/api/network/evaluation", { role, signal }),
    enabled,
    retry: retryTransientReads,
  });
}

export function useModelsLifecycleQuery(): UseQueryResult<
  UnwrappedResponse<ModelsLifecycleData>,
  ApiClientError
> {
  const { role } = useAppRole();
  return useQuery({
    queryKey: [role, "models", "lifecycle"],
    queryFn: ({ signal }) => apiFetch<ModelsLifecycleData>("/api/models/lifecycle", { role, signal }),
    retry: retryTransientReads,
  });
}

export function useModelsTrainingQuery(
  enabled = true,
): UseQueryResult<UnwrappedResponse<ModelsTrainingData>, ApiClientError> {
  const { role } = useAppRole();
  return useQuery({
    queryKey: [role, "models", "training"],
    queryFn: ({ signal }) => apiFetch<ModelsTrainingData>("/api/models/training", { role, signal }),
    enabled,
    retry: retryTransientReads,
  });
}

export function useExperimentQuery(
  expId: ExperimentId,
  enabled = true,
): UseQueryResult<UnwrappedResponse<ExperimentPayload>, ApiClientError> {
  const { role } = useAppRole();
  return useQuery({
    queryKey: [role, "experiments", expId],
    queryFn: ({ signal }) =>
      apiFetch<ExperimentPayload>(`/api/experiments/${expId}`, { role, signal }),
    enabled,
    retry: retryTransientReads,
  });
}

export function usePrivacyQuery(): UseQueryResult<UnwrappedResponse<PrivacyData>, ApiClientError> {
  const { role } = useAppRole();
  return useQuery({
    queryKey: [role, "privacy"],
    queryFn: ({ signal }) => apiFetch<PrivacyData>("/api/privacy", { role, signal }),
    retry: retryTransientReads,
  });
}

export function usePrivacyFirewallQuery(): UseQueryResult<
  UnwrappedResponse<PrivacyFirewallData>,
  ApiClientError
> {
  const { role } = useAppRole();
  return useQuery({
    queryKey: [role, "privacy", "firewall"],
    queryFn: ({ signal }) =>
      apiFetch<PrivacyFirewallData>("/api/privacy/firewall", { role, signal }),
    retry: retryTransientReads,
  });
}

export function useAuditQuery(
  params: AuditQueryParams = {},
  enabled = true,
): UseQueryResult<UnwrappedResponse<AuditListData>, ApiClientError> {
  const { role } = useAppRole();
  const queryStr = buildQuery({
    run_id: params.run_id,
    bank: params.bank,
    gate: params.gate,
    outcome: params.outcome,
    message_type: params.message_type,
    reason: params.reason,
    seq_min: params.seq_min,
    seq_max: params.seq_max,
    page: params.page,
    page_size: params.page_size,
  });
  return useQuery({
    queryKey: [role, "audit", params],
    queryFn: ({ signal }) => apiFetch<AuditListData>(`/api/audit${queryStr}`, { role, signal }),
    placeholderData: keepPreviousData,
    enabled,
    retry: retryTransientReads,
  });
}

export function useQuarantineQuery(
  params: AuditQueryParams = {},
  enabled = true,
): UseQueryResult<UnwrappedResponse<AuditListData>, ApiClientError> {
  const { role } = useAppRole();
  const queryStr = buildQuery({
    run_id: params.run_id,
    bank: params.bank,
    gate: params.gate,
    outcome: params.outcome,
    message_type: params.message_type,
    reason: params.reason,
    seq_min: params.seq_min,
    seq_max: params.seq_max,
    page: params.page,
    page_size: params.page_size,
  });
  return useQuery({
    queryKey: [role, "quarantine", params],
    queryFn: ({ signal }) => apiFetch<AuditListData>(`/api/quarantine${queryStr}`, { role, signal }),
    placeholderData: keepPreviousData,
    enabled,
    retry: retryTransientReads,
  });
}

export function useStartDemoRunMutation(): UseMutationResult<
  UnwrappedResponse<DemoRunStartData>,
  ApiClientError,
  void
> {
  const { role } = useAppRole();
  return useMutation({
    mutationFn: () =>
      apiFetch<DemoRunStartData>("/api/demo/runs", { role, method: "POST" }),
    retry: false,
  });
}

export function useDemoRunQuery(
  runId: string | undefined,
): UseQueryResult<UnwrappedResponse<DemoRunStateData>, ApiClientError> {
  const { role } = useAppRole();
  return useQuery({
    queryKey: [role, "demo", "run", runId],
    queryFn: ({ signal }) =>
      apiFetch<DemoRunStateData>(`/api/demo/runs/${encodeURIComponent(runId ?? "")}`, {
        role,
        signal,
      }),
    enabled: Boolean(runId),
    retry: retryTransientReads,
  });
}
