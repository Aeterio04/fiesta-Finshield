"""Narrow BankClient RPC implementation (PRD 14.3).

Never exposes raw dataframes, raw transaction rows, or local token maps.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timezone
from typing import Any, Callable, Mapping, Optional, Sequence

from cryptography.hazmat.primitives.asymmetric import ed25519

from backend.bank_runtime.model_service import BankModelService
from backend.orchestrator.fl_coordinator import serialize_weights_for_m2
from backend.security.egress_firewall import EgressFirewall
from backend.security.envelope_signer import canonical_json_bytes, sign_envelope
from backend.security.tokenizer import HmacTokenizer
from shared import FEATURE_SCHEMA_VERSION, PROTOCOL_VERSION
from shared.interfaces.bank_client import BankClient
from shared.schemas.envelopes import Channel, MessageEnvelope, MessageType
from shared.schemas.messages import EdgeType, M6CrossBankHint, PrivacyMode, RiskBand, SampleWeightPolicy


def _bucket_amount(amount: float, currency: str) -> str:
    if amount < 1_000:
        band = "lt_1k"
    elif amount < 10_000:
        band = "1k_to_10k"
    elif amount < 50_000:
        band = "10k_to_50k"
    else:
        band = "ge_50k"
    return f"{currency}:{band}"


def _coarse_time_bucket(ts: datetime, bucket_hours: int = 6) -> str:
    utc = ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts.astimezone(timezone.utc)
    start_h = (utc.hour // bucket_hours) * bucket_hours
    end_h = start_h + bucket_hours
    return f"{utc.strftime('%Y-%m-%d')}T{start_h:02d}_to_{end_h:02d}"


def _expiry_bucket(ts: datetime, ttl_days: int = 7) -> str:
    utc = ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts.astimezone(timezone.utc)
    from datetime import timedelta

    exp = utc + timedelta(days=ttl_days)
    return _coarse_time_bucket(exp)


class FinShieldBankNode(BankClient):
    """Concrete bank-side node implementing narrow BankClient RPCs."""

    def __init__(
        self,
        bank_id: str,
        signing_private_key: ed25519.Ed25519PrivateKey,
        tokenizer: HmacTokenizer,
        egress_firewall: EgressFirewall,
        token_period_id: str = "2022-09-P1",
        feature_schema_version: str = FEATURE_SCHEMA_VERSION,
        model_service: Optional[BankModelService] = None,
        trainer_fn: Optional[Callable[[dict[str, Any], dict[str, Any]], tuple[dict[str, Any], dict[str, Any]]]] = None,
        validator_fn: Optional[Callable[[dict[str, Any], str], dict[str, float]]] = None,
        local_rows: Optional[Sequence[Mapping[str, Any]]] = None,
    ) -> None:
        self._bank_id = bank_id
        self._private_key = signing_private_key
        self._tokenizer = tokenizer
        self._egress = egress_firewall
        self._token_period_id = token_period_id
        self._feature_schema_version = feature_schema_version
        self._model_service = model_service
        self._trainer_fn = trainer_fn
        self._validator_fn = validator_fn
        self._local_rows = [dict(r) for r in (local_rows or ())]

        # Strictly private bank-local token-to-raw map and joined hints (never returned by RPCs)
        self._token_to_raw_account: dict[str, tuple[str, str]] = {}
        self._applied_hints: dict[str, M6CrossBankHint] = {}
        self._seq_by_channel: dict[Channel, int] = {Channel.CHANNEL_A: 0, Channel.CHANNEL_B: 0}
        self._active_global_weights: Optional[dict[str, Any]] = None
        self._active_model_version: str = "v0.0.0"
        self._active_checksum: Optional[str] = None
        self._active_calibration_version: Optional[str] = None
        self._active_threshold_version: Optional[str] = None

    @property
    def bank_id(self) -> str:
        return self._bank_id

    @property
    def active_model_version(self) -> str:
        return self._active_model_version

    @property
    def active_checksum(self) -> Optional[str]:
        return self._active_checksum

    def _next_seq(self, channel: Channel) -> int:
        self._seq_by_channel[channel] += 1
        return self._seq_by_channel[channel]

    def receive_m1_bundle(
        self,
        model_version: str,
        weights: Mapping[str, Any],
        expected_checksum_sha256: str,
        feature_schema_version: str = FEATURE_SCHEMA_VERSION,
        calibration_version: Optional[str] = None,
        threshold_version: Optional[str] = None,
    ) -> bool:
        """Verify M1 checksum & schema before activating weights locally."""
        if feature_schema_version != self._feature_schema_version:
            return False
        actual_sha = hashlib.sha256(canonical_json_bytes(dict(weights))).hexdigest()
        if actual_sha != expected_checksum_sha256:
            return False
        self._active_global_weights = dict(weights)
        self._active_model_version = model_version
        self._active_checksum = actual_sha
        self._active_calibration_version = calibration_version
        self._active_threshold_version = threshold_version
        return True

    def get_update(self, global_weights: dict[str, Any], config: dict[str, Any]) -> MessageEnvelope:
        """Train locally via injected trainer, build M2 update, sign, and pass Gate 1."""
        if self._trainer_fn is None:
            raise RuntimeError(
                f"{self._bank_id}: no local FL trainer configured (inject ML trainer or test double)"
            )
        expected_sha = config.get("m1_checksum_sha256")
        if expected_sha is not None:
            actual_sha = hashlib.sha256(canonical_json_bytes(global_weights)).hexdigest()
            if actual_sha != expected_sha:
                raise ValueError(f"{self._bank_id}: M1 checksum mismatch before local training")

        delta, meta = self._trainer_fn(global_weights, config)
        payload = {
            "round_id": str(config["round_id"]),
            "job_id": str(config["job_id"]),
            "model_version": str(config["model_version"]),
            "feature_schema_version": str(config.get("feature_schema_version", self._feature_schema_version)),
            "privacy_mode": str(meta.get("privacy_mode", PrivacyMode.P2.value)),
            "update_clip_norm": float(meta.get("update_clip_norm", 1.0)),
            "effective_sample_weight": float(meta.get("effective_sample_weight", 50000.0)),
            "sample_weight_policy": str(meta.get("sample_weight_policy", SampleWeightPolicy.BUCKETED.value)),
            "delta_ref": serialize_weights_for_m2(delta),
            "is_masked_p3": bool(meta.get("is_masked_p3", False)),
            "client_dp_epsilon": meta.get("client_dp_epsilon"),
            "record_dp_epsilon": meta.get("record_dp_epsilon"),
        }
        env = sign_envelope(
            {
                "protocol_version": PROTOCOL_VERSION,
                "sender_bank_id": self._bank_id,
                "recipient_id": "server",
                "channel": Channel.CHANNEL_A,
                "message_type": MessageType.M2,
                "round_id": payload["round_id"],
                "job_id": payload["job_id"],
                "model_version": payload["model_version"],
                "feature_schema_version": payload["feature_schema_version"],
                "timestamp": datetime.now(timezone.utc),
                "nonce": secrets.token_hex(16),
                "sequence_number": self._next_seq(Channel.CHANNEL_A),
                "payload": payload,
            },
            self._private_key,
        )
        self._egress.inspect(env)
        return env

    def report_flags(self, period: str) -> list[MessageEnvelope]:
        """Emit signed, Gate-1-validated M4 flag reports for locally flagged accounts."""
        envelopes: list[MessageEnvelope] = []
        seen_tokens: set[str] = set()
        for row in self._local_rows:
            if not row.get("flagged"):
                continue
            target_bank = str(row.get("flag_target_bank", row["from_bank"]))
            target_acct = str(row.get("flag_target_account", row["src_account"]))
            tok = self._tokenizer.tokenize_account(target_bank, target_acct, self._token_period_id)
            self._token_to_raw_account[tok] = (target_bank, target_acct)
            if tok in seen_tokens:
                continue
            seen_tokens.add(tok)

            ts = row["timestamp"]
            payload = {
                "token": tok,
                "token_namespace": "acct",
                "risk_band": str(row.get("risk_band", RiskBand.HIGH.value)),
                "typology_category": str(row.get("typology_category", "SUSPICIOUS_FLOW")),
                "coarse_reporting_period": period,
                "expiry_bucket": _expiry_bucket(ts),
                "key_version": self._tokenizer.key_version,
                "token_period_id": self._token_period_id,
            }
            env = sign_envelope(
                {
                    "protocol_version": PROTOCOL_VERSION,
                    "sender_bank_id": self._bank_id,
                    "recipient_id": "server",
                    "channel": Channel.CHANNEL_B,
                    "message_type": MessageType.M4,
                    "timestamp": datetime.now(timezone.utc),
                    "nonce": secrets.token_hex(16),
                    "sequence_number": self._next_seq(Channel.CHANNEL_B),
                    "key_version": self._tokenizer.key_version,
                    "token_period_id": self._token_period_id,
                    "payload": payload,
                },
                self._private_key,
            )
            self._egress.inspect(env)
            envelopes.append(env)
        return envelopes

    def report_edges(self, period: str) -> list[MessageEnvelope]:
        """Emit signed, Gate-1-validated M3 aggregated token-edge sketches."""
        del period
        buckets: dict[tuple[str, str, str, str], int] = {}
        for row in self._local_rows:
            src_tok = self._tokenizer.tokenize_account(str(row["from_bank"]), str(row["src_account"]), self._token_period_id)
            dst_tok = self._tokenizer.tokenize_account(str(row["to_bank"]), str(row["dst_account"]), self._token_period_id)
            self._token_to_raw_account[src_tok] = (str(row["from_bank"]), str(row["src_account"]))
            self._token_to_raw_account[dst_tok] = (str(row["to_bank"]), str(row["dst_account"]))

            amt_bucket = _bucket_amount(float(row["amount_paid"]), str(row["payment_currency"]))
            time_bucket = _coarse_time_bucket(row["timestamp"])
            key = (src_tok, dst_tok, amt_bucket, time_bucket)
            buckets[key] = buckets.get(key, 0) + 1

        envelopes: list[MessageEnvelope] = []
        for (src_tok, dst_tok, amt_bucket, time_bucket), count in buckets.items():
            payload = {
                "src_token": src_tok,
                "dst_token": dst_tok,
                "currency_aware_amount_bucket": amt_bucket,
                "coarse_time_bucket": time_bucket,
                "aggregate_count": count,
                "edge_type": EdgeType.ACCOUNT_TO_ACCOUNT.value,
                "key_version": self._tokenizer.key_version,
                "token_period_id": self._token_period_id,
            }
            env = sign_envelope(
                {
                    "protocol_version": PROTOCOL_VERSION,
                    "sender_bank_id": self._bank_id,
                    "recipient_id": "server",
                    "channel": Channel.CHANNEL_B,
                    "message_type": MessageType.M3,
                    "timestamp": datetime.now(timezone.utc),
                    "nonce": secrets.token_hex(16),
                    "sequence_number": self._next_seq(Channel.CHANNEL_B),
                    "key_version": self._tokenizer.key_version,
                    "token_period_id": self._token_period_id,
                    "payload": payload,
                },
                self._private_key,
            )
            self._egress.inspect(env)
            envelopes.append(env)
        return envelopes

    def apply_server_features(self, hints: list[M6CrossBankHint]) -> None:
        """Join approved M6 cross-bank hints locally using private bank-local token map."""
        for hint in hints:
            if hint.token in self._token_to_raw_account:
                self._applied_hints[hint.token] = hint

    def validate(self, global_weights: dict[str, Any], model_version: str) -> dict[str, float]:
        """Evaluate candidate global weights locally; return ONLY approved aggregate metrics."""
        if self._validator_fn is None:
            raise RuntimeError(
                f"{self._bank_id}: no local validator configured (inject validator or test double)"
            )
        metrics = self._validator_fn(global_weights, model_version)
        allowed_keys = {"pr_auc", "recall", "fpr", "brier_score", "val_positives", "val_prevalence"}
        return {k: float(v) for k, v in metrics.items() if k in allowed_keys}

    def get_data_quality_summary(self, period: str) -> dict[str, Any]:
        """Return ONLY approved aggregate quality counts without raw rows or dataframes."""
        timestamps = [r["timestamp"] for r in self._local_rows if "timestamp" in r]
        pos = sum(1 for r in self._local_rows if int(r.get("is_laundering", 0)) == 1)
        return {
            "bank_id": self._bank_id,
            "period": period,
            "row_count": len(self._local_rows),
            "positive_count": pos,
            "min_timestamp": min(timestamps).isoformat() if timestamps else None,
            "max_timestamp": max(timestamps).isoformat() if timestamps else None,
        }
