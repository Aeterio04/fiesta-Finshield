"""Integration tests for demo_trigger.py: 5 consecutive runs, offline isolation & <15s SLA."""

from __future__ import annotations

import socket
from pathlib import Path

from backend.mlops.model_registry import ModelRegistry, compute_weights_sha256
from backend.orchestrator.demo_trigger import run_demo_cycle
from shared import FEATURE_SCHEMA_VERSION
from shared.schemas.registry_models import ModelLineageRecord, ModelStatus


def test_demo_trigger_5_consecutive_runs_identical_offline_and_preserves_production(
    tmp_path: Path, monkeypatch
) -> None:
    # Set up an existing production alias to verify demo_trigger NEVER mutates it
    prod_registry = ModelRegistry(tracking_uri=tmp_path / "prod_mlruns")
    w = {"w": [0.5, 0.5]}
    prod_registry.register_candidate(
        ModelLineageRecord(
            model_name="finshield_global_mlp",
            model_version="v0.9.9-prod",
            status=ModelStatus.CANDIDATE,
            artifact_ref="artifacts/models/v0.9.9/weights.json",
            checksum_sha256=compute_weights_sha256(w),
            job_id="prod-job",
            inner_rounds_completed=5,
            participating_clients=["bank_A", "bank_B", "bank_C", "bank_D"],
            data_release_hash="prod_hash",
            train_window=("2022-09-01T00:00:00Z", "2022-09-07T00:00:00Z"),
            feature_schema_version=FEATURE_SCHEMA_VERSION,
            code_commit="prod",
            config_hash="prod_cfg",
            aggregate_metrics={"pr_auc": 0.4},
            per_bank_metrics={f"bank_{c}": {"pr_auc": 0.4} for c in "ABCD"},
            privacy_mode="P2",
        ),
        weights=w,
    )
    prod_registry.update_status("v0.9.9-prod", ModelStatus.APPROVED)
    prod_registry.set_alias("production", "v0.9.9-prod")

    # Disable outbound networking (sockets) & ensure no Redis URL is configured
    monkeypatch.delenv("FINSHIELD_REDIS_URL", raising=False)

    def _blocked_network(*args, **kwargs):
        raise OSError("Network disabled for offline demo verification")

    monkeypatch.setattr(socket, "create_connection", _blocked_network)

    results = []
    for _ in range(5):
        res = run_demo_cycle(audit_dir=tmp_path / "demo_audit", production_registry=prod_registry)
        results.append(res)
        assert res.duration_seconds < 15.0
        assert res.rounds_completed == 2
        assert res.egress_block_rule == "FORBIDDEN_FIELD"
        assert res.k_release_status == "RELEASED_K_GE_2"
        assert res.corroboration_band == "2_banks"
        assert res.gate_decision == "approved"
        assert res.production_alias_untouched is True
        assert len(res.firewall_rejections) == 1

        # Verify no raw demo account IDs appear in metadata-only audit logs
        audit_text = str(res.audit_entries)
        assert "DEMO_SYN_SRC_A1" not in audit_text
        assert "DEMO_SYN_DST_B1" not in audit_text
        assert "FORBIDDEN_RAW_ACCOUNT_DEMO" not in audit_text

    # Confirm all 5 runs produced identical functional outcomes & distinct run_ids
    assert len({r.run_id for r in results}) == 5
    assert len({r.new_weights_checksum for r in results}) == 1
    assert len({r.gate_decision for r in results}) == 1
    assert len({r.k_release_status for r in results}) == 1
    assert prod_registry.get_version_by_alias("production").model_version == "v0.9.9-prod"
