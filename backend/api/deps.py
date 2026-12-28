"""Role parsing, RBAC Scope enforcement, and typed API error handling."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from fastapi import Depends, Header, Query


class ApiError(Exception):
    """Structured API error converted to ErrorResponse without leaking paths or tracebacks."""

    def __init__(self, status_code: int, code: str, message: str, hint: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.hint = hint


@dataclass(frozen=True)
class Scope:
    """Resolved role and strict permission boundary for a single request."""

    role: str
    label: str
    bank_id: Optional[str]
    can_view_overview_security: bool
    can_view_alert_details: bool
    can_triage_alerts: bool
    can_view_network_graph: bool
    can_view_all_network_tokens: bool
    can_view_network_patterns: bool
    can_view_network_pattern_tokens: bool
    can_view_network_evaluation: bool
    can_view_models_lifecycle: bool
    can_view_models_training: bool
    can_view_typology_lab: bool
    can_view_experiments: frozenset[str]
    can_view_privacy: bool
    can_view_all_bank_audit: bool
    can_trigger_demo: bool
    can_view_all_demo_lanes: bool

    @property
    def is_bank_role(self) -> bool:
        return self.bank_id is not None

    def allows_bank(self, bank_id: Optional[str]) -> bool:
        if self.bank_id is None:
            return True
        return bank_id == self.bank_id


def _bank_scope(role: str, label: str, bank_id: str) -> Scope:
    return Scope(
        role=role,
        label=label,
        bank_id=bank_id,
        can_view_overview_security=False,
        can_view_alert_details=True,
        can_triage_alerts=True,
        can_view_network_graph=True,
        can_view_all_network_tokens=False,
        can_view_network_patterns=True,
        can_view_network_pattern_tokens=False,
        can_view_network_evaluation=True,
        can_view_models_lifecycle=True,
        can_view_models_training=True,
        can_view_typology_lab=True,
        can_view_experiments=frozenset({"e1", "e2", "e3", "e4", "e5", "e7", "e8"}),
        can_view_privacy=True,
        can_view_all_bank_audit=False,
        can_trigger_demo=False,
        can_view_all_demo_lanes=False,
    )


ROLE_SCOPES: dict[str, Scope] = {
    "bank_a": _bank_scope("bank_a", "Bank A Investigator", "bank_A"),
    "bank_b": _bank_scope("bank_b", "Bank B Investigator", "bank_B"),
    "bank_c": _bank_scope("bank_c", "Bank C Investigator", "bank_C"),
    "bank_d": _bank_scope("bank_d", "Bank D Investigator", "bank_D"),
    "consortium": Scope(
        role="consortium",
        label="Consortium Operator",
        bank_id=None,
        can_view_overview_security=True,
        can_view_alert_details=False,
        can_triage_alerts=False,
        can_view_network_graph=True,
        can_view_all_network_tokens=True,
        can_view_network_patterns=True,
        can_view_network_pattern_tokens=True,
        can_view_network_evaluation=True,
        can_view_models_lifecycle=True,
        can_view_models_training=True,
        can_view_typology_lab=True,
        can_view_experiments=frozenset({"e1", "e2", "e3", "e4", "e5", "e7", "e8"}),
        can_view_privacy=True,
        can_view_all_bank_audit=True,
        can_trigger_demo=True,
        can_view_all_demo_lanes=True,
    ),
    "security": Scope(
        role="security",
        label="Security Operator",
        bank_id=None,
        can_view_overview_security=True,
        can_view_alert_details=False,
        can_triage_alerts=False,
        can_view_network_graph=False,
        can_view_all_network_tokens=False,
        can_view_network_patterns=False,
        can_view_network_pattern_tokens=False,
        can_view_network_evaluation=False,
        can_view_models_lifecycle=True,
        can_view_models_training=False,
        can_view_typology_lab=False,
        can_view_experiments=frozenset({"e3", "e5"}),
        can_view_privacy=True,
        can_view_all_bank_audit=True,
        can_trigger_demo=False,
        can_view_all_demo_lanes=True,
    ),
    "evaluator": Scope(
        role="evaluator",
        label="Evaluator",
        bank_id=None,
        can_view_overview_security=False,
        can_view_alert_details=False,
        can_triage_alerts=False,
        can_view_network_graph=False,
        can_view_all_network_tokens=False,
        can_view_network_patterns=True,
        can_view_network_pattern_tokens=False,
        can_view_network_evaluation=True,
        can_view_models_lifecycle=True,
        can_view_models_training=True,
        can_view_typology_lab=True,
        can_view_experiments=frozenset({"e1", "e2", "e3", "e4", "e5", "e7", "e8"}),
        can_view_privacy=True,
        can_view_all_bank_audit=True,
        can_trigger_demo=False,
        can_view_all_demo_lanes=True,
    ),
}

ALL_API_ROLES: tuple[str, ...] = (
    "bank_a",
    "bank_b",
    "bank_c",
    "bank_d",
    "consortium",
    "security",
    "evaluator",
)


def resolve_scope(raw_role: Optional[str]) -> Scope:
    """Resolve and validate the FinShield role identifier."""
    if raw_role is None or not raw_role.strip():
        raise ApiError(
            status_code=401,
            code="MISSING_ROLE",
            message="Missing X-FinShield-Role header.",
            hint="Select a demo role and pass X-FinShield-Role.",
        )
    normalized = raw_role.strip().lower()
    scope = ROLE_SCOPES.get(normalized)
    if scope is None:
        raise ApiError(
            status_code=401,
            code="INVALID_ROLE",
            message="Unknown demo role supplied.",
            hint=f"Allowed roles: {', '.join(ALL_API_ROLES)}.",
        )
    return scope


def get_scope(
    x_finshield_role: Optional[str] = Header(default=None, alias="X-FinShield-Role"),
) -> Scope:
    """FastAPI dependency returning validated Scope from X-FinShield-Role header."""
    return resolve_scope(x_finshield_role)


def get_sse_scope(
    role: Optional[str] = Query(default=None, description="Role for EventSource streams."),
    x_finshield_role: Optional[str] = Header(default=None, alias="X-FinShield-Role"),
) -> Scope:
    """FastAPI dependency for SSE stream where EventSource sets ?role=."""
    return resolve_scope(role if role is not None else x_finshield_role)


def require_allowed(condition: bool, action: str) -> None:
    """Raise 403 ApiError when the active role lacks permission."""
    if not condition:
        raise ApiError(
            status_code=403,
            code="FORBIDDEN_ROLE",
            message=f"Active demo role is not permitted to access {action}.",
            hint="Switch to an authorized demo role to view this resource.",
        )
