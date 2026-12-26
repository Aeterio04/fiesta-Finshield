"""Instant in-bank scoring model service (s_local + active Global MLP, PRD 11.1)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Mapping, Optional, Protocol, Sequence

from backend.security.envelope_signer import canonical_json_bytes
from shared import FEATURE_SCHEMA_VERSION


class SchemaMismatchError(ValueError):
    """Raised when incoming features or models do not match the expected feature schema."""


class ChecksumVerificationError(ValueError):
    """Raised when a Global MLP bundle fails SHA-256 checksum verification."""


class ScorerModel(Protocol):
    """Protocol for injectable local or global scoring models (ML-1 / ML-2 / test doubles)."""

    @property
    def model_version(self) -> str: ...

    @property
    def feature_schema_version(self) -> str: ...

    def predict_proba(self, feature_rows: Sequence[Sequence[float]]) -> list[float]: ...


@dataclass(frozen=True)
class ModelScoreResult:
    """Instant in-bank scoring result with full version provenance."""

    s_local: list[float]
    s_global: list[float]
    local_model_version: str
    global_model_version: str
    feature_schema_version: str
    calibration_version: Optional[str]
    threshold_version: Optional[str]


class BankModelService:
    """In-bank model service holding local XGBoost + active Global MLP."""

    def __init__(
        self,
        bank_id: str,
        local_model: ScorerModel,
        global_model: ScorerModel,
        expected_feature_schema_version: str = FEATURE_SCHEMA_VERSION,
        expected_feature_names: Optional[Sequence[str]] = None,
        calibration_version: Optional[str] = None,
        threshold_version: Optional[str] = None,
    ) -> None:
        self._bank_id = bank_id
        self._expected_schema = expected_feature_schema_version
        self._expected_feature_names = list(expected_feature_names) if expected_feature_names else None
        self._local_model = local_model
        self._global_model = global_model
        self._calibration_version = calibration_version
        self._threshold_version = threshold_version
        self._validate_model_schemas()

    def _validate_model_schemas(self) -> None:
        if self._local_model.feature_schema_version != self._expected_schema:
            raise SchemaMismatchError(
                f"Local model schema '{self._local_model.feature_schema_version}' != expected '{self._expected_schema}'"
            )
        if self._global_model.feature_schema_version != self._expected_schema:
            raise SchemaMismatchError(
                f"Global MLP schema '{self._global_model.feature_schema_version}' != expected '{self._expected_schema}'"
            )

    @property
    def active_global_version(self) -> str:
        return self._global_model.model_version

    @property
    def feature_schema_version(self) -> str:
        return self._expected_schema

    def update_global_model(
        self,
        new_global_model: ScorerModel,
        expected_checksum_sha256: Optional[str] = None,
        weights_payload: Optional[Mapping[str, Any]] = None,
        calibration_version: Optional[str] = None,
        threshold_version: Optional[str] = None,
    ) -> None:
        """Atomically swap active Global MLP after verifying schema and optional SHA-256 checksum."""
        if new_global_model.feature_schema_version != self._expected_schema:
            raise SchemaMismatchError(
                f"Refusing Global MLP update: schema '{new_global_model.feature_schema_version}' "
                f"!= expected '{self._expected_schema}'"
            )
        if expected_checksum_sha256 is not None:
            if weights_payload is None:
                raise ChecksumVerificationError("weights_payload is required to verify expected_checksum_sha256")
            actual_sha = hashlib.sha256(canonical_json_bytes(dict(weights_payload))).hexdigest()
            if actual_sha != expected_checksum_sha256:
                raise ChecksumVerificationError(
                    f"Global MLP checksum mismatch: expected {expected_checksum_sha256}, got {actual_sha}"
                )
        self._global_model = new_global_model
        if calibration_version is not None:
            self._calibration_version = calibration_version
        if threshold_version is not None:
            self._threshold_version = threshold_version

    def score(
        self,
        feature_rows: Sequence[Sequence[float]],
        feature_schema_version: str,
        feature_names: Optional[Sequence[str]] = None,
    ) -> ModelScoreResult:
        """Score local transactions with s_local and active Global MLP; refuse on schema mismatch."""
        if feature_schema_version != self._expected_schema:
            raise SchemaMismatchError(
                f"Batch feature_schema_version '{feature_schema_version}' != expected '{self._expected_schema}'"
            )
        self._validate_model_schemas()

        if self._expected_feature_names is not None:
            if feature_names is not None and list(feature_names) != self._expected_feature_names:
                raise SchemaMismatchError("Feature column names/order mismatch against frozen contract")
            expected_dim = len(self._expected_feature_names)
            for idx, row in enumerate(feature_rows):
                if len(row) != expected_dim:
                    raise SchemaMismatchError(
                        f"Row {idx} feature count {len(row)} != expected {expected_dim}"
                    )

        s_local = [float(x) for x in self._local_model.predict_proba(feature_rows)]
        s_global = [float(x) for x in self._global_model.predict_proba(feature_rows)]
        return ModelScoreResult(
            s_local=s_local,
            s_global=s_global,
            local_model_version=self._local_model.model_version,
            global_model_version=self._global_model.model_version,
            feature_schema_version=self._expected_schema,
            calibration_version=self._calibration_version,
            threshold_version=self._threshold_version,
        )
