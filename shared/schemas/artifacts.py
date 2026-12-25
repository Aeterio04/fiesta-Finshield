"""JSON schemas for dashboard and experiment output artifacts (PRD Section 13)."""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class BankStatusSummary(BaseModel):
    model_config = ConfigDict(extra="ignore")

    bank_id: str
    status: str
    transaction_count: int = Field(..., ge=0)
    entity_count: int = Field(..., ge=0)
    prevalence_train: float = Field(..., ge=0.0, le=1.0)
    prevalence_val: float = Field(..., ge=0.0, le=1.0)
    prevalence_test: float = Field(..., ge=0.0, le=1.0)
    active_model_version: str


class OverviewArtifact(BaseModel):
    model_config = ConfigDict(extra="ignore")

    is_mock: bool = False
    dataset_name: str
    split_summary: dict[str, Any]
    active_global_model_version: str
    latest_federated_job_id: str
    alert_counts: dict[str, int]
    banks: list[BankStatusSummary]


class FederatedTrainingArtifact(BaseModel):
    model_config = ConfigDict(extra="ignore")

    is_mock: bool = False
    outer_cycles: list[dict[str, Any]]
    round_metrics: list[dict[str, Any]]
    per_bank_metrics: list[dict[str, Any]]
    aggregation_comparison: dict[str, Any]
    registry_versions: list[dict[str, Any]]
    active_alias: str
    active_version: str
    rollback_candidate_version: Optional[str] = None


class PrivacyArtifact(BaseModel):
    model_config = ConfigDict(extra="ignore")

    is_mock: bool = False
    active_mode: str
    record_level_dp: dict[str, Any]
    client_level_dp: dict[str, Any]
    mia_results: dict[str, Any]
    token_linkage_results: dict[str, Any]
    egress_rejections: dict[str, int]
    channel_traffic: dict[str, Any]
    privacy_utility_curve: list[dict[str, Any]]


class CrossBankArtifact(BaseModel):
    model_config = ConfigDict(extra="ignore")

    is_mock: bool = False
    nodes: list[dict[str, Any]]
    edges: list[dict[str, Any]]
    detected_patterns: list[dict[str, Any]]
    release_gate_summary: dict[str, Any]
    e6_evaluation_summary: dict[str, Any]


class InvestigationArtifact(BaseModel):
    model_config = ConfigDict(extra="ignore")

    is_mock: bool = False
    alerts: list[dict[str, Any]]


class TypologyDemoArtifact(BaseModel):
    model_config = ConfigDict(extra="ignore")

    is_mock: bool = False
    held_out_typology: str
    seeding_bank_id: str
    outer_cycle: int
    round_results: list[dict[str, Any]]
    comparison_summary: dict[str, Any]
