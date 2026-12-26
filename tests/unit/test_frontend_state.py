"""Unit tests for BE-3 RBAC, artifact loader, E1-E3 binding, graph_viz, and all 6 Streamlit pages."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from frontend.components.charts import (
    build_per_bank_bars,
    build_pr_auc_curve,
    build_privacy_utility_curve,
)
from frontend.components.graph_viz import build_token_graph_figure
from frontend.state.artifact_loader import (
    ArtifactLoadError,
    PAGE_ARTIFACT_BINDINGS,
    load_artifact,
    load_bound_experiment_section,
    load_page_artifact,
)
from frontend.state.rbac import (
    ALL_ROLES,
    DEMO_ROLE_SELECTOR_LABEL,
    can_resolve_bank_raw_ids,
    check_page_access,
    filter_bank_records,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_rbac_role_scoping_and_no_cross_bank_resolution() -> None:
    assert len(ALL_ROLES) == 7

    assert can_resolve_bank_raw_ids("Bank A Investigator", "bank_A") is True
    assert can_resolve_bank_raw_ids("Bank A Investigator", "bank_B") is False
    assert can_resolve_bank_raw_ids("Bank B Investigator", "bank_A") is False

    for central in ("Consortium Operator", "Security Operator", "Evaluator"):
        for bank in ("bank_A", "bank_B", "bank_C", "bank_D"):
            assert can_resolve_bank_raw_ids(central, bank) is False

    ok, _ = check_page_access("Admin_Root", "overview")
    assert ok is False

    sample_rows = [
        {"bank_id": "bank_A", "transaction_count": 100, "src_account": "RAW1"},
        {"bank_id": "bank_B", "transaction_count": 200, "entity_id": "RAW2"},
    ]
    scoped_a = filter_bank_records("Bank A Investigator", sample_rows)
    assert len(scoped_a) == 1 and scoped_a[0]["bank_id"] == "bank_A"
    assert "src_account" not in scoped_a[0]

    central_rows = filter_bank_records("Consortium Operator", sample_rows)
    assert len(central_rows) == 2
    assert all("src_account" not in r and "entity_id" not in r for r in central_rows)


def test_artifact_loader_mock_fallback_and_malformed_real_error(tmp_path: Path) -> None:
    exp_dir = tmp_path / "experiments"
    exp_dir.mkdir()

    loaded = load_artifact("overview.json", experiments_dir=exp_dir, mock_dir=REPO_ROOT / "artifacts" / "mock")
    assert loaded.is_mock is True

    (exp_dir / "overview.json").write_text("{not valid json", encoding="utf-8")
    with pytest.raises(ArtifactLoadError, match="Malformed JSON"):
        load_artifact("overview.json", experiments_dir=exp_dir, mock_dir=REPO_ROOT / "artifacts" / "mock")

    (exp_dir / "overview.json").write_text(json.dumps({"unexpected": 1}), encoding="utf-8")
    with pytest.raises(ArtifactLoadError, match="Schema validation failed"):
        load_artifact("overview.json", experiments_dir=exp_dir, mock_dir=REPO_ROOT / "artifacts" / "mock")


def test_e1_e2_e3_binding_blocks_when_missing_and_adapts_when_present(tmp_path: Path) -> None:
    exp_dir = tmp_path / "experiments"
    exp_dir.mkdir()
    mock_dir = REPO_ROOT / "artifacts" / "mock"

    ov_mock = load_artifact("overview.json", experiments_dir=exp_dir, mock_dir=mock_dir)
    fed_mock = load_artifact("federated_training.json", experiments_dir=exp_dir, mock_dir=mock_dir)
    priv_mock = load_artifact("privacy.json", experiments_dir=exp_dir, mock_dir=mock_dir)

    # Missing E1/E2/E3 -> mock fallback + BLOCKED flag
    s1 = load_bound_experiment_section("e1_baselines.json", "E1", ov_mock, experiments_dir=exp_dir)
    s2 = load_bound_experiment_section("e2_federated_uplift.json", "E2", fed_mock, experiments_dir=exp_dir)
    s3 = load_bound_experiment_section("e3_privacy_utility.json", "E3", priv_mock, experiments_dir=exp_dir)
    assert s1.blocked_missing_ml is True and s1.is_mock is True
    assert s2.blocked_missing_ml is True and s2.is_mock is True
    assert s3.blocked_missing_ml is True and s3.is_mock is True

    # Present valid E1/E2/E3 -> REAL data adapted cleanly
    (exp_dir / "e1_baselines.json").write_text(
        json.dumps({"local_xgboost": {"bank_A": {"pr_auc": 0.41}}, "local_mlp": {"bank_A": {"pr_auc": 0.31}}}),
        encoding="utf-8",
    )
    (exp_dir / "e2_federated_uplift.json").write_text(
        json.dumps({"round_metrics": [{"cycle_id": 1, "round": 1, "global_pr_auc": 0.38}], "per_bank_metrics": [{"bank_id": "bank_A", "pr_auc": 0.38}]}),
        encoding="utf-8",
    )
    (exp_dir / "e3_privacy_utility.json").write_text(
        json.dumps({"active_mode": "P2", "privacy_utility_curve": [{"mode": "P2", "epsilon": 4.0, "pr_auc": 0.33}]}),
        encoding="utf-8",
    )
    r1 = load_bound_experiment_section("e1_baselines.json", "E1", ov_mock, experiments_dir=exp_dir)
    r2 = load_bound_experiment_section("e2_federated_uplift.json", "E2", fed_mock, experiments_dir=exp_dir)
    r3 = load_bound_experiment_section("e3_privacy_utility.json", "E3", priv_mock, experiments_dir=exp_dir)
    assert r1.blocked_missing_ml is False and r1.status_label == "REAL"
    assert r2.blocked_missing_ml is False and r2.data["round_metrics"][0]["global_pr_auc"] == 0.38
    assert r3.blocked_missing_ml is False and r3.data["privacy_utility_curve"][0]["epsilon"] == 4.0


def test_charts_and_graph_viz_reject_raw_identifiers() -> None:
    fig_pr = build_pr_auc_curve(
        [{"cycle_id": 1, "round": 1, "global_pr_auc": 0.25, "local_mean_pr_auc": 0.20}],
        positive_prevalence=0.0011,
    )
    assert "0.1100%" in fig_pr.layout.title.text

    fig_bars = build_per_bank_bars(
        [{"bank_id": "bank_A", "pr_auc": 0.35, "recall_at_fpr": 0.58, "fpr": 0.02}],
        bank_prevalence={"bank_A": 0.0011},
    )
    assert len(fig_bars.data) == 3

    fig_pu = build_privacy_utility_curve(
        [{"mode": "P0", "epsilon": None, "pr_auc": 0.39}, {"mode": "P2", "epsilon": 8.0, "pr_auc": 0.35}],
        privacy_unit="transaction_record",
        positive_prevalence=0.0011,
    )
    assert "transaction_record" in fig_pu.layout.title.text

    fig_g = build_token_graph_figure(
        [{"id": "tok_a", "namespace": "acct", "risk_band": "high"}, {"id": "tok_e", "namespace": "entity", "risk_band": "high"}],
        [{"src": "tok_a", "dst": "tok_e", "time_bucket": "2022-09-07T00_to_06", "amount_bucket": "USD:10k_to_50k", "count": 2}],
    )
    assert len(fig_g.data) >= 3

    with pytest.raises(ValueError, match="Raw identifier field"):
        build_token_graph_figure([{"id": "tok_a", "src_account": "RAW_123"}], [])


@pytest.mark.parametrize(
    "script_path",
    [
        "frontend/app.py",
        "frontend/pages/1_overview.py",
        "frontend/pages/2_federated_training.py",
        "frontend/pages/3_privacy.py",
        "frontend/pages/4_cross_bank_intelligence.py",
        "frontend/pages/5_investigation.py",
        "frontend/pages/6_typology_demo.py",
    ],
)
def test_all_6_streamlit_pages_render_across_all_7_roles_without_exception(script_path: str) -> None:
    abs_script = REPO_ROOT / script_path
    for role in ALL_ROLES:
        at = AppTest.from_file(abs_script, default_timeout=15)
        at.session_state["demo_role"] = role
        at.run()
        assert not at.exception, f"Exception on {script_path} for role {role}: {at.exception}"
        assert any(sb.label == DEMO_ROLE_SELECTOR_LABEL for sb in at.sidebar.selectbox)
        if script_path != "frontend/app.py":
            assert any("MOCK DATA" in w.value for w in at.warning), (
                f"Expected MOCK DATA badge on {script_path} for role {role}"
            )
        if script_path == "frontend/pages/5_investigation.py" and role == "Bank B Investigator":
            # Mock investigation.json only has bank_A alert -> Bank B Investigator sees scoped empty warning
            assert any("No alerts available" in w.value for w in at.warning)


def test_streamlit_page_shows_error_on_malformed_real_artifact(tmp_path: Path, monkeypatch) -> None:
    exp_dir = tmp_path / "artifacts" / "experiments"
    mock_dir = tmp_path / "artifacts" / "mock"
    exp_dir.mkdir(parents=True)
    mock_dir.mkdir(parents=True)
    (exp_dir / "overview.json").write_text("{bad json", encoding="utf-8")
    (mock_dir / "overview.json").write_text(
        (REPO_ROOT / "artifacts" / "mock" / "overview.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    at = AppTest.from_file(REPO_ROOT / "frontend/pages/1_overview.py", default_timeout=15)
    at.run()
    assert not at.exception
    assert any("Failed to load live overview" in e.value for e in at.error)
    assert not any("MOCK DATA" in w.value for w in at.warning)


def test_page_artifact_bindings_and_live_demo_button_rbac(tmp_path: Path) -> None:
    assert PAGE_ARTIFACT_BINDINGS[2]["real_files"] == ["mlops_lifecycle.json"]
    assert PAGE_ARTIFACT_BINDINGS[2]["mock_file"] == "federated_training.json"
    assert PAGE_ARTIFACT_BINDINGS[4]["real_files"] == ["cross_bank_intelligence.json", "e6_graph_patterns.json"]
    assert PAGE_ARTIFACT_BINDINGS[4]["mock_file"] == "cross_bank.json"
    assert PAGE_ARTIFACT_BINDINGS[5]["real_files"] == ["investigation_alerts.json"]
    assert PAGE_ARTIFACT_BINDINGS[5]["mock_file"] == "investigation.json"
    assert PAGE_ARTIFACT_BINDINGS[6]["real_files"] == ["e7_heldout_typology.json"]
    assert PAGE_ARTIFACT_BINDINGS[6]["mock_file"] == "typology_demo.json"

    # When real files exist in tmp_path, load_page_artifact loads real instead of mock
    exp_dir = tmp_path / "exp"
    exp_dir.mkdir()
    mock_dir = REPO_ROOT / "artifacts" / "mock"
    for page_num, spec in ((2, "federated_training.json"), (5, "investigation.json"), (6, "typology_demo.json")):
        real_name = PAGE_ARTIFACT_BINDINGS[page_num]["real_files"][0]
        raw = json.loads((mock_dir / spec).read_text(encoding="utf-8"))
        raw["is_mock"] = False
        (exp_dir / real_name).write_text(json.dumps(raw), encoding="utf-8")
        loaded = load_page_artifact(page_num, experiments_dir=exp_dir, mock_dir=mock_dir)
        assert loaded.is_mock is False and loaded.filename == real_name

    # Live button on Page 2 & Page 4: disabled for non-operator, enabled & functional for Consortium Operator
    for p_path in ("frontend/pages/2_federated_training.py", "frontend/pages/4_cross_bank_intelligence.py"):
        at_inv = AppTest.from_file(REPO_ROOT / p_path, default_timeout=15)
        at_inv.session_state["demo_role"] = "Bank A Investigator"
        at_inv.run()
        demo_btns = [b for b in at_inv.button if "Run Live Federated" in b.label]
        assert len(demo_btns) == 1 and demo_btns[0].disabled is True

        at_op = AppTest.from_file(REPO_ROOT / p_path, default_timeout=15)
        at_op.session_state["demo_role"] = "Consortium Operator"
        at_op.run()
        demo_btns_op = [b for b in at_op.button if "Run Live Federated" in b.label]
        assert len(demo_btns_op) == 1
        if not demo_btns_op[0].disabled:
            demo_btns_op[0].click().run()
            assert not at_op.exception
            assert any("Production alias untouched: `True`" in s.value for s in at_op.success)
