"""Role-based access control (RBAC) for FinShield Streamlit pages (PRD Control & 8.14).

The sidebar role switcher is strictly a DEMO ROLE SWITCH, not authentication.
No role may resolve another bank's raw account or entity identifiers.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

ALL_ROLES: tuple[str, ...] = (
    "Bank A Investigator",
    "Bank B Investigator",
    "Bank C Investigator",
    "Bank D Investigator",
    "Consortium Operator",
    "Security Operator",
    "Evaluator",
)

DEFAULT_ROLE = "Consortium Operator"
DEMO_ROLE_SELECTOR_LABEL = "Demo Role Switch (not authentication)"

RAW_IDENTIFIER_KEYS: frozenset[str] = frozenset(
    {
        "src_account",
        "dst_account",
        "account_number",
        "account",
        "entity_id",
        "entity_name",
        "from_bank",
        "to_bank",
    }
)


@dataclass(frozen=True)
class RolePolicy:
    """Scoped authorization policy for a FinShield UI role."""

    role: str
    scoped_bank_id: Optional[str]  # "bank_A".."bank_D" for investigators; None for central roles
    allowed_pages: frozenset[str]
    can_view_all_banks_aggregate: bool
    can_trigger_ops: bool
    description: str


ROLE_POLICIES: dict[str, RolePolicy] = {
    "Bank A Investigator": RolePolicy(
        role="Bank A Investigator",
        scoped_bank_id="bank_A",
        allowed_pages=frozenset({"home", "overview", "federated_training", "privacy", "cross_bank", "investigation", "typology_demo"}),
        can_view_all_banks_aggregate=False,
        can_trigger_ops=False,
        description="Scoped to Bank A metrics and local cases only. Cannot view or resolve Bank B/C/D identifiers.",
    ),
    "Bank B Investigator": RolePolicy(
        role="Bank B Investigator",
        scoped_bank_id="bank_B",
        allowed_pages=frozenset({"home", "overview", "federated_training", "privacy", "cross_bank", "investigation", "typology_demo"}),
        can_view_all_banks_aggregate=False,
        can_trigger_ops=False,
        description="Scoped to Bank B metrics and local cases only. Cannot view or resolve Bank A/C/D identifiers.",
    ),
    "Bank C Investigator": RolePolicy(
        role="Bank C Investigator",
        scoped_bank_id="bank_C",
        allowed_pages=frozenset({"home", "overview", "federated_training", "privacy", "cross_bank", "investigation", "typology_demo"}),
        can_view_all_banks_aggregate=False,
        can_trigger_ops=False,
        description="Scoped to Bank C metrics and local cases only. Cannot view or resolve Bank A/B/D identifiers.",
    ),
    "Bank D Investigator": RolePolicy(
        role="Bank D Investigator",
        scoped_bank_id="bank_D",
        allowed_pages=frozenset({"home", "overview", "federated_training", "privacy", "cross_bank", "investigation", "typology_demo"}),
        can_view_all_banks_aggregate=False,
        can_trigger_ops=False,
        description="Scoped to Bank D metrics and local cases only. Cannot view or resolve Bank A/B/C identifiers.",
    ),
    "Consortium Operator": RolePolicy(
        role="Consortium Operator",
        scoped_bank_id=None,
        allowed_pages=frozenset({"home", "overview", "federated_training", "privacy", "cross_bank", "investigation", "typology_demo"}),
        can_view_all_banks_aggregate=True,
        can_trigger_ops=True,
        description="Central FL & MLOps operator. Aggregate/pseudonymous metrics only; zero raw bank ID resolution.",
    ),
    "Security Operator": RolePolicy(
        role="Security Operator",
        scoped_bank_id=None,
        allowed_pages=frozenset({"home", "overview", "federated_training", "privacy", "cross_bank", "investigation", "typology_demo"}),
        can_view_all_banks_aggregate=True,
        can_trigger_ops=False,
        description="Security & audit metadata view only. Zero access to raw bank rows, raw IDs, or token secrets.",
    ),
    "Evaluator": RolePolicy(
        role="Evaluator",
        scoped_bank_id=None,
        allowed_pages=frozenset({"home", "overview", "federated_training", "privacy", "cross_bank", "investigation", "typology_demo"}),
        can_view_all_banks_aggregate=True,
        can_trigger_ops=False,
        description="Read-only reviewer access to approved aggregate and pseudonymous outputs.",
    ),
}


def get_role_policy(role: str) -> RolePolicy:
    """Return RolePolicy for role, failing closed on unknown roles."""
    policy = ROLE_POLICIES.get(role)
    if policy is None:
        raise ValueError(f"Unknown RBAC role: {role!r}")
    return policy


def can_resolve_bank_raw_ids(role: str, target_bank_id: str) -> bool:
    """Return True only when role is an investigator for target_bank_id.

    No central role and no cross-bank investigator may ever resolve another bank's raw IDs.
    """
    policy = get_role_policy(role)
    return policy.scoped_bank_id is not None and policy.scoped_bank_id == target_bank_id


def check_page_access(role: str, page_id: str) -> tuple[bool, str]:
    """Verify whether role is authorized to access page_id (used on every page including direct URL)."""
    try:
        policy = get_role_policy(role)
    except ValueError as exc:
        return False, str(exc)
    if page_id not in policy.allowed_pages:
        return False, f"Role '{role}' is not authorized to view page '{page_id}'."
    return True, "authorized"


def _strip_raw_identifiers(value: Any) -> Any:
    """Recursively strip any raw identifier keys from dicts and lists."""
    if isinstance(value, dict):
        return {
            k: _strip_raw_identifiers(v)
            for k, v in value.items()
            if str(k).lower() not in RAW_IDENTIFIER_KEYS
        }
    if isinstance(value, list):
        return [_strip_raw_identifiers(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_strip_raw_identifiers(item) for item in value)
    return value


def filter_bank_records(
    role: str,
    records: list[dict[str, Any]],
    bank_key: str = "bank_id",
) -> list[dict[str, Any]]:
    """Scope bank-level records by role and recursively strip raw identifier keys."""
    policy = get_role_policy(role)
    filtered: list[dict[str, Any]] = []
    for row in records:
        if policy.scoped_bank_id is not None and row.get(bank_key) != policy.scoped_bank_id:
            continue
        filtered.append(_strip_raw_identifiers(row))
    return filtered


def enforce_page_rbac(page_id: str) -> RolePolicy:
    """Enforce RBAC on a Streamlit page (including direct URL access) and render demo role switch."""
    import streamlit as st

    if "demo_role" not in st.session_state or st.session_state["demo_role"] not in ROLE_POLICIES:
        st.session_state["demo_role"] = DEFAULT_ROLE

    with st.sidebar:
        st.markdown("### Access Context")
        selected_role = st.selectbox(
            DEMO_ROLE_SELECTOR_LABEL,
            options=list(ALL_ROLES),
            key="demo_role",
            help="Switches UI scoping for demonstration only; does not perform user authentication.",
        )
        policy = get_role_policy(selected_role)
        st.caption(f"**Demo Role Switch (not authentication)**\n\n{policy.description}")
        if policy.scoped_bank_id:
            st.info(f"Scoped institution: `{policy.scoped_bank_id}` (cross-bank raw ID resolution disabled)")
        else:
            st.info("Central aggregate/pseudonymous scope (zero raw bank identifier resolution)")

    allowed, msg = check_page_access(selected_role, page_id)
    if not allowed:
        st.error(f"Access denied: {msg}")
        st.stop()

    return policy
