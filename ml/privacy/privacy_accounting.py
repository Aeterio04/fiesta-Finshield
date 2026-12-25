"""Cumulative RDP privacy accountant tracking P1 (client) and P2 (record) separately (PRD §8.10)."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

from opacus.accountants import RDPAccountant
import yaml


def _load_budget_defaults(
    privacy_config_path: Path = Path("configs/privacy_modes.yaml"),
    schedule_config_path: Path = Path("configs/mlops_schedule.yaml"),
) -> dict[str, Any]:
    defaults: dict[str, Any] = {
        "record_delta": 1.0e-5,
        "client_delta": 0.05,
        "max_record_epsilon": 16.0,
        "max_client_epsilon": 32.0,
    }
    if privacy_config_path.exists():
        p_cfg = yaml.safe_load(privacy_config_path.read_text(encoding="utf-8")) or {}
        modes = p_cfg.get("modes", {})
        if "P2" in modes:
            defaults["record_delta"] = float(modes["P2"].get("delta", defaults["record_delta"]))
        if "P1" in modes:
            defaults["client_delta"] = float(modes["P1"].get("delta", defaults["client_delta"]))
    if schedule_config_path.exists():
        s_cfg = yaml.safe_load(schedule_config_path.read_text(encoding="utf-8")) or {}
        gates = s_cfg.get("promotion_gates", {})
        defaults["max_record_epsilon"] = float(
            gates.get("max_record_level_epsilon", defaults["max_record_epsilon"])
        )
        defaults["max_client_epsilon"] = float(
            gates.get("max_client_level_epsilon", defaults["max_client_epsilon"])
        )
    return defaults


class CumulativePrivacyAccountant:
    """Persists separate cumulative RDP accounts for record-level (P2) and client-level (P1) DP.

    Never emits a bare epsilon without mechanism, privacy unit, delta, accountant, sample rate,
    noise multiplier, clipping norm, step/round count, and composition period (PRD §8.10).
    """

    def __init__(
        self,
        record_delta: float | None = None,
        client_delta: float | None = None,
        max_record_epsilon: float | None = None,
        max_client_epsilon: float | None = None,
    ) -> None:
        defaults = _load_budget_defaults()
        self.record_delta = float(record_delta if record_delta is not None else defaults["record_delta"])
        self.client_delta = float(client_delta if client_delta is not None else defaults["client_delta"])
        self.max_record_epsilon = float(
            max_record_epsilon if max_record_epsilon is not None else defaults["max_record_epsilon"]
        )
        self.max_client_epsilon = float(
            max_client_epsilon if max_client_epsilon is not None else defaults["max_client_epsilon"]
        )

        self._record_accountant = RDPAccountant()
        self._client_accountant = RDPAccountant()
        self._record_events: list[dict[str, Any]] = []
        self._client_events: list[dict[str, Any]] = []

    def record_p2_cycle(
        self,
        cycle_id: int,
        sample_rate: float,
        noise_multiplier: float,
        steps: int,
        clipping_norm: float,
        delta: float | None = None,
        round_id: str | None = None,
        dataset_size: int | None = None,
        epochs: int | None = None,
        composition_period: str = "outer_cycle_cumulative",
    ) -> dict[str, Any]:
        """Compose record-level DP-SGD steps into the isolated P2 RDP accountant."""
        if not (0.0 < sample_rate <= 1.0):
            raise ValueError(f"P2 sample_rate must be in (0, 1], got {sample_rate}")
        if noise_multiplier <= 0.0:
            raise ValueError(f"P2 noise_multiplier must be > 0, got {noise_multiplier}")
        if steps <= 0:
            raise ValueError(f"P2 steps must be > 0, got {steps}")
        if clipping_norm <= 0.0:
            raise ValueError(f"P2 clipping_norm must be > 0, got {clipping_norm}")

        if delta is not None:
            self.record_delta = float(delta)

        prev_eps = self._safe_get_epsilon(self._record_accountant, self.record_delta)
        for _ in range(int(steps)):
            self._record_accountant.step(
                noise_multiplier=float(noise_multiplier),
                sample_rate=float(sample_rate),
            )
        new_eps, best_alpha = self._record_accountant.get_privacy_spent(delta=self.record_delta)
        if prev_eps is not None and new_eps + 1e-9 < prev_eps:
            raise AssertionError(
                f"RDP monotonicity violation on P2 track: prev={prev_eps}, new={new_eps}"
            )

        event = {
            "recorded_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            "cycle_id": int(cycle_id),
            "round_id": round_id,
            "sample_rate": float(sample_rate),
            "noise_multiplier": float(noise_multiplier),
            "steps": int(steps),
            "clipping_norm": float(clipping_norm),
            "dataset_size": int(dataset_size) if dataset_size is not None else None,
            "epochs": int(epochs) if epochs is not None else None,
            "composition_period": composition_period,
            "cumulative_epsilon": float(new_eps),
            "best_alpha": float(best_alpha),
        }
        self._record_events.append(event)
        return self.get_record_level_summary()

    def record_p1_round(
        self,
        cycle_id: int,
        noise_multiplier: float,
        steps: int = 1,
        sample_rate: float = 1.0,
        clipping_norm: float = 1.0,
        delta: float | None = None,
        round_id: str | None = None,
        composition_period: str = "outer_cycle_cumulative",
        allow_subsampling: bool = False,
    ) -> dict[str, Any]:
        """Compose client-level Gaussian mechanism rounds into the isolated P1 RDP accountant.

        Strictly forbids subsampling amplification (sample_rate < 1.0) in the 4/4 synchronous protocol.
        """
        if not allow_subsampling and float(sample_rate) < 1.0:
            raise ValueError(
                f"P1 subsampling amplification is forbidden in the 4-client synchronous protocol "
                f"(received sample_rate={sample_rate}; expected 1.0)."
            )
        if not (0.0 < sample_rate <= 1.0):
            raise ValueError(f"P1 sample_rate must be in (0, 1], got {sample_rate}")
        if noise_multiplier <= 0.0:
            raise ValueError(f"P1 noise_multiplier must be > 0, got {noise_multiplier}")
        if steps <= 0:
            raise ValueError(f"P1 steps must be > 0, got {steps}")
        if clipping_norm <= 0.0:
            raise ValueError(f"P1 clipping_norm must be > 0, got {clipping_norm}")

        if delta is not None:
            self.client_delta = float(delta)

        prev_eps = self._safe_get_epsilon(self._client_accountant, self.client_delta)
        for _ in range(int(steps)):
            self._client_accountant.step(
                noise_multiplier=float(noise_multiplier),
                sample_rate=float(sample_rate),
            )
        new_eps, best_alpha = self._client_accountant.get_privacy_spent(delta=self.client_delta)
        if prev_eps is not None and new_eps + 1e-9 < prev_eps:
            raise AssertionError(
                f"RDP monotonicity violation on P1 track: prev={prev_eps}, new={new_eps}"
            )

        event = {
            "recorded_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            "cycle_id": int(cycle_id),
            "round_id": round_id,
            "sample_rate": float(sample_rate),
            "noise_multiplier": float(noise_multiplier),
            "steps": int(steps),
            "clipping_norm": float(clipping_norm),
            "composition_period": composition_period,
            "subsampling_amplification_applied": bool(sample_rate < 1.0),
            "cumulative_epsilon": float(new_eps),
            "best_alpha": float(best_alpha),
        }
        self._client_events.append(event)
        return self.get_client_level_summary()

    @staticmethod
    def _safe_get_epsilon(accountant: RDPAccountant, delta: float) -> float | None:
        if not accountant.history:
            return None
        eps, _ = accountant.get_privacy_spent(delta=delta)
        return float(eps)

    def get_record_level_summary(self) -> dict[str, Any]:
        """Return full-context P2 record-level DP summary (never a bare epsilon)."""
        if self._record_events:
            eps, best_alpha = self._record_accountant.get_privacy_spent(delta=self.record_delta)
            last = self._record_events[-1]
            total_steps = sum(e["steps"] for e in self._record_events)
            cycles = sorted({e["cycle_id"] for e in self._record_events})
            formal = True
            within_budget = bool(eps <= self.max_record_epsilon)
        else:
            eps, best_alpha = 0.0, None
            last = {}
            total_steps = 0
            cycles = []
            formal = False
            within_budget = True

        return {
            "mode": "P2",
            "mechanism": "dp_sgd_opacus_poisson_gaussian",
            "privacy_unit": "transaction_record",
            "accountant": "rdp",
            "epsilon": float(eps),
            "delta": self.record_delta,
            "best_alpha": float(best_alpha) if best_alpha is not None else None,
            "sample_rate": last.get("sample_rate"),
            "noise_multiplier": last.get("noise_multiplier"),
            "clipping_norm": last.get("clipping_norm"),
            "total_steps_or_rounds": int(total_steps),
            "cycles_recorded": cycles,
            "composition_period": last.get("composition_period", "none"),
            "subsampling_amplification_applied": bool(
                last.get("sample_rate") is not None and last["sample_rate"] < 1.0
            ),
            "formal_dp_guarantee": formal,
            "budget_limit": self.max_record_epsilon,
            "within_budget": within_budget,
            "limitations_note": (
                "Record-level transaction DP protects single transaction rows, "
                "NOT automatically account-level or entity-level DP."
            ),
        }

    def get_client_level_summary(self) -> dict[str, Any]:
        """Return full-context P1 client-level DP summary (never a bare epsilon)."""
        if self._client_events:
            eps, best_alpha = self._client_accountant.get_privacy_spent(delta=self.client_delta)
            last = self._client_events[-1]
            total_rounds = sum(e["steps"] for e in self._client_events)
            cycles = sorted({e["cycle_id"] for e in self._client_events})
            formal = True
            within_budget = bool(eps <= self.max_client_epsilon)
            sub_amp = any(e.get("subsampling_amplification_applied", False) for e in self._client_events)
        else:
            eps, best_alpha = 0.0, None
            last = {}
            total_rounds = 0
            cycles = []
            formal = False
            within_budget = True
            sub_amp = False

        return {
            "mode": "P1",
            "mechanism": "client_update_clip_gaussian",
            "privacy_unit": "participating_client",
            "accountant": "rdp",
            "epsilon": float(eps),
            "delta": self.client_delta,
            "best_alpha": float(best_alpha) if best_alpha is not None else None,
            "sample_rate": last.get("sample_rate"),
            "noise_multiplier": last.get("noise_multiplier"),
            "clipping_norm": last.get("clipping_norm"),
            "total_steps_or_rounds": int(total_rounds),
            "cycles_recorded": cycles,
            "composition_period": last.get("composition_period", "none"),
            "subsampling_amplification_applied": sub_amp,
            "formal_dp_guarantee": formal,
            "budget_limit": self.max_client_epsilon,
            "within_budget": within_budget,
            "limitations_note": (
                "Client-level DP with 4 synchronous clients yields weak epsilon guarantees; "
                "no subsampling amplification is claimed when all 4 clients participate."
            ),
        }

    def get_summary(self) -> dict[str, Any]:
        """Return combined structured summary keeping P2 record-level and P1 client-level strictly separate."""
        return {
            "schema_version": "1.0.0",
            "record_level_dp": self.get_record_level_summary(),
            "client_level_dp": self.get_client_level_summary(),
        }

    def to_state_dict(self) -> dict[str, Any]:
        """Serialize complete accountant history for cross-cycle persistence & MLflow lineage."""
        return {
            "schema_version": "1.0.0",
            "saved_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            "record_delta": self.record_delta,
            "client_delta": self.client_delta,
            "max_record_epsilon": self.max_record_epsilon,
            "max_client_epsilon": self.max_client_epsilon,
            "record_rdp_history": [list(entry) for entry in self._record_accountant.history],
            "client_rdp_history": [list(entry) for entry in self._client_accountant.history],
            "record_events": list(self._record_events),
            "client_events": list(self._client_events),
        }

    def save_state(self, state_path: Path) -> None:
        """Persist cumulative privacy accountant state to JSON."""
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(self.to_state_dict(), indent=2), encoding="utf-8")

    @classmethod
    def from_state_dict(cls, payload: dict[str, Any]) -> "CumulativePrivacyAccountant":
        """Reconstruct accountant preserving exact RDPAccountant.history composition state."""
        acc = cls(
            record_delta=float(payload["record_delta"]),
            client_delta=float(payload["client_delta"]),
            max_record_epsilon=float(payload["max_record_epsilon"]),
            max_client_epsilon=float(payload["max_client_epsilon"]),
        )
        acc._record_accountant.history = [
            (float(noise), float(rate), int(steps)) for noise, rate, steps in payload.get("record_rdp_history", [])
        ]
        acc._client_accountant.history = [
            (float(noise), float(rate), int(steps)) for noise, rate, steps in payload.get("client_rdp_history", [])
        ]
        acc._record_events = list(payload.get("record_events", []))
        acc._client_events = list(payload.get("client_events", []))
        return acc

    @classmethod
    def load_state(cls, state_path: Path) -> "CumulativePrivacyAccountant":
        """Load cumulative privacy accountant state from JSON."""
        payload = json.loads(state_path.read_text(encoding="utf-8"))
        return cls.from_state_dict(payload)
