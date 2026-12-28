"""Strict allow-list Pydantic response models (extra='forbid' on all models)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Generic, Literal, Optional, TypeVar, Union

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")

SourceStatus = Literal["live", "mock", "mixed", "unavailable"]
RiskBand = Literal["high", "medium", "low"]
CrossBankRelease = Literal["released", "held", "none"]
TriageStatus = Literal["new", "in_review", "escalated", "false_positive"]


class MetaInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: SourceStatus
    generated_at: datetime
    run_id: Optional[str] = None
    model_version: Optional[str] = None
    seeds: list[int] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class ApiResponse(BaseModel, Generic[T]):
    model_config = ConfigDict(extra="forbid")

    data: Optional[T] = None
    meta: MetaInfo


class ErrorDetail(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    message: str
    hint: str


class ErrorResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    error: ErrorDetail


# --- Health & Meta ---


class ArtifactReadinessItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    artifact: str
    status: SourceStatus
    reason: Optional[str] = None


class HealthData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["ok", "degraded"]
    mode: Literal["dev", "demo"]
    ml_ready: bool
    artifacts: list[ArtifactReadinessItem]


class RoleDescriptor(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    label: str
    bank_id: Optional[str] = None
    can_trigger_demo: bool
    can_triage: bool


class PageAvailability(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page: str
    allowed: bool
    scope_summary: str
    data_status: SourceStatus


class MetaDatasetInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    synthetic: bool
    partition_rule: str
    feature_schema_version: str
    protocol_version: str
    primary_seed: Optional[int] = None


class MetaData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    active_role: RoleDescriptor
    roles: list[RoleDescriptor]
    dataset: MetaDatasetInfo
    versions: dict[str, Optional[str]]
    pages: list[PageAvailability]


# --- Overview ---


class SplitMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid")

    split: str
    window: str
    rows: Optional[int] = None
    prevalence: Optional[float] = None


class OverviewParticipant(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bank_id: str
    status: str
    is_own_bank: Optional[bool] = None
    verified: Optional[bool] = None
    transaction_count: Optional[int] = None
    entity_count: Optional[int] = None
    prevalence_train: Optional[float] = None
    prevalence_val: Optional[float] = None
    prevalence_test: Optional[float] = None
    active_model_version: Optional[str] = None


class PipelineSpeedCounts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    instant_scored_events: Optional[int] = None
    near_real_time_edges: Optional[int] = None
    near_real_time_flags: Optional[int] = None
    near_real_time_hints_released: Optional[int] = None
    periodic_completed_cycles: Optional[int] = None
    blocked_before_egress: Optional[int] = None


class OverviewAlertCounts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_open: int
    by_bank: dict[str, int]
    by_band: dict[str, int]
    by_bank_and_band: dict[str, dict[str, int]] = Field(default_factory=dict)


class OverviewData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status_facts: list[str]
    active_global_model_version: Optional[str] = None
    latest_federated_job_id: Optional[str] = None
    splits: list[SplitMetrics]
    participants: list[OverviewParticipant]
    alert_counts: OverviewAlertCounts
    pipeline_counts: PipelineSpeedCounts
    honest_claims: list[str]


# --- Alerts & Investigation ---


class AlertSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    bank: str
    created_bucket: str
    risk_band: RiskBand
    fused_score: Optional[float] = None
    threshold: Optional[float] = None
    local_score: Optional[float] = None
    global_score: Optional[float] = None
    graph_score: Optional[float] = None
    ring_score: Optional[float] = None
    sender_token: str
    receiver_token: Optional[str] = None
    amount_bucket: Optional[str] = None
    payment_format: Optional[str] = None
    pattern_types: list[str] = Field(default_factory=list)
    cross_bank: CrossBankRelease
    triage_status: TriageStatus


class AlertCountsSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total: int
    by_bank: dict[str, int]
    by_band: dict[str, int]
    by_status: dict[str, int]
    by_view: dict[str, int] = Field(default_factory=dict)


class RelatedAlertRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    risk_band: RiskBand
    triage_status: TriageStatus
    created_bucket: str
    fused_score: Optional[float] = None
    role_in_alert: Literal["sender", "receiver", "both"]


class TypicalComponentScores(BaseModel):
    model_config = ConfigDict(extra="forbid")

    local_score: Optional[float] = None
    global_score: Optional[float] = None
    graph_score: Optional[float] = None


class AlertsListData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    counts_only: bool = False
    counts: AlertCountsSummary
    items: list[AlertSummary]
    page: int
    page_size: int
    total_items: int
    total_pages: int


class AlertReason(BaseModel):
    model_config = ConfigDict(extra="forbid")

    feature: str
    label: str
    value_display: str
    contribution: float
    direction: Literal["positive", "negative"]


class AlertHint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    corroboration_band: str
    component_size: Optional[int] = None
    component_bank_count: Optional[int] = None
    pattern_types: list[str] = Field(default_factory=list)
    expires_bucket: Optional[str] = None


class GraphNode(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str
    kind: Literal["account", "entity"]
    risk_band: RiskBand
    bank_count: Optional[int] = None
    is_subject: bool = False


class GraphEdge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str
    target: str
    amount_bucket: str
    time_bucket: str
    count: int


class AlertNeighbourhood(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nodes: list[GraphNode]
    edges: list[GraphEdge]


class AlertTimelineEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    seq: int
    bucket: str
    kind: str
    title: str
    detail: str


class AlertVersions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: Optional[str] = None
    feature_schema: Optional[str] = None
    calibration: Optional[str] = None
    token_period: Optional[str] = None


class TriageHistoryEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: TriageStatus
    changed_by_role: str
    changed_at: datetime
    note: Optional[str] = None


class AlertDetail(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: AlertSummary
    reasons: list[AlertReason]
    reasons_scope_note: str
    hint: Optional[AlertHint] = None
    neighbourhood: AlertNeighbourhood
    timeline: list[AlertTimelineEvent]
    versions: AlertVersions
    triage_history: list[TriageHistoryEntry]
    related_alerts: list[RelatedAlertRef] = Field(default_factory=list)
    typical_scores: Optional[TypicalComponentScores] = None


class TriagePatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: TriageStatus
    note: Optional[str] = Field(default=None, max_length=500)


class TriagePatchData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    alert_id: str
    triage_status: TriageStatus
    history: list[TriageHistoryEntry]


# --- Network & Graph ---


class NetworkReleaseSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    k_threshold: int
    hints_released: int
    hints_held_k_lt_2: int
    rate_limit_blocks: int


class NetworkGraphData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nodes: list[GraphNode]
    edges: list[GraphEdge]
    shown_nodes: int
    total_nodes: int
    shown_edges: int
    total_edges: int
    release_summary: NetworkReleaseSummary


class Pattern(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    type: str
    ring_score: Optional[float] = None
    component_size: int
    bank_count: Optional[int] = None
    release_status: Literal["released", "held", "expired"]
    tokens: list[str] = Field(default_factory=list)


class PatternsListData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[Pattern]
    total: int
    tokens_redacted: bool = False


class TypologyEvalRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    typology: str
    evaluation_only: bool
    attempt_count: Optional[int] = None
    local_only_precision: Optional[float] = None
    local_only_recall: Optional[float] = None
    local_only_coverage: Optional[float] = None
    channel_b_precision: Optional[float] = None
    channel_b_recall: Optional[float] = None
    channel_b_coverage: Optional[float] = None


class NetworkEvaluationData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prevalence: Optional[float] = None
    local_only_overall_recall: Optional[float] = None
    channel_b_overall_recall: Optional[float] = None
    matching_rule: str
    rows: list[TypologyEvalRow]


# --- Models & Training ---


class GateCheckItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    value: Optional[Union[float, bool, str]] = None
    limit: Optional[Union[float, bool, str]] = None
    comparator: str
    passed: bool
    detail: str


class MetricWithPrevalence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pr_auc: Optional[float] = None
    recall_at_fpr: Optional[float] = None
    fpr: Optional[float] = None
    brier_score: Optional[float] = None
    prevalence: Optional[float] = None


class ModelPrivacyTag(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Optional[str] = None
    unit: Optional[str] = None
    epsilon: Optional[float] = None
    delta: Optional[float] = None
    accountant: Optional[str] = None


class ModelMetricsBundle(BaseModel):
    model_config = ConfigDict(extra="forbid")

    global_metrics: MetricWithPrevalence
    per_bank: dict[str, MetricWithPrevalence] = Field(default_factory=dict)


class ModelVersion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str
    parent: Optional[str] = None
    cycle: Optional[int] = None
    status: str
    alias: Optional[str] = None
    gate_mode: Optional[str] = None
    is_drill: bool = False
    promoted_bucket: Optional[str] = None
    sha256: Optional[str] = None
    verified_banks: list[str] = Field(default_factory=list)
    verified_bank_count: Optional[int] = None
    expected_bank_count: int = 4
    job_id: Optional[str] = None
    data_hash: Optional[str] = None
    feature_hash: Optional[str] = None
    code_hash: Optional[str] = None
    round_ids: list[int] = Field(default_factory=list)
    history: list[str] = Field(default_factory=list)
    metrics: ModelMetricsBundle
    privacy: ModelPrivacyTag
    gates: list[GateCheckItem] = Field(default_factory=list)


class ModelCycleSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cycle_id: int
    train_window: str
    eval_window: str
    rounds_completed: int
    status: str
    gate_mode: str
    candidate_version: str


class RollbackSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rollback_id: Optional[str] = None
    from_version: Optional[str] = None
    to_version: Optional[str] = None
    reason: Optional[str] = None
    verified_banks: list[str] = Field(default_factory=list)
    triggered_at: Optional[str] = None


class DriftSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str
    retrain_recommended: bool
    can_promote: Literal[False] = False
    max_feature_psi: Optional[float] = None
    score_drift_psi: Optional[float] = None
    participation_rate: Optional[float] = None
    rejection_rate: Optional[float] = None
    reasons: list[str] = Field(default_factory=list)


class ModelsLifecycleData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    active_alias: str
    active_version: Optional[str] = None
    rollback_candidate_version: Optional[str] = None
    next_cycle: Optional[int] = None
    cycles: list[ModelCycleSummary]
    versions: list[ModelVersion]
    latest_rejection: Optional[ModelVersion] = None
    latest_rollback: Optional[RollbackSummary] = None
    drift: Optional[DriftSummary] = None


class RoundMetricItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cycle_id: int
    round: int
    global_pr_auc: Optional[float] = None
    local_mean_pr_auc: Optional[float] = None
    prevalence: Optional[float] = None
    participating_clients: Optional[int] = None


class PerBankTrainingMetric(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bank_id: str
    pr_auc: Optional[float] = None
    recall_at_fpr: Optional[float] = None
    fpr: Optional[float] = None
    prevalence: Optional[float] = None


class PerBankRoundMetric(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bank_id: str
    cycle_id: int
    round: int
    pr_auc: Optional[float] = None
    recall_at_fpr: Optional[float] = None
    prevalence: Optional[float] = None


class RejectedClientUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cycle_id: int
    round: int
    bank_id: Optional[str] = None
    reason: str


class TrustScoreEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bank_id: str
    round: int
    trust_weight: float
    cosine_similarity: Optional[float] = None
    flagged: bool = False


class AggregationComparison(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vanilla_fedavg_pr_auc: Optional[float] = None
    trust_aware_pr_auc: Optional[float] = None
    honest_false_penalty_rate: Optional[float] = None
    prevalence: Optional[float] = None


class ModelsTrainingData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    privacy_mode: Optional[str] = None
    rounds: list[RoundMetricItem]
    per_bank: list[PerBankTrainingMetric]
    per_bank_round_metrics: list[PerBankRoundMetric] = Field(default_factory=list)
    rejected_updates: list[RejectedClientUpdate] = Field(default_factory=list)
    aggregation_comparison: AggregationComparison
    trust_scores: list[TrustScoreEntry]


# --- Typed Experiment Schemas (e1..e5, e7, e8) ---


class E1BankBaseline(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bank_id: str
    xgboost_pr_auc: Optional[float] = None
    xgboost_recall_at_fpr: Optional[float] = None
    local_mlp_pr_auc: Optional[float] = None
    local_mlp_recall_at_fpr: Optional[float] = None
    prevalence: Optional[float] = None
    support: Optional[int] = None
    ci_low: Optional[float] = None
    ci_high: Optional[float] = None


class E1BaselinesData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    experiment_id: Literal["e1"] = "e1"
    title: str
    split: str
    seed: Optional[int] = None
    confidence_intervals_available: bool = False
    per_bank_baselines: list[E1BankBaseline]


class E2UpliftPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_family: str
    pr_auc: Optional[float] = None
    recall_at_fpr: Optional[float] = None
    prevalence: Optional[float] = None


class E2BankUplift(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bank_id: str
    local_pr_auc: Optional[float] = None
    federated_pr_auc: Optional[float] = None
    local_recall_at_fpr: Optional[float] = None
    federated_recall_at_fpr: Optional[float] = None
    prevalence: Optional[float] = None


class E2FederatedUpliftData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    experiment_id: Literal["e2"] = "e2"
    title: str
    split: str
    seed: Optional[int] = None
    confidence_intervals_available: bool = False
    overall: list[E2UpliftPoint]
    per_bank: list[PerBankTrainingMetric]
    per_bank_uplift: list[E2BankUplift] = Field(default_factory=list)


class PrivacyUtilityPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: str
    privacy_unit: str
    epsilon: Optional[float] = None
    delta: Optional[float] = None
    accountant: Optional[str] = None
    pr_auc: Optional[float] = None
    recall_at_fpr: Optional[float] = None
    prevalence: Optional[float] = None


class E3PrivacyUtilityData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    experiment_id: Literal["e3"] = "e3"
    title: str
    record_dp_curve: list[PrivacyUtilityPoint]
    client_dp_curve: list[PrivacyUtilityPoint]
    baseline_p0: Optional[PrivacyUtilityPoint] = None
    p3_simulation_note: str


class E4AttackResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario: str
    aggregator: str
    clean_pr_auc: Optional[float] = None
    attacked_pr_auc: Optional[float] = None
    malicious_detection_rate: Optional[float] = None
    honest_false_penalty_rate: Optional[float] = None
    prevalence: Optional[float] = None


class E4TrustRobustnessData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    experiment_id: Literal["e4"] = "e4"
    title: str
    scenarios: list[E4AttackResult]


class E5MiaScenario(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: str
    attack_name: str
    mia_auc: Optional[float] = None
    advantage: Optional[float] = None
    notes: str


class E5MembershipInferenceData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    experiment_id: Literal["e5"] = "e5"
    title: str
    scenarios: list[E5MiaScenario]
    token_linkage_success: Optional[float] = None
    token_linkage_with_key_success: Optional[float] = None
    token_linkage_without_key_success: Optional[float] = None


class E7RoundRecall(BaseModel):
    model_config = ConfigDict(extra="forbid")

    round: int
    mlp_only_recall: Optional[float] = None
    graph_only_recall: Optional[float] = None
    fusion_recall: Optional[float] = None
    mlp_only_precision: Optional[float] = None
    graph_only_precision: Optional[float] = None
    fusion_precision: Optional[float] = None
    mlp_only_fpr: Optional[float] = None
    graph_only_fpr: Optional[float] = None
    fusion_fpr: Optional[float] = None


class E7BankCurve(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bank_id: str
    local_only_control_recall: Optional[float] = None
    prevalence: Optional[float] = None
    support: Optional[int] = None
    round_results: list[E7RoundRecall]


class E7HeldoutTypologyData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    experiment_id: Literal["e7"] = "e7"
    title: str
    held_out_typology: str
    seeding_bank_id: Optional[str] = None
    outer_cycle: Optional[int] = None
    seeding_round: Optional[int] = None
    seeding_window: Optional[str] = None
    prevalence: Optional[float] = None
    support: Optional[int] = None
    seed_count: Optional[int] = None
    round_results: list[E7RoundRecall]
    per_bank_curves: list[E7BankCurve] = Field(default_factory=list)
    local_only_control_recall: Optional[float] = None
    mlp_only_final_recall: Optional[float] = None
    graph_only_final_recall: Optional[float] = None
    fusion_final_recall: Optional[float] = None
    notes: Optional[str] = None


class E8AblationVariant(BaseModel):
    model_config = ConfigDict(extra="forbid")

    variant: str
    pr_auc: Optional[float] = None
    recall_at_fpr: Optional[float] = None
    prevalence: Optional[float] = None
    delta_vs_full: Optional[float] = None


class E8BankAblation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bank_id: str
    variant: str
    pr_auc: Optional[float] = None
    recall_at_fpr: Optional[float] = None
    prevalence: Optional[float] = None


class E8AblationsData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    experiment_id: Literal["e8"] = "e8"
    title: str
    seed: Optional[int] = None
    confidence_intervals_available: bool = False
    variants: list[E8AblationVariant]
    per_bank: list[E8BankAblation] = Field(default_factory=list)


ExperimentData = Union[
    E1BaselinesData,
    E2FederatedUpliftData,
    E3PrivacyUtilityData,
    E4TrustRobustnessData,
    E5MembershipInferenceData,
    E7HeldoutTypologyData,
    E8AblationsData,
]


# --- Privacy & Firewall ---


class PrivacyModeDescriptor(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["P0", "P1", "P2", "P3"]
    label: str
    active: bool
    privacy_unit: str
    is_simulation: bool = False
    description: str


class BudgetCyclePoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cycle_id: int
    cumulative_epsilon: Optional[float] = None
    delta: Optional[float] = None
    privacy_unit: str


class PrivacyBudgetBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mechanism: str
    privacy_unit: str
    epsilon: Optional[float] = None
    delta: Optional[float] = None
    accountant: Optional[str] = None
    noise_multiplier: Optional[float] = None
    max_grad_norm: Optional[float] = None
    sample_rate: Optional[float] = None
    steps_or_rounds: Optional[int] = None
    cumulative_by_cycle: list[BudgetCyclePoint] = Field(default_factory=list)
    composition_period: Optional[str] = None
    notes: Optional[str] = None


class SharedBoundaryPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    shared: list[str]
    never_shared: list[str]


class PrivacyAttackResults(BaseModel):
    model_config = ConfigDict(extra="forbid")

    p0_mia_auc: Optional[float] = None
    p2_mia_auc: Optional[float] = None
    overfit_stress_mia_auc: Optional[float] = None
    token_linkage_attack_success: Optional[float] = None
    token_linkage_with_key_success: Optional[float] = None
    token_linkage_without_key_success: Optional[float] = None
    notes: Optional[str] = None


class PrivacyData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    active_mode: Literal["P0", "P1", "P2", "P3"]
    modes: list[PrivacyModeDescriptor]
    record_level_dp: PrivacyBudgetBlock
    client_level_dp: PrivacyBudgetBlock
    boundary_policy: SharedBoundaryPolicy
    attack_results: PrivacyAttackResults
    privacy_utility_curve: list[PrivacyUtilityPoint]


class FirewallReasonCount(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gate: Literal["1", "2"]
    reason_code: str
    count: int


class ChannelTrafficStats(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel_a_messages: int
    channel_a_bytes: int
    channel_b_messages: int
    channel_b_bytes: int


class PrivacyFirewallData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_blocked: int
    gate1_passed: int = 0
    gate1_blocked: int = 0
    gate2_passed: int = 0
    gate2_blocked: int = 0
    quarantine_count: int = 0
    by_bank: dict[str, dict[str, int]] = Field(default_factory=dict)
    by_gate_and_reason: list[FirewallReasonCount]
    channel_traffic: ChannelTrafficStats


# --- Audit & Quarantine ---


class AuditEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    seq: int
    at: datetime
    bank: str
    message_type: Optional[str] = None
    gate: Literal["1", "2", "none"]
    outcome: Literal["passed", "blocked", "info"]
    reason_code: str
    reason_text: str
    signature: Literal["valid", "invalid", "not_checked"]
    bytes: int


class AuditListData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AuditEvent]
    page: int
    page_size: int
    total_items: int
    total_pages: int


# --- Live Demo & SSE ---


DemoStage = Literal[
    "local_score",
    "gate1",
    "gate2",
    "graph",
    "hint",
    "fedavg",
    "promotion_gate",
    "deploy",
]
DemoEventStatus = Literal["running", "passed", "blocked", "held", "failed"]


class DemoEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    seq: int
    stage: DemoStage
    status: DemoEventStatus
    bank: Optional[str] = None
    title: str
    detail: str
    message_type: Optional[str] = None
    reason: Optional[str] = None
    bytes: Optional[int] = None
    audit_seq: Optional[int] = None
    counts: dict[str, int] = Field(default_factory=dict)
    measured_ms: Optional[float] = None
    source: Literal["live", "mock"]
    at: datetime


class DemoRunStartData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    status: Literal["running", "completed", "failed"]
    source: Literal["live", "mock"]
    events_url: str


class DemoRunStateData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    status: Literal["running", "completed", "failed"]
    source: Literal["live", "mock"]
    started_at: datetime
    completed_at: Optional[datetime] = None
    duration_seconds: Optional[float] = None
    gate_decision: Optional[str] = None
    model_version: Optional[str] = None
    new_weights_checksum: Optional[str] = None
    production_alias_untouched: bool = True
    events: list[DemoEvent]
