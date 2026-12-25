"""Model lineage, promotion gate, and rollback records (PRD Section 11.7-11.9)."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class ModelStatus(str, Enum):
    CANDIDATE = "candidate"
    APPROVED = "approved"
    REJECTED = "rejected"
    ROLLED_BACK = "rolled_back"
    ARCHIVED = "archived"


class PromotionGateCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gate_name: str
    passed: bool
    observed_value: Any
    threshold: Any
    details: Optional[str] = None


class PromotionGateResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_version: str
    overall_passed: bool
    checks: list[PromotionGateCheck]
    evaluated_at: datetime


class ModelLineageRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_name: str
    model_version: str
    status: ModelStatus
    artifact_ref: str
    checksum_sha256: str
    parent_model_version: Optional[str] = None
    job_id: str
    inner_rounds_completed: int = Field(..., ge=0)
    participating_clients: list[str]
    data_release_hash: str
    train_window: tuple[str, str]
    feature_schema_version: str
    code_commit: str
    config_hash: str
    aggregate_metrics: dict[str, float]
    per_bank_metrics: dict[str, dict[str, float]]
    calibration_artifact_ref: Optional[str] = None
    threshold_version: Optional[str] = None
    privacy_mode: str
    privacy_accountant_state: dict[str, Any] = Field(default_factory=dict)
    aggregation_strategy: str = "fedavg"
    trust_weights: Optional[dict[str, float]] = None
    promotion_result: Optional[PromotionGateResult] = None
    approved_at: Optional[datetime] = None


class RollbackEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rollback_id: str
    from_version: str
    to_version: str
    restored_feature_schema_version: str
    restored_calibration_version: Optional[str] = None
    verified_bank_checksums: dict[str, bool]
    reason: str
    triggered_at: datetime
