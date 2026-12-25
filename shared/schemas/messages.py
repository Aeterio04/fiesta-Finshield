"""Strict allow-listed M1-M6 payload contracts (PRD Section 8.7).

M5 (Behaviour sketch) is explicitly DISABLED in the baseline implementation.
All models use extra='forbid' to enforce fail-closed egress/ingress validation.
"""

from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator


class PrivacyMode(str, Enum):
    P0 = "P0"
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"


class SampleWeightPolicy(str, Enum):
    EXACT = "exact"
    CAPPED = "capped"
    BUCKETED = "bucketed"
    SECURE_AGG = "secure_agg"


class RiskBand(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class CorroborationBand(str, Enum):
    TWO_BANKS = "2_banks"
    THREE_PLUS_BANKS = "3_plus_banks"


class EdgeType(str, Enum):
    ACCOUNT_TO_ACCOUNT = "account_to_account"
    ACCOUNT_TO_ENTITY = "account_to_entity"


class M1GlobalModelPackage(BaseModel):
    """M1: Server -> banks approved global model package."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    model_version: str
    architecture_id: str
    feature_schema_version: str
    artifact_ref: str
    checksum_sha256: str
    calibration_version: Optional[str] = None
    threshold_version: Optional[str] = None
    parent_model_version: Optional[str] = None


class M2ProtectedModelUpdate(BaseModel):
    """M2: Bank -> server clipped/noised model delta."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    round_id: str
    job_id: str
    model_version: str
    feature_schema_version: str
    privacy_mode: PrivacyMode
    update_clip_norm: float = Field(..., gt=0.0)
    effective_sample_weight: float = Field(..., gt=0.0)
    sample_weight_policy: SampleWeightPolicy = SampleWeightPolicy.BUCKETED
    delta_ref: str = Field(..., description="Reference or serialized tensor payload ID")
    is_masked_p3: bool = False
    client_dp_epsilon: Optional[float] = Field(default=None, ge=0.0)
    record_dp_epsilon: Optional[float] = Field(default=None, ge=0.0)


class M3AggregatedEdgeSketch(BaseModel):
    """M3: Bank -> server aggregated token-to-token edge sketch."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    src_token: str = Field(..., min_length=16)
    dst_token: str = Field(..., min_length=16)
    currency_aware_amount_bucket: str
    coarse_time_bucket: str
    aggregate_count: int = Field(..., ge=1)
    edge_type: EdgeType = EdgeType.ACCOUNT_TO_ACCOUNT
    key_version: str
    token_period_id: str


class M4FlagReport(BaseModel):
    """M4: Bank -> server tokenized risk-band flag report."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    token: str = Field(..., min_length=16)
    token_namespace: str = Field(..., pattern="^(acct|entity)$")
    risk_band: RiskBand
    typology_category: str
    coarse_reporting_period: str
    expiry_bucket: str
    key_version: str
    token_period_id: str


class M5BehaviourSketch(BaseModel):
    """M5: DISABLED in baseline per PRD Section 8.7."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    enabled: bool = False

    @model_validator(mode="after")
    def reject_disabled_m5(self) -> "M5BehaviourSketch":
        raise ValueError(
            "M5 Behaviour Sketch is disabled in the FinShield baseline "
            "(PRD Section 8.7). Remove M5 payload or obtain privacy review sign-off."
        )


class M6CrossBankHint(BaseModel):
    """M6: Server -> eligible bank hint (only for tokens submitted by recipient)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    token: str = Field(..., min_length=16)
    hint_version: str
    corroboration_band: CorroborationBand
    seen_at_n_banks_band: str
    component_size_bucket: str
    in_known_ring: bool
    graph_detector_score_band: str
    pattern_types: list[str] = Field(default_factory=list)
    expiry_bucket: str
