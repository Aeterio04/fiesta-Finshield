"""Artifact loader with explicit Page 1-6 real-to-mock filename mapping & strict validation."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Optional, Type

from pydantic import BaseModel, ValidationError

from shared.schemas.artifacts import (
    CrossBankArtifact,
    FederatedTrainingArtifact,
    InvestigationArtifact,
    OverviewArtifact,
    PrivacyArtifact,
    TypologyDemoArtifact,
)

ARTIFACT_SCHEMAS: dict[str, Type[BaseModel]] = {
    "overview.json": OverviewArtifact,
    "federated_training.json": FederatedTrainingArtifact,
    "mlops_lifecycle.json": FederatedTrainingArtifact,
    "privacy.json": PrivacyArtifact,
    "cross_bank.json": CrossBankArtifact,
    "cross_bank_intelligence.json": CrossBankArtifact,
    "investigation.json": InvestigationArtifact,
    "investigation_alerts.json": InvestigationArtifact,
    "typology_demo.json": TypologyDemoArtifact,
    "e7_heldout_typology.json": TypologyDemoArtifact,
}

# Explicit Page -> (real artifact filenames, mock fallback filename) mapping
PAGE_ARTIFACT_BINDINGS: dict[int, dict[str, Any]] = {
    1: {"real_files": ["overview.json"], "mock_file": "overview.json", "schema": OverviewArtifact},
    2: {"real_files": ["mlops_lifecycle.json"], "mock_file": "federated_training.json", "schema": FederatedTrainingArtifact},
    3: {"real_files": ["privacy.json"], "mock_file": "privacy.json", "schema": PrivacyArtifact},
    4: {"real_files": ["cross_bank_intelligence.json", "e6_graph_patterns.json"], "mock_file": "cross_bank.json", "schema": CrossBankArtifact},
    5: {"real_files": ["investigation_alerts.json"], "mock_file": "investigation.json", "schema": InvestigationArtifact},
    6: {"real_files": ["e7_heldout_typology.json"], "mock_file": "typology_demo.json", "schema": TypologyDemoArtifact},
}


class ArtifactLoadError(RuntimeError):
    """Raised when a real experiment artifact exists but is malformed JSON or invalid schema."""


@dataclass(frozen=True)
class LoadedArtifact:
    """Validated dashboard artifact paired with provenance and optional extra real file."""

    filename: str
    data: BaseModel
    source_path: Path
    is_mock: bool
    blocked_missing_ml: bool = False
    extra_data: Optional[dict[str, Any]] = None


@dataclass(frozen=True)
class BoundExperimentSection:
    """Normalized section bound to a real ML experiment JSON or fallback mock with BLOCKED status."""

    section_name: str
    experiment_file: str
    data: dict[str, Any]
    source_path: Path
    is_mock: bool
    blocked_missing_ml: bool
    status_label: str


def _read_json_strict(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ArtifactLoadError(f"Malformed JSON in real artifact '{path}': {exc}") from exc


def load_artifact(
    filename: str,
    experiments_dir: Path | str = "artifacts/experiments",
    mock_dir: Path | str = "artifacts/mock",
    mock_fallback_filename: Optional[str] = None,
) -> LoadedArtifact:
    """Load and validate an artifact from experiments_dir, falling back to mock_dir ONLY when absent."""
    schema_cls = ARTIFACT_SCHEMAS.get(filename)
    if schema_cls is None:
        raise ValueError(f"Unknown artifact filename '{filename}'; expected one of {sorted(ARTIFACT_SCHEMAS)}")

    real_path = Path(experiments_dir) / filename
    mock_name = mock_fallback_filename or filename
    mock_path = Path(mock_dir) / mock_name

    if real_path.is_file():
        raw = _read_json_strict(real_path)
        try:
            model = schema_cls.model_validate(raw)
        except ValidationError as exc:
            raise ArtifactLoadError(f"Schema validation failed for real artifact '{real_path}': {exc}") from exc
        return LoadedArtifact(
            filename=filename,
            data=model,
            source_path=real_path,
            is_mock=bool(getattr(model, "is_mock", False)),
            blocked_missing_ml=False,
            extra_data=raw if isinstance(raw, dict) else None,
        )

    if not mock_path.is_file():
        raise FileNotFoundError(f"Neither real artifact '{real_path}' nor mock fallback '{mock_path}' exists")

    try:
        raw_mock = json.loads(mock_path.read_text(encoding="utf-8"))
        model = schema_cls.model_validate(raw_mock)
    except Exception as exc:
        raise ArtifactLoadError(f"Invalid mock artifact '{mock_path}': {exc}") from exc

    return LoadedArtifact(
        filename=filename,
        data=model,
        source_path=mock_path,
        is_mock=True,
        blocked_missing_ml=True,
        extra_data=raw_mock if isinstance(raw_mock, dict) else None,
    )


def load_page_artifact(
    page_number: int,
    experiments_dir: Path | str = "artifacts/experiments",
    mock_dir: Path | str = "artifacts/mock",
) -> LoadedArtifact:
    """Load the primary artifact for Pages 1-6 using PAGE_ARTIFACT_BINDINGS."""
    spec = PAGE_ARTIFACT_BINDINGS.get(page_number)
    if spec is None:
        raise ValueError(f"Unsupported page_number: {page_number}")
    primary_real = spec["real_files"][0]
    mock_file = spec["mock_file"]
    loaded = load_artifact(
        primary_real,
        experiments_dir=experiments_dir,
        mock_dir=mock_dir,
        mock_fallback_filename=mock_file,
    )

    # On Page 4, also attach e6_graph_patterns.json if present (and validate its JSON!)
    if page_number == 4:
        e6_path = Path(experiments_dir) / "e6_graph_patterns.json"
        if e6_path.is_file():
            e6_raw = _read_json_strict(e6_path)
            if not isinstance(e6_raw, Mapping) or "channel_b" not in e6_raw:
                raise ArtifactLoadError(f"Schema validation failed for '{e6_path}': missing 'channel_b'")
            merged_extra = dict(loaded.extra_data or {})
            merged_extra["e6_graph_patterns"] = dict(e6_raw)
            return LoadedArtifact(
                filename=loaded.filename,
                data=loaded.data,
                source_path=loaded.source_path,
                is_mock=loaded.is_mock,
                blocked_missing_ml=loaded.blocked_missing_ml,
                extra_data=merged_extra,
            )
    return loaded


def adapt_e1_baselines(raw: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise ArtifactLoadError("e1_baselines.json must be a JSON object")
    if "per_bank_baselines" in raw and isinstance(raw["per_bank_baselines"], list):
        rows = list(raw["per_bank_baselines"])
    elif "banks" in raw and isinstance(raw["banks"], Mapping):
        rows = [{"bank_id": bank_id, **metrics} for bank_id, metrics in raw["banks"].items()]
    elif "local_xgboost" in raw or "local_mlp" in raw:
        xgb = raw.get("local_xgboost", {})
        mlp = raw.get("local_mlp", {})
        rows = []
        for bid in sorted(set(xgb.keys()) | set(mlp.keys())):
            xb = xgb.get(bid, {})
            mb = mlp.get(bid, {})
            rows.append(
                {
                    "bank_id": bid,
                    "xgboost_pr_auc": xb.get("pr_auc"),
                    "xgboost_recall_at_fpr": xb.get("recall_at_fpr", xb.get("recall")),
                    "local_mlp_pr_auc": mb.get("pr_auc"),
                    "local_mlp_recall_at_fpr": mb.get("recall_at_fpr", mb.get("recall")),
                    "prevalence": xb.get("prevalence", mb.get("prevalence")),
                }
            )
    else:
        raise ArtifactLoadError(
            "e1_baselines.json missing expected keys ('per_bank_baselines', 'banks', or 'local_xgboost'/'local_mlp')"
        )
    if not rows:
        raise ArtifactLoadError("e1_baselines.json contains zero bank baseline rows")
    return {"per_bank_baselines": rows, "summary": raw.get("summary", {})}


def adapt_e2_federated_uplift(raw: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise ArtifactLoadError("e2_federated_uplift.json must be a JSON object")
    round_metrics = raw.get("round_metrics", raw.get("rounds"))
    per_bank_metrics = raw.get("per_bank_metrics")
    if per_bank_metrics is None and isinstance(raw.get("banks"), Mapping):
        per_bank_metrics = [{"bank_id": k, **v} for k, v in raw["banks"].items()]
    if not isinstance(round_metrics, list) or not isinstance(per_bank_metrics, list):
        raise ArtifactLoadError("e2_federated_uplift.json must contain list fields 'round_metrics' and 'per_bank_metrics'")
    return {
        "round_metrics": round_metrics,
        "per_bank_metrics": per_bank_metrics,
        "aggregation_comparison": raw.get("aggregation_comparison", {}),
        "outer_cycles": raw.get("outer_cycles", []),
        "registry_versions": raw.get("registry_versions", []),
        "active_alias": raw.get("active_alias", "production"),
        "active_version": raw.get("active_version", "unknown"),
        "rollback_candidate_version": raw.get("rollback_candidate_version"),
    }


def adapt_e3_privacy_utility(raw: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise ArtifactLoadError("e3_privacy_utility.json must be a JSON object")
    curve = raw.get("privacy_utility_curve", raw.get("curve"))
    if not isinstance(curve, list) or not curve:
        raise ArtifactLoadError("e3_privacy_utility.json missing non-empty 'privacy_utility_curve' list")
    return {
        "active_mode": raw.get("active_mode", "P2"),
        "record_level_dp": raw.get("record_level_dp", {}),
        "client_level_dp": raw.get("client_level_dp", {}),
        "privacy_utility_curve": curve,
        "mia_results": raw.get("mia_results", {}),
        "token_linkage_results": raw.get("token_linkage_results", {}),
        "egress_rejections": raw.get("egress_rejections", {}),
        "channel_traffic": raw.get("channel_traffic", {}),
    }


def load_bound_experiment_section(
    experiment_filename: str,
    section_name: str,
    fallback_artifact: LoadedArtifact,
    experiments_dir: Path | str = "artifacts/experiments",
) -> BoundExperimentSection:
    real_path = Path(experiments_dir) / experiment_filename
    if real_path.is_file():
        raw = _read_json_strict(real_path)
        if experiment_filename == "e1_baselines.json":
            adapted = adapt_e1_baselines(raw)
        elif experiment_filename == "e2_federated_uplift.json":
            adapted = adapt_e2_federated_uplift(raw)
        elif experiment_filename == "e3_privacy_utility.json":
            adapted = adapt_e3_privacy_utility(raw)
        else:
            raise ValueError(f"Unsupported experiment binding: {experiment_filename}")
        return BoundExperimentSection(
            section_name=section_name,
            experiment_file=experiment_filename,
            data=adapted,
            source_path=real_path,
            is_mock=False,
            blocked_missing_ml=False,
            status_label="REAL",
        )

    fallback_dict = fallback_artifact.data.model_dump()
    fallback_data: dict[str, Any] = (
        {"per_bank_baselines": fallback_dict.get("banks", []), "summary": {}}
        if experiment_filename == "e1_baselines.json"
        else fallback_dict
    )
    return BoundExperimentSection(
        section_name=section_name,
        experiment_file=experiment_filename,
        data=fallback_data,
        source_path=fallback_artifact.source_path,
        is_mock=True,
        blocked_missing_ml=True,
        status_label="BLOCKED (MOCK FALLBACK)",
    )


def render_artifact_status_banner(loaded: LoadedArtifact) -> None:
    import streamlit as st

    if loaded.is_mock:
        st.warning(
            f"**MOCK DATA** — Real artifact `{loaded.filename}` not present in `artifacts/experiments/`; "
            f"displaying fallback `{loaded.source_path.as_posix()}` (BLOCKED pending real pipeline output).",
            icon="⚠️",
        )
    else:
        st.success(f"**REAL DATA** — Loaded live artifact: `{loaded.source_path.as_posix()}`")


def render_section_binding_badge(section: BoundExperimentSection) -> None:
    import streamlit as st

    if section.blocked_missing_ml:
        st.warning(
            f"**MOCK DATA | BLOCKED** (`{section.section_name}`): `{section.experiment_file}` not found in "
            f"`artifacts/experiments/`; displaying mock fallback from `{section.source_path.as_posix()}`.",
            icon="🚧",
        )
    else:
        st.success(f"**REAL DATA** (`{section.section_name}`): bound to `{section.source_path.as_posix()}`")


def render_honest_claims_footer(extra_data: Optional[Mapping[str, Any]] = None) -> None:
    """Display standardized PRD Section 16 & 8.16 honest-claim disclosures on every page."""
    import streamlit as st

    is_mock = bool(extra_data.get("is_mock", False)) if extra_data else True
    seeds = extra_data.get("seeds") if extra_data else None
    seed_info = extra_data.get("seed") if extra_data else None
    if is_mock:
        seed_note = "MOCK DATA — placeholder values (no multi-seed confidence intervals)"
    elif isinstance(seeds, list) and len(seeds) > 1:
        seed_note = f"Multi-seed run (`{seeds}`)"
    elif seed_info is not None:
        seed_note = f"Seed: `{seed_info}` (single-seed run; no confidence intervals)"
    else:
        seed_note = "Seed: not specified in artifact (single-seed / unannotated; no confidence intervals)"
    st.divider()
    st.caption(
        f"**Honest-Claims Disclosure (PRD 8.16 & 16):** Synthetic IBM AML-Data HI-Small across 4 simulated "
        f"consortium banks (not real banks). `k >= 2` corroboration reduces single-client probing but is not "
        f"formal anonymity. {seed_note}. Outputs prioritize human review only."
    )
