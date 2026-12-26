"""Bank-side domain-separated HMAC-SHA-256 tokenizer (PRD 3.2 & 8.11).

ISOLATION INVARIANT: This module belongs strictly to the bank side.
No server-side module may import this file or load the shared HMAC secret.
"""

from __future__ import annotations

import hashlib
import hmac
from pathlib import Path
from typing import Optional

from backend.security.keys import load_bank_hmac_secret
from shared.interfaces.tokenizer import Tokenizer


def normalize_bank_id(bank_id: str) -> str:
    """Strip whitespace and leading zeroes while preserving a single '0' (PRD 3.2)."""
    if not isinstance(bank_id, str):
        raise TypeError("bank_id must be a string; never cast to integer")
    cleaned = bank_id.strip()
    if not cleaned:
        raise ValueError("bank_id cannot be empty")
    stripped = cleaned.lstrip("0")
    return stripped if stripped else "0"


def _validate_component(value: str, field_name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{field_name} must be a string")
    if not value:
        raise ValueError(f"{field_name} cannot be empty")
    if "|" in value:
        raise ValueError(f"{field_name} cannot contain domain separator '|'")
    return value


class HmacTokenizer(Tokenizer):
    """Bank-side deterministic HMAC-SHA-256 tokenizer with domain separation."""

    def __init__(self, hmac_key: bytes, key_version: str = "v1") -> None:
        if not isinstance(hmac_key, (bytes, bytearray)) or len(hmac_key) < 16:
            raise ValueError("hmac_key must be bytes of length >= 16")
        if not key_version:
            raise ValueError("key_version must be non-empty")
        self._hmac_key = bytes(hmac_key)
        self._key_version = key_version

    @classmethod
    def from_key_file(
        cls,
        key_version: str = "v1",
        base_path: Optional[Path | str] = None,
    ) -> "HmacTokenizer":
        """Bank-side loader reading banks/hmac_<version>.json outside repo."""
        key_bytes, loaded_version, _ = load_bank_hmac_secret(key_version=key_version, base_path=base_path)
        return cls(hmac_key=key_bytes, key_version=loaded_version)

    @property
    def key_version(self) -> str:
        return self._key_version

    def tokenize_account(self, normalized_bank_id: str, account_number: str, token_period_id: str) -> str:
        """Return domain-separated HMAC-SHA-256 hex digest for acct|bank|account|period.

        Bank ID leading zeroes are stripped (keeping single '0'). Account numbers are never altered.
        """
        bank = normalize_bank_id(normalized_bank_id)
        if "|" in bank:
            raise ValueError("bank_id cannot contain domain separator '|'")
        acct = _validate_component(account_number, "account_number")
        period = _validate_component(token_period_id, "token_period_id")
        message = f"acct|{bank}|{acct}|{period}".encode("utf-8")
        return hmac.new(self._hmac_key, message, hashlib.sha256).hexdigest()

    def tokenize_entity(self, entity_id: str, token_period_id: str) -> str:
        """Return domain-separated HMAC-SHA-256 hex digest for entity|entity_id|period."""
        entity = _validate_component(entity_id, "entity_id")
        period = _validate_component(token_period_id, "token_period_id")
        message = f"entity|{entity}|{period}".encode("utf-8")
        return hmac.new(self._hmac_key, message, hashlib.sha256).hexdigest()

    def __repr__(self) -> str:
        return f"HmacTokenizer(key_version={self._key_version!r})"
