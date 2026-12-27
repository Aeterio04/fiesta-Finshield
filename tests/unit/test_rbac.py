"""Unit tests for RBAC scoping, direct URL/artifact guards, and honest-claim disclosures (FR-UI-01/02)."""

from __future__ import annotations

from pathlib import Path

import pytest

from frontend.state.artifact_loader import (
    ArtifactLoadError,
    load_artifact,
    load_page_artifact,
)
from frontend.state.rbac import (
    ALL_ROLES,
    RAW_IDENTIFIER_KEYS,
    can_resolve_bank_raw_ids,
    check_page_access,
    filter_bank_records,
    get_role_policy,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
REQUIRED_ROLES = (
    "Bank A Investigator",
    "Bank B Investigator",
    "Consortium Operator",
    "Security Operator",
    "Evaluator",
)


def test_all_required_roles_present_and_unknown_role_fails_closed() -> None:
    for role in REQUIRED_ROLES:
        assert role in ALL_ROLES
        policy = get_role_policy(role)
        assert policy.role == role

    with pytest.raises(ValueError, match="Unknown RBAC role"):
        get_role_policy("SuperAdmin")

    allowed, msg = check_page_access("SuperAdmin", "overview")
    assert allowed is False
    assert "Unknown RBAC role" in msg


def test_no_cross_bank_or_central_raw_id_resolution() -> None:
    assert can_resolve_bank_raw_ids("Bank A Investigator", "bank_A") is True
    for other in ("bank_B", "bank_C", "bank_D"):
        assert can_resolve_bank_raw_ids("Bank A Investigator", other) is False

    assert can_resolve_bank_raw_ids("Bank B Investigator", "bank_B") is True
    for other in ("bank_A", "bank_C", "bank_D"):
        assert can_resolve_bank_raw_ids("Bank B Investigator", other) is False

    # Central roles may NEVER resolve any bank's raw IDs.
    for central_role in ("Consortium Operator", "Security Operator", "Evaluator"):
        for bank_id in ("bank_A", "bank_B", "bank_C", "bank_D"):
            assert can_resolve_bank_raw_ids(central_role, bank_id) is False


def test_only_consortium_operator_can_trigger_ops() -> None:
    assert get_role_policy("Consortium Operator").can_trigger_ops is True
    for role in ("Bank A Investigator", "Bank B Investigator", "Security Operator", "Evaluator"):
        assert get_role_policy(role).can_trigger_ops is False


def test_filter_bank_records_blocks_cross_bank_and_strips_raw_ids_including_nested() -> None:
    rows = [
        {
            "bank_id": "bank_A",
            "token": "tok_a_1",
            "src_account": "RAW_A_123",
            "entity_name": "ACME CORP",
            "meta": {"dst_account": "RAW_B_999", "safe_metric": 0.5},
        },
        {
            "bank_id": "bank_B",
            "token": "tok_b_1",
            "account_number": "RAW_B_456",
            "from_bank": "002",
            "meta": {"entity_id": "ENT_B_777", "safe_metric": 0.8},
        },
    ]

    bank_a_view = filter_bank_records("Bank A Investigator", rows)
    assert len(bank_a_view) == 1
    assert bank_a_view[0]["bank_id"] == "bank_A"
    assert bank_a_view[0]["token"] == "tok_a_1"
    assert "RAW_A_123" not in str(bank_a_view)
    assert "RAW_B_999" not in str(bank_a_view)
    assert "tok_b_1" not in str(bank_a_view)

    bank_b_view = filter_bank_records("Bank B Investigator", rows)
    assert len(bank_b_view) == 1
    assert bank_b_view[0]["bank_id"] == "bank_B"
    assert bank_b_view[0]["token"] == "tok_b_1"
    assert "RAW_B_456" not in str(bank_b_view)
    assert "ENT_B_777" not in str(bank_b_view)
    assert "tok_a_1" not in str(bank_b_view)

    for central_role in ("Consortium Operator", "Security Operator", "Evaluator"):
        c_view = filter_bank_records(central_role, rows)
        assert len(c_view) == 2
        rendered = str(c_view)
        for raw_canary in ("RAW_A_123", "ACME CORP", "RAW_B_999", "RAW_B_456", "ENT_B_777"):
            assert raw_canary not in rendered
        for row in c_view:
            for key in RAW_IDENTIFIER_KEYS:
                assert key not in row


def test_direct_page_url_and_direct_artifact_path_guards(tmp_path: Path) -> None:
    # Direct page access checks fail closed on unknown page IDs.
    for role in REQUIRED_ROLES:
        allowed, _ = check_page_access(role, "admin_raw_export")
        assert allowed is False

    # Direct artifact path traversal / unapproved filename must be rejected.
    for bad_name in ("../configs/seeds.yaml", "../../.env", "bank_A_raw.parquet", "unknown.json"):
        with pytest.raises(ValueError, match="Unknown artifact filename"):
            load_artifact(bad_name)

    # Mock investigation artifact contains bank_A only; Bank B gets zero alerts.
    loaded_p5 = load_page_artifact(5, experiments_dir=tmp_path / "missing_exp")
    assert loaded_p5.is_mock is True
    alerts = loaded_p5.data.model_dump()["alerts"]
    assert len(filter_bank_records("Bank A Investigator", alerts)) >= 1
    assert filter_bank_records("Bank B Investigator", alerts) == []

    # Malformed real artifact fails loudly instead of silently falling back.
    exp_dir = tmp_path / "exp"
    exp_dir.mkdir()
    (exp_dir / "overview.json").write_text("{not valid json", encoding="utf-8")
    with pytest.raises(ArtifactLoadError, match="Malformed JSON"):
        load_page_artifact(1, experiments_dir=exp_dir)


def test_all_six_pages_render_mock_banner_and_honest_claims_footer() -> None:
    pages_dir = REPO_ROOT / "frontend" / "pages"
    for page_file in sorted(pages_dir.glob("[1-6]_*.py")):
        src = page_file.read_text(encoding="utf-8")
        assert "enforce_page_rbac(" in src, f"{page_file.name} missing enforce_page_rbac"
        assert "render_artifact_status_banner(" in src, f"{page_file.name} missing mock/real banner"
        assert "render_honest_claims_footer(" in src, f"{page_file.name} missing honest-claims footer"
        assert "confidence interval" not in src.lower(), f"{page_file.name} claims CI without multi-seed guard"
