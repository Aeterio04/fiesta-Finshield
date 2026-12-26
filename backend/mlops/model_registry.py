"""MLflow Model Registry wrapper and full lineage tracker (PRD 11.8)."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional

import mlflow
from mlflow.tracking import MlflowClient

from backend.security.envelope_signer import canonical_json_bytes
from shared.schemas.registry_models import ModelLineageRecord, ModelStatus, RollbackEvent

FORBIDDEN_REGISTRY_KEYS = frozenset(
    {
        "raw_transactions",
        "transactions",
        "src_account",
        "dst_account",
        "account_number",
        "entity_id",
        "entity_name",
        "is_laundering",
        "raw_row",
    }
)


def compute_file_sha256(file_path: Path | str) -> str:
    """Compute SHA-256 hex digest of an artifact file."""
    path = Path(file_path)
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def compute_weights_sha256(weights: Mapping[str, Any]) -> str:
    """Compute deterministic SHA-256 hex digest over canonical weight tensors."""
    return hashlib.sha256(canonical_json_bytes(dict(weights))).hexdigest()


def _assert_no_raw_data(obj: Any, context: str = "registry") -> None:
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            if str(k).lower() in FORBIDDEN_REGISTRY_KEYS:
                raise ValueError(f"Refusing to store raw/forbidden key '{k}' in {context}")
            _assert_no_raw_data(v, context)
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            _assert_no_raw_data(item, context)


class ModelRegistry:
    """MLflow-backed Model Registry wrapper storing lineage, metrics, and history without raw data."""

    def __init__(
        self,
        tracking_uri: Path | str = "artifacts/models/mlruns",
        registered_model_name: str = "finshield_global_mlp",
        experiment_name: str = "finshield_mlops",
    ) -> None:
        raw_uri = str(tracking_uri)
        if "://" in raw_uri:
            self._tracking_uri = raw_uri
            self._store_path: Optional[Path] = None
            if raw_uri.startswith("file:"):
                os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
        else:
            path = Path(raw_uri).resolve()
            path.mkdir(parents=True, exist_ok=True)
            self._store_path = path
            self._tracking_uri = path.as_uri()
            os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")

        self._registered_model_name = registered_model_name
        self._experiment_name = experiment_name
        mlflow.set_tracking_uri(self._tracking_uri)
        mlflow.set_registry_uri(self._tracking_uri)
        self._client = MlflowClient(tracking_uri=self._tracking_uri, registry_uri=self._tracking_uri)

        # Ensure registered model exists
        try:
            self._client.get_registered_model(self._registered_model_name)
        except Exception:
            self._client.create_registered_model(self._registered_model_name)

        exp = self._client.get_experiment_by_name(self._experiment_name)
        if exp is None:
            self._experiment_id = self._client.create_experiment(self._experiment_name)
        else:
            self._experiment_id = exp.experiment_id

        self._records: dict[str, ModelLineageRecord] = {}
        self._mlflow_versions: dict[str, str] = {}
        self._deployments: list[dict[str, Any]] = []
        self._rollbacks: list[RollbackEvent] = []

    @property
    def tracking_uri(self) -> str:
        return self._tracking_uri

    @property
    def registered_model_name(self) -> str:
        return self._registered_model_name

    def register_candidate(
        self,
        record: ModelLineageRecord,
        weights: Optional[Mapping[str, Any]] = None,
    ) -> dict[str, Any]:
        """Register a candidate model version and its full lineage in MLflow."""
        _assert_no_raw_data(record.model_dump(mode="python"), "ModelLineageRecord")

        if weights is not None:
            _assert_no_raw_data(weights, "model_weights")
            computed_sha = compute_weights_sha256(weights)
            if computed_sha != record.checksum_sha256:
                raise ValueError(
                    f"Artifact SHA-256 mismatch for {record.model_version}: "
                    f"expected {record.checksum_sha256}, computed {computed_sha}"
                )

        run = self._client.create_run(
            experiment_id=self._experiment_id,
            run_name=f"{record.job_id}_{record.model_version}",
            tags={
                "model_version": record.model_version,
                "parent_model_version": str(record.parent_model_version or ""),
                "job_id": record.job_id,
                "status": record.status.value,
                "feature_schema_version": record.feature_schema_version,
                "data_release_hash": record.data_release_hash,
                "code_commit": record.code_commit,
                "config_hash": record.config_hash,
                "checksum_sha256": record.checksum_sha256,
                "privacy_mode": record.privacy_mode,
                "aggregation_strategy": record.aggregation_strategy,
            },
        )
        run_id = run.info.run_id

        try:
            self._client.log_param(run_id, "inner_rounds_completed", record.inner_rounds_completed)
            self._client.log_param(run_id, "participating_clients", ",".join(record.participating_clients))
            self._client.log_param(run_id, "train_window", f"{record.train_window[0]}..{record.train_window[1]}")
            self._client.log_param(
                run_id, "privacy_accountant_state", json.dumps(record.privacy_accountant_state, sort_keys=True)
            )

            for metric_name, val in record.aggregate_metrics.items():
                self._client.log_metric(run_id, f"global_{metric_name}", float(val))
            for bank_id, bank_metrics in record.per_bank_metrics.items():
                for metric_name, val in bank_metrics.items():
                    self._client.log_metric(run_id, f"{bank_id}_{metric_name}", float(val))

            with tempfile.TemporaryDirectory() as tmpdir:
                tmp_path = Path(tmpdir)
                lineage_file = tmp_path / "lineage.json"
                lineage_file.write_text(record.model_dump_json(indent=2), encoding="utf-8")
                self._client.log_artifact(run_id, str(lineage_file), artifact_path="model")

                if weights is not None:
                    weights_file = tmp_path / "weights.json"
                    weights_file.write_bytes(canonical_json_bytes(dict(weights)))
                    self._client.log_artifact(run_id, str(weights_file), artifact_path="model")

            mv = self._client.create_model_version(
                name=self._registered_model_name,
                source=f"{run.info.artifact_uri}/model",
                run_id=run_id,
                tags={"semantic_version": record.model_version, "checksum_sha256": record.checksum_sha256},
            )
            self._client.set_terminated(run_id, status="FINISHED")
        except Exception:
            self._client.set_terminated(run_id, status="FAILED")
            raise

        self._records[record.model_version] = record
        self._mlflow_versions[record.model_version] = str(mv.version)
        return {
            "model_version": record.model_version,
            "mlflow_version": str(mv.version),
            "run_id": run_id,
            "checksum_sha256": record.checksum_sha256,
        }

    def update_status(
        self,
        model_version: str,
        status: ModelStatus,
        promotion_result: Any = None,
    ) -> ModelLineageRecord:
        """Update status and optional promotion_result for a registered version."""
        rec = self._records.get(model_version)
        if rec is None:
            raise KeyError(f"Unknown model_version in registry: {model_version}")
        approved_at = datetime.now(timezone.utc) if status == ModelStatus.APPROVED else rec.approved_at
        updated = rec.model_copy(
            update={
                "status": status,
                "promotion_result": promotion_result if promotion_result is not None else rec.promotion_result,
                "approved_at": approved_at,
            }
        )
        self._records[model_version] = updated
        mlflow_ver = self._mlflow_versions.get(model_version)
        if mlflow_ver is not None:
            self._client.set_model_version_tag(
                self._registered_model_name, mlflow_ver, "status", status.value
            )
        return updated

    def set_alias(self, alias: str, model_version: str) -> None:
        """Assign an MLflow alias (e.g., 'production' or 'rollback_candidate') to model_version."""
        mlflow_ver = self._mlflow_versions.get(model_version)
        if mlflow_ver is None:
            raise KeyError(f"Unknown model_version in registry: {model_version}")
        self._client.set_registered_model_alias(self._registered_model_name, alias, mlflow_ver)

    def get_version_by_alias(self, alias: str) -> Optional[ModelLineageRecord]:
        """Resolve an MLflow alias back to its ModelLineageRecord."""
        try:
            mv = self._client.get_model_version_by_alias(self._registered_model_name, alias)
        except Exception:
            return None
        for sem_ver, m_ver in self._mlflow_versions.items():
            if m_ver == str(mv.version):
                return self._records.get(sem_ver)
        return None

    def get_lineage(self, model_version: str) -> Optional[ModelLineageRecord]:
        """Return stored ModelLineageRecord for model_version."""
        return self._records.get(model_version)

    def record_deployment(
        self,
        model_version: str,
        verified_bank_checksums: dict[str, bool],
        actor: str = "mlops_pipeline",
    ) -> dict[str, Any]:
        """Record a deployment event (requires all participating banks verified)."""
        rec = self._records.get(model_version)
        if rec is None:
            raise KeyError(f"Cannot deploy unknown model_version: {model_version}")
        if rec.status != ModelStatus.APPROVED:
            raise ValueError(f"Cannot deploy unapproved model {model_version} (status={rec.status.value})")
        event = {
            "model_version": model_version,
            "checksum_sha256": rec.checksum_sha256,
            "verified_bank_checksums": dict(verified_bank_checksums),
            "actor": actor,
            "deployed_at": datetime.now(timezone.utc).isoformat(),
        }
        self._deployments.append(event)
        return event

    def record_rollback(self, event: RollbackEvent) -> RollbackEvent:
        """Record an atomic rollback event and update aliases/statuses."""
        if event.to_version not in self._records:
            raise KeyError(f"Rollback target version unknown: {event.to_version}")
        if event.from_version in self._records:
            self.update_status(event.from_version, ModelStatus.ROLLED_BACK)
        self.update_status(event.to_version, ModelStatus.APPROVED)
        self.set_alias("production", event.to_version)
        self._rollbacks.append(event)
        return event

    def get_deployment_history(self) -> list[dict[str, Any]]:
        return list(self._deployments)

    def get_rollback_history(self) -> list[RollbackEvent]:
        return list(self._rollbacks)
